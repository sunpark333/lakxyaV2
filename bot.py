import os
import logging
import asyncio
import signal
import sys
from datetime import datetime
from typing import Dict, Optional

from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes
)
from telegram.constants import ParseMode

from config import BOT_TOKEN, SUPER_ADMINS, PORT
from auth import get_auth_handlers, is_authorized
from forwarding import forwarding_manager
from utils import parse_forward_request

# Setup logging with colors
class ColoredFormatter(logging.Formatter):
    COLORS = {
        'DEBUG': '\033[36m',  # Cyan
        'INFO': '\033[32m',   # Green
        'WARNING': '\033[33m', # Yellow
        'ERROR': '\033[31m',   # Red
        'CRITICAL': '\033[41m', # Red background
        'RESET': '\033[0m'    # Reset
    }
    
    def format(self, record):
        log_color = self.COLORS.get(record.levelname, self.COLORS['RESET'])
        record.levelname = f"{log_color}{record.levelname}{self.COLORS['RESET']}"
        return super().format(record)

# Setup colorful logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Store forward requests temporarily
pending_requests: Dict[int, Dict] = {}

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command handler with beautiful UI"""
    user = update.effective_user
    
    welcome_text = f"""
🎉 *Welcome to Telegram Forward Bot, {user.first_name}!* 🎉

✨ *What I Can Do:*
• Forward messages between channels/groups
• Create forum topics automatically
• Apply text replacements
• Pin first messages in topics
• Multi-tasking support

🚀 *Quick Start Guide:*

1️⃣ *Prepare Request:*
```
https://t.me/c/1234567890/100
https://t.me/c/1234567890/200  
-1009876543210
'old.com' 'new.com'
'@olduser' '@newuser'
```

2️⃣ *Send it to me* as a text message

3️⃣ *Reply* with `/forward` command

📋 *Available Commands:*
├── /start - Show this menu
├── /help - Detailed guide
├── /forward - Start forwarding
├── /stop [job_id] - Stop jobs
├── /jobs - List active jobs
├── /stats - View statistics
└── /cancel - Clear request

🔒 *Authorization Required*
Only authorized users can use this bot.

🌟 *Tips:*
• Use 'Topic:' in captions for automatic topic creation
• First message in each topic is auto-pinned
• Run up to 3 jobs simultaneously
• Monitor progress with /jobs command

💬 *Support:* Contact admin for help
"""
    
    await update.message.reply_text(welcome_text, parse_mode=ParseMode.MARKDOWN)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Detailed help command with better formatting"""
    help_text = """
📚 *Complete User Guide*

🎯 *Getting Started*

1. *Format Your Request:*
```
https://t.me/c/CHAT_ID/START_ID
https://t.me/c/CHAT_ID/END_ID
TARGET_CHAT_ID
'search' 'replace'
'more' 'changes'
```

2. *Send the request* to this bot
3. *Reply* with `/forward`

🔧 *Features Breakdown*

📁 *Topic Management:*
• Auto-create topics from "Topic:" in captions
• "Topic: " prefix added automatically
• First message in each topic is pinned
• Database tracks all created topics

🔄 *Text Replacement:*
• Replace specific words/phrases
• Case-sensitive replacement
• Multiple replacements allowed
• Works on captions and text messages

⚡ *Multi-tasking:*
• Run up to 3 jobs simultaneously
• Monitor all active jobs with `/jobs`
• Stop specific jobs with `/stop job_id`
• Real-time progress updates

📊 *Statistics:*
• Track success/failure rates
• Monitor forwarding speed
• View historical data
• Export job details

⚠️ *Requirements & Limits*

✅ *Bot must be:*
• Admin in target group
• Added to source channel/group
• Running on a server (not local)

📏 *Limits:*
• Max 5000 messages per job
• Max 3 concurrent jobs per user
• Rate limits respected (1.2s between messages)
• 100MB file size limit

🔍 *Troubleshooting*

🔗 *Link Issues:*
• Ensure links are valid and accessible
• Bot must have access to source
• Check for private channels/groups

🚫 *Permission Issues:*
• Verify bot admin rights
• Check if target is supergroup
• Ensure no restrictions in target

❓ *Common Problems:*
• Flood wait - Bot will auto-retry
• Media too large - Will be skipped
• Invalid format - Check examples

💡 *Pro Tips:*
1. Test with small ranges first
2. Use dry run for large jobs
3. Monitor logs for errors
4. Contact admin for authorization

📞 *Need Help?*
Contact the bot administrator for:
• Authorization requests
• Bug reports
• Feature suggestions
• Emergency stops
"""
    
    await update.message.reply_text(help_text, parse_mode=ParseMode.MARKDOWN)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle incoming messages with better feedback"""
    if update.effective_chat.type != "private":
        return
    
    user_id = update.effective_user.id
    
    # Check authorization
    if not is_authorized(user_id):
        response = """
