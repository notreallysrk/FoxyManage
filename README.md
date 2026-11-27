# Lisa Group Manager Bot

LisaProBot-style Telegram group management bot (Python, python-telegram-bot 21).

[![Deploy](https://www.herokucdn.com/deploy/button.svg)](https://heroku.com/deploy?template=https://github.com/YOUR_GITHUB_USERNAME/YOUR_REPO_NAME)

> Deploy button kaam karne ke liye: is folder ko apne GitHub repo me push karo (public repo), phir upar link me
> `YOUR_GITHUB_USERNAME/YOUR_REPO_NAME` apne repo se replace karo.

## Features
- **Federation**: /newfed /joinfed /leavefed /fban /unfban /fbanlist /fpromote /fdemote /fedadmins /fedchats /fedinfo /myfeds /renamefed /delfed
- **Filters**: /filter /filters /stop
- **Locks**: /lock /unlock /locks /locktype (24 types)
- **Notes**: /save /get /notes /clear and `#name`
- **Reports**: /report and `@admin`
- **Owner**: /broadcast, /setemoji, /emojis, /resetemoji (owner only; premium emojis in /start, needs Telegram Premium on the bot owner's account). Logger: set LOG_CHANNEL_ID to get start / new group / new user logs.
- **User**: /about /admins /bug /chatinfo /connect /connections /disconnect /disabled /help /id /kickme /lang /ping /rules /start /userinfo /warns /warnsettings
- **Welcome**: /welcome /setwelcome /resetwelcome /goodbye /setgoodbye /resetgoodbye /markdownhelp — text or media (photo, video, GIF, sticker, voice, document), markdown incl. underline and spoiler, placeholders, up to 8 inline buttons (4 per row) with colours `:primary` `:success` `:danger` (needs a recent Telegram app, Feb 2026+; older apps show normal buttons)
- **BioLink**: /biolink /biolinkaction /biolinklimit /biolinkallow /biolinkunallow /biolinkallowed — users with a link or @username in their bio are warned 3 times (configurable), then muted (or banned). Detections show a card with Unmute / Add Me / Whitelist buttons (admins only)
- **NSFW**: /nsfw /nsfwaction /nsfwlevel /nsfwtest /nsfwallow /nsfwunallow /nsfwlist /addnsfw /rmnsfw — keyword filter (built-in list + your own words) and local image scanning (no API)
- **Premium Captcha**: /captcha /captchaboosts /captchamode /captchatime /captchapass /captchahelp — new Telegram Premium users are muted until they boost the group (default 4 boosts) and press Verify Captcha. Bot needs admin with Restrict members (+ Ban users for the time limit). Off by default: `/captcha on`.
- **Moderation (extra)**: /ban /unban /kick /mute /unmute /warn /resetwarns /setwarnlimit /setwarnaction /setwarnexpiry /setrules /disable /enable
- `/help` pages look like: picture on top, underlined heading, `➻ /cmd : DESCRIPTION` in a quote block, `POWERED BY :- ⌜NAME⌟` line (set `POWERED_BY`) and a `• BACK •` button; long sections get ◀ PREV / NEXT ▶ pages.
- `/start` shows a picture on top: set `START_IMAGE` (image URL or file_id); empty = the bot's profile picture.
- Commands work with both `/` and `!`. Settings can be managed from PM via /connect.

## Project layout
```
bot.py            entry point (wires everything together)
config.py         environment variables
core.py           shared helpers + registries (commands, help, watchers)
db.py             key/value storage (MongoDB / Postgres / SQLite)
modules/
  help.py  userinfo.py  connections.py  rules.py  moderation.py  warns.py
  federation.py  keyword_filters.py  locks.py  notes.py  reports.py  welcome.py
  biolink.py  nsfw.py
```
Each file in `modules/` is one feature. To add a feature: create a file there, use `@command(...)`, `register_help(...)`
and (for message filters) `@watcher(priority)` from `core.py`, then add it to `modules/__init__.py`.

## BioLink / NSFW notes
- Both show a "Bio Link Detected!" / "NSFW Detected!" card plus a "Protect" log card. Buttons (admins only): 🔊 Unmute, ➕ Add Me,
  ✅ Whitelist This User. The footer line `✦ Updates ✦` links to `UPDATES_URL`; change its text with `FOOTER_TEXT`.
  Both cards are deleted automatically after 60 seconds (`TEMP_SECONDS` in `modules/guard.py`).
- Both are **off by default**; turn them on per group with `/biolink on` and `/nsfw on` (admins). Admins are never touched.
- The bot needs *Delete messages* (and *Restrict members* for mute / ban).
- BioLink reads the user's bio via the Bot API (cached 10 min). Telegram only returns a bio for users the bot can see, so
  a missing bio is treated as "no link".
- NSFW images are scanned **locally with NudeNet** (in `requirements.txt`, no API key needed). Photos, stickers, GIFs, videos
  (preview frame) and image files are checked; tune with `NSFW_THRESHOLD` (default 0.6). Default strictness is `strict` (also removes partly nude / swimwear pictures; `/nsfwlevel normal` for clear nudity only).
  Admins' NSFW pictures and stickers are deleted too (never punished). `/nsfwtest` (reply to a picture) shows what the scanner sees.
  If NudeNet fails to install only
  text / captions are checked.

## Deploy on Heroku
1. Create a bot with @BotFather, copy the token.
2. Click the Deploy button, fill `BOT_TOKEN` and `OWNER_ID` (+ optional SUPPORT_URL / UPDATES_URL).
3. After deploy: **Resources** tab → turn **worker** ON (web dyno is not used).
4. Add the bot to your group as admin (delete messages, ban users, invite users).

CLI alternative:
```
heroku create
heroku config:set MONGO_URL="mongodb+srv://user:pass@cluster0.xxxxx.mongodb.net/lisa_bot"   # MongoDB Atlas (recommended)
# or: heroku addons:create heroku-postgresql:essential-0   /   heroku config:set DATABASE_URL=<external Postgres url>
heroku config:set BOT_TOKEN=xxx OWNER_ID=123
git push heroku main
heroku ps:scale worker=1
```

## Local run
```
pip install -r requirements.txt
cp .env.example .env   # export the variables
python bot.py
```
All settings are stored in the database, so they survive restarts. Storage backend (first one set wins): **MongoDB** (`MONGO_URL`, e.g. free MongoDB Atlas cluster) → **Postgres** (`DATABASE_URL`) → local SQLite `bot.db`. Heroku needs MongoDB or Postgres; the bot refuses to start there without one, because Heroku's disk is wiped on every restart.

### MongoDB setup (Atlas)
1. Create a free cluster on https://www.mongodb.com/atlas, add a database user, and under *Network Access* allow `0.0.0.0/0` (Heroku IPs change).
2. Copy the connection string (`mongodb+srv://...`) and set it as `MONGO_URL` (add `/lisa_bot` after the host, or set `MONGO_DB_NAME`).
3. Restart. The startup log message shows `Database: MongoDB` and the number of saved settings. Data lives in the `kv` collection.
