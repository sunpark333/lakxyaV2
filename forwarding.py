import asyncio
import logging
import time
from typing import Dict, Optional
from datetime import datetime, timezone

from telegram import Update, Message, InputMediaPhoto, InputMediaVideo, InputMediaDocument
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from telegram.error import RetryAfter, BadRequest
from pymongo import MongoClient

from config import MONGO_URI, DB_NAME, LOG_CHANNEL, MAX_SYNC_MESSAGES
from utils import (
    extract_message_info_from_link,
    extract_topic_from_caption,
    apply_replacements
)

# Setup logging
logger = logging.getLogger(__name__)

# MongoDB setup
client = MongoClient(MONGO_URI)
db = client[DB_NAME]
col_topics = db["topics"]
col_jobs = db["forward_jobs"]
col_stats = db["forward_stats"]

class ForwardingManager:
    def __init__(self):
        self.active_jobs: Dict[int, Dict] = {}  # Changed to dict to store job info
        self.job_counter = 0
        self.topic_first_messages: Dict[str, int] = {}  # Track first message in each topic
    
    async def get_or_create_topic(self, bot, chat_id: int, topic_name: str) -> int:
        """Get existing topic thread_id or create new one with 'Topic:' prefix"""
        if not topic_name:
            return None
        
        # Add 'Topic:' prefix if not already present
        if not topic_name.lower().startswith('topic:'):
            formatted_topic_name = f"Topic: {topic_name}"
        else:
            formatted_topic_name = topic_name
        
        # Check in cache/database
        doc = col_topics.find_one({
            "chat_id": chat_id,
            "original_topic_name": topic_name
        })
        
        if doc:
            return doc["thread_id"]
        
        # Create new forum topic with formatted name
        try:
            topic = await bot.create_forum_topic(
                chat_id=chat_id,
                name=formatted_topic_name[:128]  # Telegram topic name limit
            )
            thread_id = topic.message_thread_id
            
            # Save to database
            col_topics.insert_one({
                "chat_id": chat_id,
                "original_topic_name": topic_name,
                "formatted_topic_name": formatted_topic_name,
                "thread_id": thread_id,
                "created_at": datetime.now(timezone.utc),
                "first_message_id": None  # Will be set when first message is sent
            })
            
            logger.info(f"Created new topic '{formatted_topic_name}' in chat {chat_id}")
            return thread_id
            
        except Exception as e:
            logger.error(f"Failed to create topic '{formatted_topic_name}': {e}")
            return None
    
    async def pin_first_message(self, bot, chat_id: int, thread_id: int, message_id: int):
        """Pin the first message in a topic"""
        try:
            await bot.pin_chat_message(
                chat_id=chat_id,
                message_id=message_id,
                message_thread_id=thread_id,
                disable_notification=True
            )
            logger.info(f"Pinned first message {message_id} in topic {thread_id}")
            return True
        except Exception as e:
            logger.warning(f"Could not pin message {message_id}: {e}")
            return False
    
    async def forward_message(self, bot, source_chat_id: int, message_id: int,
                             target_chat_id: int, replacements: Dict[str, str],
                             job_id: str, user_id: int) -> bool:
        """Forward a single message with processing"""
        temp_message = None
        
        try:
            # Get original message
            try:
                if LOG_CHANNEL:
                    # Use LOG_CHANNEL if configured
                    msg = await bot.forward_message(
                        chat_id=LOG_CHANNEL,
                        from_chat_id=source_chat_id,
                        message_id=message_id,
                        disable_notification=True
                    )
                    # Store temp message ID to delete later
                    temp_message = msg
                else:
                    # Directly get the message
                    msg = await bot.get_messages(source_chat_id, message_id)
            except Exception as e:
                logger.error(f"Failed to get message {message_id}: {e}")
                return False
            
            # Check if job is cancelled
            if not self.active_jobs.get(user_id, {}).get(job_id, False):
                if temp_message and LOG_CHANNEL:
                    try:
                        await temp_message.delete()
                    except:
                        pass
                return False
            
            # Extract topic from caption
            caption = msg.caption or msg.text or ""
            topic_name = extract_topic_from_caption(caption)
            
            # Get thread_id for topic
            thread_id = None
            if topic_name:
                thread_id = await self.get_or_create_topic(bot, target_chat_id, topic_name)
            
            # Apply replacements to caption
            if caption and replacements:
                caption = apply_replacements(caption, replacements)
            
            # Forward to target with proper thread
            try:
                sent_message = None
                
                if msg.photo:
                    sent_message = await bot.send_photo(
                        chat_id=target_chat_id,
                        photo=msg.photo[-1].file_id,
                        caption=caption[:1024] if caption else None,
                        message_thread_id=thread_id,
                        parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                        disable_notification=True
                    )
                elif msg.video:
                    sent_message = await bot.send_video(
                        chat_id=target_chat_id,
                        video=msg.video.file_id,
                        caption=caption[:1024] if caption else None,
                        message_thread_id=thread_id,
                        parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                        disable_notification=True
                    )
                elif msg.document:
                    sent_message = await bot.send_document(
                        chat_id=target_chat_id,
                        document=msg.document.file_id,
                        caption=caption[:1024] if caption else None,
                        message_thread_id=thread_id,
                        parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                        disable_notification=True
                    )
                elif caption:
                    # For text messages
                    sent_message = await bot.send_message(
                        chat_id=target_chat_id,
                        text=caption,
                        message_thread_id=thread_id,
                        parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                        disable_notification=True
                    )
                else:
                    # If no caption and not media, just forward
                    sent_message = await bot.forward_message(
                        chat_id=target_chat_id,
                        from_chat_id=source_chat_id,
                        message_id=message_id,
                        message_thread_id=thread_id,
                        disable_notification=True
                    )
                
                # Pin first message of each topic
                if thread_id and sent_message:
                    topic_key = f"{target_chat_id}_{thread_id}"
                    
                    # Check if this is the first message in this topic
                    if topic_key not in self.topic_first_messages:
                        self.topic_first_messages[topic_key] = sent_message.message_id
                        
                        # Pin the message
                        await self.pin_first_message(bot, target_chat_id, thread_id, sent_message.message_id)
                        
                        # Update database with first message ID
                        col_topics.update_one(
                            {
                                "chat_id": target_chat_id,
                                "thread_id": thread_id
                            },
                            {
                                "$set": {
                                    "first_message_id": sent_message.message_id,
                                    "first_message_pinned_at": datetime.now(timezone.utc)
                                }
                            }
                        )
                
                # Delete temp message if it exists
                if temp_message and LOG_CHANNEL:
                    try:
                        await temp_message.delete()
                    except Exception as e:
                        logger.warning(f"Could not delete temp message: {e}")
                
                return True
                
            except RetryAfter as e:
                # Handle Telegram rate limiting
                wait_time = e.retry_after
                logger.warning(f"Rate limited for {wait_time} seconds. Waiting...")
                
                # Delete temp message before waiting
                if temp_message and LOG_CHANNEL:
                    try:
                        await temp_message.delete()
                    except:
                        pass
                
                await asyncio.sleep(wait_time + 2)  # Extra buffer
                
                # Check again if job is cancelled
                if not self.active_jobs.get(user_id, {}).get(job_id, False):
                    return False
                
                # Retry the forwarding
                try:
                    sent_message = None
                    if msg.photo:
                        sent_message = await bot.send_photo(
                            chat_id=target_chat_id,
                            photo=msg.photo[-1].file_id,
                            caption=caption[:1024] if caption else None,
                            message_thread_id=thread_id,
                            parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                            disable_notification=True
                        )
                    elif msg.video:
                        sent_message = await bot.send_video(
                            chat_id=target_chat_id,
                            video=msg.video.file_id,
                            caption=caption[:1024] if caption else None,
                            message_thread_id=thread_id,
                            parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                            disable_notification=True
                        )
                    elif msg.document:
                        sent_message = await bot.send_document(
                            chat_id=target_chat_id,
                            document=msg.document.file_id,
                            caption=caption[:1024] if caption else None,
                            message_thread_id=thread_id,
                            parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                            disable_notification=True
                        )
                    elif caption:
                        sent_message = await bot.send_message(
                            chat_id=target_chat_id,
                            text=caption,
                            message_thread_id=thread_id,
                            parse_mode=ParseMode.HTML if caption and ('<' in caption or '>' in caption) else None,
                            disable_notification=True
                        )
                    else:
                        sent_message = await bot.forward_message(
                            chat_id=target_chat_id,
                            from_chat_id=source_chat_id,
                            message_id=message_id,
                            message_thread_id=thread_id,
                            disable_notification=True
                        )
                    
                    # Pin first message of each topic (retry version)
                    if thread_id and sent_message:
                        topic_key = f"{target_chat_id}_{thread_id}"
                        
                        # Check if this is the first message in this topic
                        if topic_key not in self.topic_first_messages:
                            self.topic_first_messages[topic_key] = sent_message.message_id
                            
                            # Pin the message
                            await self.pin_first_message(bot, target_chat_id, thread_id, sent_message.message_id)
                    
                    return True
                except Exception as retry_e:
                    logger.error(f"Failed to forward message {message_id} after retry: {retry_e}")
                    return False
                    
            except Exception as e:
                logger.error(f"Failed to forward message {message_id}: {e}")
                
                # Delete temp message on error
                if temp_message and LOG_CHANNEL:
                    try:
                        await temp_message.delete()
                    except:
                        pass
                
                return False
                
        except Exception as e:
            logger.error(f"Error processing message {message_id}: {e}")
            
            # Delete temp message on error
            if temp_message and LOG_CHANNEL:
                try:
                    await temp_message.delete()
                except:
                    pass
            
            return False
    
    async def process_forward_request(self, update: Update, context: ContextTypes.DEFAULT_TYPE,
                                     request_data: Dict, original_message: Message):
        """Process complete forward request"""
        user_id = update.effective_user.id
        self.job_counter += 1
        job_id = f"{user_id}_{self.job_counter}"
        
        # Initialize user's job dict if not exists
        if user_id not in self.active_jobs:
            self.active_jobs[user_id] = {}
        
        # Mark job as started
        self.active_jobs[user_id][job_id] = True
        job_start_time = time.time()
        
        col_jobs.insert_one({
            "_id": job_id,
            "user_id": user_id,
            "status": "started",
            "start_time": datetime.now(timezone.utc),
            "request_data": request_data
        })
        
        # Extract information from links
        start_chat_id, start_msg_id = extract_message_info_from_link(request_data['start_link'])
        end_chat_id, end_msg_id = extract_message_info_from_link(request_data['end_link'])
        
        if not all([start_chat_id, start_msg_id, end_chat_id, end_msg_id]):
            await original_message.reply_text("❌ Invalid message links. Please check format.")
            if user_id in self.active_jobs and job_id in self.active_jobs[user_id]:
                del self.active_jobs[user_id][job_id]
            return
        
        if start_chat_id != end_chat_id:
            await original_message.reply_text("❌ Start and end links must be from same chat.")
            if user_id in self.active_jobs and job_id in self.active_jobs[user_id]:
                del self.active_jobs[user_id][job_id]
            return
        
        try:
            target_chat_id = int(request_data['target_group'])
        except ValueError:
            await original_message.reply_text("❌ Invalid target group ID.")
            if user_id in self.active_jobs and job_id in self.active_jobs[user_id]:
                del self.active_jobs[user_id][job_id]
            return
        
        # Validate message range
        if start_msg_id > end_msg_id:
            start_msg_id, end_msg_id = end_msg_id, start_msg_id
        
        total_messages = end_msg_id - start_msg_id + 1
        
        if total_messages > MAX_SYNC_MESSAGES:
            await original_message.reply_text(
                f"❌ Too many messages ({total_messages}). Maximum is {MAX_SYNC_MESSAGES}."
            )
            if user_id in self.active_jobs and job_id in self.active_jobs[user_id]:
                del self.active_jobs[user_id][job_id]
            return
        
        # Start forwarding
        status_msg = await original_message.reply_text(
            f"🔄 Forwarding started...\n"
            f"• Messages: {start_msg_id} to {end_msg_id}\n"
            f"• Total: {total_messages} messages\n"
            f"• Target: {target_chat_id}\n"
            f"• Job ID: `{job_id}`\n"
            f"⏳ Please wait...\n\n"
            f"Use `/stop {job_id}` to cancel this specific job.",
            parse_mode=ParseMode.MARKDOWN
        )
        
        bot = context.bot
        successful = 0
        failed = 0
        start_time = time.time()
        
        # Calculate dynamic delay based on message count
        base_delay = 1.2
        if total_messages > 1000:
            base_delay = 1.5
        elif total_messages > 5000:
            base_delay = 2.0
        
        for idx, msg_id in enumerate(range(start_msg_id, end_msg_id + 1), 1):
            # Check if job is still active
            if not self.active_jobs.get(user_id, {}).get(job_id, False):
                await status_msg.edit_text(f"❌ Forwarding cancelled for Job ID: `{job_id}`")
                break
            
            success = await self.forward_message(
                bot=bot,
                source_chat_id=start_chat_id,
                message_id=msg_id,
                target_chat_id=target_chat_id,
                replacements=request_data['replacements'],
                job_id=job_id,
                user_id=user_id
            )
            
            if success:
                successful += 1
            else:
                failed += 1
            
            # Update status every 50 messages to reduce API calls
            if idx % 50 == 0 or idx == total_messages:
                try:
                    elapsed_time = time.time() - start_time
                    messages_per_minute = (idx / elapsed_time * 60) if elapsed_time > 0 else 0
                    job_elapsed = time.time() - job_start_time
                    
                    progress_text = (
                        f"🔄 Forwarding in progress...\n"
                        f"• Job ID: `{job_id}`\n"
                        f"• Processed: {idx}/{total_messages}\n"
                        f"✅ Successful: {successful}\n"
                        f"❌ Failed: {failed}\n"
                        f"⏳ Progress: {((idx) / total_messages * 100):.1f}%\n"
                        f"📊 Speed: {messages_per_minute:.1f} msg/min\n"
                        f"⏱️ Time: {job_elapsed:.0f}s\n\n"
                        f"Use `/stop {job_id}` to cancel"
                    )
                    
                    await status_msg.edit_text(progress_text, parse_mode=ParseMode.MARKDOWN)
                except Exception as e:
                    logger.error(f"Error updating status: {e}")
            
            # Dynamic delay to prevent flood
            current_delay = base_delay
            if idx % 100 == 0:
                # Extra delay every 100 messages
                current_delay = 3.0
            elif idx % 20 == 0:
                current_delay = 1.5
            
            await asyncio.sleep(current_delay)
        
        # Clean up job tracking
        if user_id in self.active_jobs and job_id in self.active_jobs[user_id]:
            del self.active_jobs[user_id][job_id]
        
        # If user has no more jobs, clean up user entry
        if user_id in self.active_jobs and not self.active_jobs[user_id]:
            del self.active_jobs[user_id]
        
        # Clear topic cache for this job
        self.topic_first_messages = {k: v for k, v in self.topic_first_messages.items() 
                                   if not k.startswith(f"{target_chat_id}_")}
        
        # Calculate total time
        total_time = time.time() - start_time
        job_total_time = time.time() - job_start_time
        
        # Update job status
        col_jobs.update_one(
            {"_id": job_id},
            {"$set": {
                "status": "completed",
                "end_time": datetime.now(timezone.utc),
                "stats": {"successful": successful, "failed": failed, "total": total_messages}
            }}
        )
        
        # Save stats
        col_stats.insert_one({
            "user_id": user_id,
            "timestamp": datetime.now(timezone.utc),
            "source_chat": start_chat_id,
            "target_chat": target_chat_id,
            "message_range": f"{start_msg_id}-{end_msg_id}",
            "successful": successful,
            "failed": failed,
            "total_messages": total_messages,
            "total_time_seconds": job_total_time,
            "messages_per_minute": (successful / job_total_time * 60) if job_total_time > 0 else 0,
            "replacements_count": len(request_data['replacements']),
            "job_id": job_id,
            "topics_created": len([k for k in self.topic_first_messages.keys() if k.startswith(f"{target_chat_id}_")])
        })
        
        # Send completion message
        completion_text = (
            f"✅ Forwarding completed!\n\n"
            f"📊 Statistics:\n"
            f"• Job ID: `{job_id}`\n"
            f"• Total messages: {total_messages}\n"
            f"• ✅ Successful: {successful}\n"
            f"• ❌ Failed: {failed}\n"
            f"• ⏱️ Time taken: {job_total_time:.1f} seconds\n"
            f"• 📈 Speed: {(successful / job_total_time * 60):.1f} messages/minute\n"
            f"• 🔄 Replacements applied: {len(request_data['replacements'])}\n"
            f"• 🎯 Target group: {target_chat_id}\n"
            f"• 📌 Topics created with 'Topic:' prefix\n"
            f"• 📎 First messages pinned automatically"
        )
        
        await status_msg.edit_text(completion_text, parse_mode=ParseMode.MARKDOWN)
    
    async def stop_job(self, user_id: int, job_id: str = None):
        """Stop a specific job or all jobs for user"""
        if user_id not in self.active_jobs:
            return False, "No active jobs found"
        
        if job_id:
            # Stop specific job
            if job_id in self.active_jobs[user_id]:
                self.active_jobs[user_id][job_id] = False
                # Clean up after a short delay
                await asyncio.sleep(2)
                if job_id in self.active_jobs.get(user_id, {}):
                    del self.active_jobs[user_id][job_id]
                return True, f"Job {job_id} stopped"
            else:
                return False, f"Job {job_id} not found"
        else:
            # Stop all jobs for user
            job_count = len(self.active_jobs[user_id])
            for jid in list(self.active_jobs[user_id].keys()):
                self.active_jobs[user_id][jid] = False
            
            # Clean up user entry after delay
            await asyncio.sleep(2)
            if user_id in self.active_jobs:
                del self.active_jobs[user_id]
            
            return True, f"Stopped {job_count} job(s)"
    
    def get_user_jobs(self, user_id: int):
        """Get list of active jobs for user"""
        if user_id not in self.active_jobs:
            return []
        return list(self.active_jobs[user_id].keys())

# Global instance
forwarding_manager = ForwardingManager()