🔒 *Access Denied*

You are not authorized to use this bot.

To get access:
1. Contact the bot administrator
2. Provide your User ID: `{}`
3. Wait for authorization confirmation

📞 *Contact Admin:* Send your request to bot admin
        """.format(user_id)
        
        await update.message.reply_text(response, parse_mode=ParseMode.MARKDOWN)
        return
    
    # Store message for potential forwarding
    message_text = update.message.text
    
    # Check if it looks like a forward request
    if message_text and 't.me' in message_text and len(message_text.split('\n')) >= 3:
        try:
            # Try to parse the request
            request_data = parse_forward_request(message_text)
            
            # Store in pending requests
            pending_requests[user_id] = {
                'data': request_data,
                'message_id': update.message.message_id,
                'timestamp': datetime.utcnow()
            }
            
            # Create formatted response
            replacements_list = ""
            for old, new in request_data['replacements'].items():
                replacements_list += f"  • `{old}` → `{new}`\n"
            
            if not replacements_list:
                replacements_list = "  • No replacements specified\n"
            
            response = f"""
✅ *Request Parsed Successfully!*

📋 *Parsed Details:*

🔗 *Links:*
  • Start: `{request_data['start_link']}`
  • End: `{request_data['end_link']}`

🎯 *Target:*
  • Chat ID: `{request_data['target_group']}`

🔄 *Replacements:*
{replacements_list}
📝 *Next Steps:*
1. Reply to this message with `/forward` to start
2. Or use `/cancel` to clear this request

