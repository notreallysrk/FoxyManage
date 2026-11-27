
"""Environment configuration."""
import os

TOKEN = os.environ["BOT_TOKEN"]
OWNER_ID = int(os.environ.get("OWNER_ID", "0") or 0)
SUPPORT_URL = os.environ.get("SUPPORT_URL", "https://t.me/telegram")
OWNER_URL = os.environ.get("OWNER_URL", "").strip() or (f"tg://user?id={OWNER_ID}" if OWNER_ID else "")
UPDATES_URL = os.environ.get("UPDATES_URL", "https://t.me/telegram")
SUDO = {OWNER_ID} if OWNER_ID else set()

LOG_CHANNEL = int(os.environ.get("LOG_CHANNEL_ID", "0") or 0)

SIGHTENGINE_USER = os.environ.get("SIGHTENGINE_USER", "")
SIGHTENGINE_SECRET = os.environ.get("SIGHTENGINE_SECRET", "")
NSFW_THRESHOLD = float(os.environ.get("NSFW_THRESHOLD", "0.6") or 0.6)

JOIN_PHOTO = os.environ.get("JOIN_PHOTO", "")
FOOTER_TEXT = os.environ.get("FOOTER_TEXT", "Updates")

# /start video: direct video URL or Telegram file_id.
START_VIDEO = os.environ.get("START_VIDEO", "").strip()

# /start image: direct image URL or Telegram file_id.
START_IMAGE = os.environ.get("START_IMAGE", "").strip()

# /help image: shown on the main help menu and every help section.
HELP_IMAGE = os.environ.get("HELP_IMAGE", "").strip()

POWERED_BY = os.environ.get("POWERED_BY", "").strip()
