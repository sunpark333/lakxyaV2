import os

# Telegram Bot Configuration
BOT_TOKEN = os.getenv("BOT_TOKEN") or "YOUR_BOT_TOKEN_HERE"

# Super Admins (add your Telegram user IDs here)
SUPER_ADMINS = [int(id) for id in os.getenv("SUPER_ADMINS", "").split(",") if id]

# Log channel for temporary messages
LOG_CHANNEL = os.getenv("LOG_CHANNEL", "-1001234567890")

# MongoDB configuration
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
DB_NAME = "telegram_forward_bot"

# Bot settings
MAX_REPLACEMENTS = 5000000
MAX_SYNC_MESSAGES = 5000000
MAX_CONCURRENT_JOBS = 3  # Maximum concurrent jobs per user
MIN_MESSAGE_DELAY = 1.2  # Minimum delay between messages (seconds)

# Server Configuration
PORT = int(os.getenv("PORT", 8080))  # Default port for Render/Heroku
HOST = os.getenv("HOST", "0.0.0.0")  # Bind to all interfaces

# Webhook Configuration (if using webhooks instead of polling)
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", f"/webhook/{BOT_TOKEN.split(':')[0]}")

# Performance Settings
POLLING_TIMEOUT = 30  # Seconds
CONNECTION_POOL_SIZE = 8
READ_TIMEOUT = 30
WRITE_TIMEOUT = 30
CONNECT_TIMEOUT = 30

# Logging Configuration
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

# Cleanup Settings
REQUEST_EXPIRY_MINUTES = 30  # Pending requests expire after 30 minutes
CLEANUP_INTERVAL_HOURS = 1   # Cleanup interval for expired requests

print(f"⚡ Bot Configuration Loaded")
print(f"📡 Port: {PORT}")
print(f"🔗 Host: {HOST}")
print(f"🤖 Bot: Ready")