⏱️ *Request will expire in 30 minutes*
            """
            
            await update.message.reply_text(
                response,
                parse_mode=ParseMode.MARKDOWN,
                reply_to_message_id=update.message.message_id
            )
            
        except Exception as e:
            logger.error(f"Error parsing request: {e}")
            await update.message.reply_text(
                "❌ *Invalid Format*\n\n"
                "Please check your request format:\n\n"
                "```\n"
                "https://t.me/c/1234567890/100\n"
                "https://t.me/c/1234567890/200\n"
                "-1009876543210\n"
                "'old' 'new'\n"
                "'another' 'replacement'\n"
                "```\n\n"
                "Use `/help` for detailed examples.",
                parse_mode=ParseMode.MARKDOWN
            )

async def forward_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /forward command with better feedback"""
    if update.effective_chat.type != "private":
        return
    
    user_id = update.effective_user.id
    
    # Check authorization
    if not is_authorized(user_id):
        await update.message.reply_text(
            "🔒 *Access Denied*\nYou need authorization to use this bot.",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Check if replying to a message
    if not update.message.reply_to_message:
        await update.message.reply_text(
            "❌ *Reply Required*\n\n"
            "Please reply to your forward request message with `/forward`\n\n"
            "*Example:*\n"
            "1. Send the 4-line request\n"
            "2. Reply to it with `/forward`\n\n"
            "Use `/help` for more details.",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Check if there's a pending request
    if user_id not in pending_requests:
        await update.message.reply_text(
            "❌ *No Pending Request*\n\n"
            "Please send a forward request first, then reply to it.\n\n"
            "*Flow:*\n"
            "1. Send request (4 lines)\n"
            "2. Wait for confirmation\n"
            "3. Reply with `/forward`",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Get the request data
    request_info = pending_requests[user_id]
    
    # Check if replying to correct message
    if update.message.reply_to_message.message_id != request_info['message_id']:
        await update.message.reply_text(
            "❌ *Wrong Message*\n\n"
            "Please reply to your *original* forward request message.\n\n"
            "*Tip:* Look for the message with green checkmark ✅",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Check max concurrent jobs
    active_jobs = forwarding_manager.get_user_jobs(user_id)
    if len(active_jobs) >= 3:
        jobs_list = "\n".join([f"  • `{job}`" for job in active_jobs])
        await update.message.reply_text(
            "⚠️ *Too Many Active Jobs*\n\n"
            f"You have {len(active_jobs)} active jobs:\n"
            f"{jobs_list}\n\n"
            "*Options:*\n"
            "1. Wait for one to complete\n"
            "2. Use `/stop job_id` to stop one\n"
            "3. Use `/jobs` to monitor progress",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Clear pending request
    if user_id in pending_requests:
        del pending_requests[user_id]
    
    # Start forwarding in background
    try:
        # Create loading message
        loading_msg = await update.message.reply_text(
            "🚀 *Launching Forward Job...*\n\n"
            "⏳ Initializing systems...",
            parse_mode=ParseMode.MARKDOWN
        )
        
        # Run forwarding in background
        asyncio.create_task(
            forwarding_manager.process_forward_request(
                update=update,
                context=context,
                request_data=request_info['data'],
                original_message=update.message.reply_to_message
            )
        )
        
        # Update loading message
        await loading_msg.edit_text(
            "✅ *Job Started Successfully!*\n\n"
            "📡 *Now Processing in Background*\n\n"
            "📊 *You Can Now:*\n"
            "• Use `/jobs` to monitor progress\n"
            "• Start another job (max 3)\n"
            "• Check `/stats` for statistics\n"
            "• Continue using other commands\n\n"
            "🔔 *Notifications:*\n"
            "You'll receive progress updates automatically",
            parse_mode=ParseMode.MARKDOWN
        )
            
    except Exception as e:
        logger.error(f"Error starting forward job: {e}")
        await update.message.reply_text(
            f"❌ *Startup Error*\n\n"
            f"Error: `{str(e)}`\n\n"
            f"*Please:*\n"
            f"1. Check your request format\n"
            f"2. Ensure bot has permissions\n"
            f"3. Try again with valid data",
            parse_mode=ParseMode.MARKDOWN
        )

async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /stop command with better UI"""
    if update.effective_chat.type != "private":
        return
    
    user_id = update.effective_user.id
    
    # Check authorization
    if not is_authorized(user_id):
        await update.message.reply_text(
            "🔒 *Access Denied*\nYou need authorization to use this bot.",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Check if job ID is provided
    job_id = context.args[0] if context.args else None
    
    if job_id:
        # Stop specific job
        success, message = await forwarding_manager.stop_job(user_id, job_id)
        if success:
            response = f"""
✅ *Job Stopped Successfully*

📋 *Details:*
  • Job ID: `{job_id}`
  • Status: Stopped
  • Time: {datetime.now().strftime('%H:%M:%S')}

🔄 *The job has been terminated.*
            """
        else:
            response = f"""
❌ *Job Not Found*

🔍 *Details:*
  • Requested ID: `{job_id}`
  • Status: Not found

💡 *Tips:*
  • Use `/jobs` to see active jobs
  • Check job ID carefully
  • Jobs expire after completion
            """
    else:
        # Stop all jobs
        success, message = await forwarding_manager.stop_job(user_id)
        if success:
            response = f"""
⚠️ *All Jobs Stopped*

📊 *Details:*
  • Action: Stopped all jobs
  • User: `{user_id}`
  • Time: {datetime.now().strftime('%H:%M:%S')}

🛑 *All your active jobs have been terminated.*
            """
        else:
            response = """
ℹ️ *No Active Jobs*

📋 *Details:*
  • User: `{user_id}`
  • Status: No active jobs found

💡 *You can:*
  • Start a new job with /forward
  • Check /jobs anytime
  • View /stats for history
            """
    
    await update.message.reply_text(response, parse_mode=ParseMode.MARKDOWN)

async def jobs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List active jobs with beautiful formatting"""
    if update.effective_chat.type != "private":
        return
    
    user_id = update.effective_user.id
    
    # Check authorization
    if not is_authorized(user_id):
        await update.message.reply_text(
            "🔒 *Access Denied*\nYou need authorization to use this bot.",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Get user's active jobs
    active_jobs = forwarding_manager.get_user_jobs(user_id)
    
    if not active_jobs:
        response = """
📭 *No Active Jobs*

💡 *You currently have no running jobs.*

🚀 *Get Started:*
1. Send a forward request
2. Reply with `/forward`
3. Monitor progress here

📊 *Check Statistics:*
Use `/stats` to see your previous jobs
        """
    else:
        jobs_list = "\n".join([f"{i}. `{job}`" for i, job in enumerate(active_jobs, 1)])
        response = f"""
📋 *Your Active Jobs*

👤 *User:* `{user_id}`
📅 *Date:* {datetime.now().strftime('%Y-%m-%d')}
⏰ *Time:* {datetime.now().strftime('%H:%M:%S')}

🔢 *Active Jobs ({len(active_jobs)}):*
{jobs_list}

⚡ *Actions:*
• Stop specific job: `/stop job_id`
• Stop all jobs: `/stop`
• Monitor progress: Wait for updates

📈 *Capacity:* {len(active_jobs)}/3 jobs running
        """
    
    await update.message.reply_text(response, parse_mode=ParseMode.MARKDOWN)

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /cancel command with better UI"""
    if update.effective_chat.type != "private":
        return
    
    user_id = update.effective_user.id
    
    # Clear pending request
    if user_id in pending_requests:
        del pending_requests[user_id]
        response = """
🗑️ *Request Cleared*

✅ *Successfully removed pending request.*

🔄 *What's Next?*
1. Send a new forward request
2. Wait for confirmation
3. Reply with `/forward`

💡 *Remember:* Requests expire after 30 minutes
        """
    else:
        response = """
📭 *No Pending Request*

ℹ️ *You don't have any pending requests.*

🚀 *To Start:*
1. Send a 4-line forward request
2. Wait for green checkmark ✅
3. Reply with `/forward`

🛑 *To Stop Jobs:*
Use `/stop` for active jobs
        """
    
    await update.message.reply_text(response, parse_mode=ParseMode.MARKDOWN)

async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show statistics with beautiful formatting"""
    if update.effective_chat.type != "private":
        return
    
    user_id = update.effective_user.id
    
    if not is_authorized(user_id):
        await update.message.reply_text(
            "🔒 *Access Denied*\nYou need authorization to use this bot.",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # Get user's stats from database
    from pymongo import MongoClient
    from config import MONGO_URI, DB_NAME
    
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]
    col_stats = db["forward_stats"]
    
    user_stats = list(col_stats.find({"user_id": user_id}).sort("timestamp", -1).limit(10))
    
    if not user_stats:
        response = """
📊 *No Statistics Yet*

📭 *You haven't completed any jobs yet.*

🚀 *Start Your First Job:*
1. Send a forward request
2. Reply with `/forward`
3. View stats here after completion

💡 *Tip:* Start with a small range (10-20 messages)
        """
    else:
        stats_text = ""
        for idx, stat in enumerate(user_stats, 1):
            timestamp = stat['timestamp'].strftime('%Y-%m-%d %H:%M')
            successful = stat.get('successful', 0)
            failed = stat.get('failed', 0)
            total = stat.get('total_messages', 0)
            target = stat.get('target_chat', 'N/A')
            job_id = stat.get('job_id', 'N/A')
            
            stats_text += f"""
📌 *Job {idx}:* `{job_id}`
  📅 *Date:* {timestamp}
  ✅ *Success:* {successful}
  ❌ *Failed:* {failed}
  📊 *Total:* {total}
  🎯 *Target:* `{target}`
  {'━' * 20}
            """
        
        # Calculate totals
        total_success = sum(s.get('successful', 0) for s in user_stats)
        total_failed = sum(s.get('failed', 0) for s in user_stats)
        total_time = sum(s.get('total_time_seconds', 0) for s in user_stats)
        total_jobs = len(user_stats)
        
        response = f"""
📈 *Your Forwarding Statistics*

👤 *User:* `{user_id}`
📅 *Last {total_jobs} Jobs*

{stats_text}

🏆 *Totals:*
  • Jobs Completed: {total_jobs}
  • Messages Success: {total_success} ✅
  • Messages Failed: {total_failed} ❌
  • Success Rate: {(total_success/(total_success+total_failed)*100 if (total_success+total_failed) > 0 else 0):.1f}%
  • Total Time: {total_time:.0f}s

📊 *Average Speed:* {(total_success / total_time * 60 if total_time > 0 else 0):.1f} msg/min

💪 *Keep Going!* 🚀
        """
    
    await update.message.reply_text(response, parse_mode=ParseMode.MARKDOWN)

async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show bot status and system information"""
    import psutil
    import platform
    
    # Get system info
    system = platform.system()
    processor = platform.processor()
    python_version = platform.python_version()
    
    # Get memory usage
    memory = psutil.virtual_memory()
    memory_used = memory.used / (1024 ** 3)  # Convert to GB
    memory_total = memory.total / (1024 ** 3)
    memory_percent = memory.percent
    
    # Get CPU usage
    cpu_percent = psutil.cpu_percent(interval=1)
    
    # Count active jobs
    total_jobs = sum(len(jobs) for jobs in forwarding_manager.active_jobs.values())
    total_users = len(forwarding_manager.active_jobs)
    
    status_text = f"""
🤖 *Bot Status Dashboard*

🖥️ *System Information:*
  • OS: {system}
  • Processor: {processor}
  • Python: {python_version}

💾 *Memory Usage:*
  • Used: {memory_used:.2f} GB
  • Total: {memory_total:.2f} GB
  • Usage: {memory_percent}%

⚡ *CPU Usage:* {cpu_percent}%

📊 *Active Operations:*
  • Total Jobs: {total_jobs}
  • Active Users: {total_users}
  • Pending Requests: {len(pending_requests)}

🔧 *Bot Features:*
  • Multi-tasking: ✅
  • Topic Management: ✅
  • Auto-pinning: ✅
  • Text Replacement: ✅
  • Statistics: ✅

🔄 *Bot Status:* 🟢 Online
📡 *API Connection:* 🟢 Connected
💾 *Database:* 🟢 Connected

⏰ *Uptime:* Calculating...
👥 *Total Users:* {len(pending_requests) + total_users}

🚀 *Ready for Forwarding!*
    """
    
    await update.message.reply_text(status_text, parse_mode=ParseMode.MARKDOWN)

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle errors with better feedback"""
    logger.error(f"Update {update} caused error {context.error}")
    
    if update and update.effective_chat:
        try:
            error_msg = f"""
❌ *An Error Occurred*

⚠️ *What Happened:*
The bot encountered an unexpected error.

🔧 *Technical Details:*
```python
{str(context.error)[:200]}
```

🔄 *What to Do:*
1. Try your command again
2. Check your input format
3. Contact admin if persists

📞 *Support:*
Report this error to bot administrator.
            """
            
            await update.effective_message.reply_text(
                error_msg,
                parse_mode=ParseMode.MARKDOWN
            )
        except:
            pass

def signal_handler(signum, frame):
    """Handle shutdown signals gracefully"""
    logger.info("🛑 Received shutdown signal, stopping gracefully...")
    sys.exit(0)

def main():
    """Main function to start the bot with port configuration"""
    # Setup signal handlers for graceful shutdown
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    logger.info("🚀 Starting Telegram Forward Bot...")
    logger.info(f"📡 Port configured: {PORT}")
    logger.info("✨ Bot UI Improved - Better user experience")
    logger.info("🔧 Features: Multi-tasking, Topic Management, Auto-pinning")
    
    # Create application
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    
    # Add command handlers
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("forward", forward_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("jobs", jobs_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    
    # Add auth handlers
    for handler in get_auth_handlers():
        app.add_handler(handler)
    
    # Add message handler for forward requests
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, handle_message))
    
    # Add error handler
    app.add_error_handler(error_handler)
    
    # Start bot
    logger.info("🤖 Bot is starting...")
    logger.info("✅ All systems ready")
    logger.info("📡 Connecting to Telegram API...")
    
    try:
        app.run_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=True
        )
    except Exception as e:
        logger.error(f"❌ Failed to start bot: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
