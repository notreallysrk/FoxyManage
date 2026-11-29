
"""User information, utility commands and activity tracking."""
import asyncio
import os
import time

from telegram.constants import ChatType

import db
from config import OWNER_ID
from core import (START_TIME, fmt_uptime, args_text, command, esc, fmt_time, is_admin, mention, now, register_help, reply,
                  resolve_user, target, watcher, log)

register_help("user", [
    ("about", "View information about the bot and its features."),
    ("admins", "View the administrators of this group."),
    ("bug", "Report a bot issue. Reply to the affected message or describe the issue after /bug."),
    ("chatinfo", "View information about the current group."),
    ("connect", "Manage a group from private chat. Use /connect in the group as an admin or provide its chat ID."),
    ("connections", "View your connected groups and choose which group your settings commands will manage."),
    ("disabled", "View commands currently disabled in this group."),
    ("disconnect", "Disconnect a group or choose a connected group from private chat."),
    ("help", "Open the command and feature guide."),
    ("id", "View your user ID and the current chat ID."),
    ("kickme", "Remove yourself from this group. You can rejoin later."),
    ("lang", "View or change your language settings. Group language changes are restricted to admins."),
    ("ping", "Check the bot's response time and uptime."),
    ("rules", "View this group's rules."),
    ("start", "Start a private chat with the bot."),
    ("userinfo", "View a member's profile and activity information."),
    ("warns", "View your active warnings or check another member's warnings as an admin."),
    ("warnsettings", "View this group's warning limit, action and expiry settings."),
])


@command("about")
async def cmd_about(update, ctx):
    await reply(update, f"<b>🤖 {esc(ctx.bot.first_name)}</b>\n"
                        "A group management bot with moderation, filters, locks, notes, reports, warnings, "
                        "welcome messages, federations, bio-link protection and NSFW filtering.\n\n"
                        "Use /help to explore all available commands and features.")


@command("admins")
async def cmd_admins(update, ctx):
    chat = update.effective_chat
    if chat.type == ChatType.PRIVATE:
        c = await target(update, ctx, admin=False)
        if not c:
            return
        chat = c
    adms = await ctx.bot.get_chat_administrators(chat.id)
    lines = [f"<b>👮 Administrators — {esc(chat.title)}</b>", ""]
    for a in adms:
        if a.user.is_bot:
            continue
        prefix = "👑 " if a.status == "creator" else "• "
        lines.append(prefix + mention(a.user.id, a.user.first_name))
    await reply(update, "\n".join(lines))


@command("bug")
async def cmd_bug(update, ctx):
    msg, user = update.effective_message, update.effective_user
    txt = args_text(msg)
    if not txt and not msg.reply_to_message:
        return await reply(update, "ℹ️ Describe the issue after /bug or reply to the message where the problem occurred.")
    dest = int(os.environ.get("BUG_CHAT_ID", "0") or 0) or OWNER_ID
    if dest:
        body = (f"🐞 <b>New Bug Report</b>\n"
                f"From: {mention(user.id, user.first_name)}\n"
                f"User ID: <code>{user.id}</code>\n\n{esc(txt)}")
        await ctx.bot.send_message(dest, body)
        if msg.reply_to_message:
            await msg.reply_to_message.forward(dest)
    await reply(update, "✅ Thank you! Your bug report has been sent to the bot owner.")


@command("chatinfo")
async def cmd_chatinfo(update, ctx):
    chat = update.effective_chat
    if chat.type == ChatType.PRIVATE:
        c = await target(update, ctx, admin=False)
        if not c:
            return
        chat = c
    n = await ctx.bot.get_chat_member_count(chat.id)
    adms = await ctx.bot.get_chat_administrators(chat.id)
    fed = db.get(f"c:{chat.id}", "fed")
    fname = (db.get("fed", fed) or {}).get("name") if fed else None
    await reply(update, f"<b>📊 Group Information</b>\n\n"
                        f"Name: <b>{esc(chat.title)}</b>\n"
                        f"Chat ID: <code>{chat.id}</code>\n"
                        f"Type: <code>{chat.type}</code>\n"
                        f"Members: <b>{n}</b>\n"
                        f"Administrators: <b>{len(adms)}</b>\n"
                        f"Federation: <b>{esc(fname) if fname else 'None'}</b>")


@command("id")
async def cmd_id(update, ctx):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    lines = ["<b>🆔 ID Information</b>"]
    if msg.reply_to_message and msg.reply_to_message.from_user:
        lines.append(f"Replied user ID: <code>{msg.reply_to_message.from_user.id}</code>")
    lines.append(f"Your ID: <code>{user.id}</code>")
    if chat.type != ChatType.PRIVATE:
        lines.append(f"Chat ID: <code>{chat.id}</code>")
    await reply(update, "\n".join(lines))


@command("ping")
async def cmd_ping(update, ctx):
    t = time.monotonic()
    m = await reply(update, "🏓 Checking response time...")
    ms = (time.monotonic() - t) * 1000
    await m.edit_text(f"🏓 <b>Pong!</b>\n\n"
                      f"⚡ Response time: <code>{ms:.0f} ms</code>\n"
                      f"⏱ Uptime: <code>{fmt_uptime(time.time() - START_TIME)}</code>")


@command("kickme")
async def cmd_kickme(update, ctx):
    chat, user = update.effective_chat, update.effective_user
    if chat.type == ChatType.PRIVATE:
        return await reply(update, "ℹ️ This command can only be used in a group.")
    if await is_admin(chat, user.id, ctx):
        return await reply(update, "⚠️ I can't remove a group administrator.")
    await ctx.bot.ban_chat_member(chat.id, user.id)
    await ctx.bot.unban_chat_member(chat.id, user.id)
    await reply(update, "👋 You have left the group. You can rejoin whenever you like.")


LANGS = {"en": "English", "hi": "Hindi"}


@command("lang")
async def cmd_lang(update, ctx):
    chat, user = update.effective_chat, update.effective_user
    scope, key = (f"u:{user.id}", "lang") if chat.type == ChatType.PRIVATE else (f"c:{chat.id}", "lang")
    if ctx.args:
        if chat.type != ChatType.PRIVATE and not await is_admin(chat, user.id, ctx):
            return await reply(update, "⚠️ Only group administrators can change the group language.")
        code = ctx.args[0].lower()
        if code not in LANGS:
            return await reply(update, "🌐 Available languages: " +
                               ", ".join(f"<code>{k}</code> — {v}" for k, v in LANGS.items()))
        db.put(scope, key, code)
        return await reply(update, f"✅ Language set to <b>{LANGS[code]}</b>.")
    cur = db.get(scope, key, "en")
    await reply(update, f"<b>🌐 Language Settings</b>\n\n"
                        f"Current language: <b>{LANGS[cur]}</b>\n"
                        f"Change it using /lang <code>code</code>.\n"
                        f"Available: {', '.join(LANGS)}")


@command("userinfo")
async def cmd_userinfo(update, ctx):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if msg.reply_to_message or ctx.args:
        r = await resolve_user(update, ctx, ctx.args)
        if not r:
            return
        uid = r[0]
    else:
        uid = user.id
    try:
        u = await ctx.bot.get_chat(uid)
    except Exception:
        u = None
    lines = ["<b>👤 User Information</b>", f"User ID: <code>{uid}</code>"]
    if u:
        lines.append(f"Name: {esc(u.full_name)}")
        if u.username:
            lines.append(f"Username: @{esc(u.username)}")
    lines.append(f"Profile: {mention(uid, 'Open profile')}")
    if chat.type != ChatType.PRIVATE:
        st = db.get(f"s:{chat.id}", uid)
        if st:
            lines.append(f"Messages in this group: <b>{st['n']}</b>")
            lines.append(f"First seen: <code>{fmt_time(st['first'])}</code>")
        try:
            m = await ctx.bot.get_chat_member(chat.id, uid)
            lines.append(f"Group status: <code>{m.status}</code>")
        except Exception:
            pass
        fed = db.get(f"c:{chat.id}", "fed")
        if fed:
            f = db.get("fed", fed)
            if f and str(uid) in f["bans"]:
                lines.append("🚫 Federation banned: " + esc(f["bans"][str(uid)].get("reason", "")))
    await reply(update, "\n".join(lines))


# Message activity is buffered and flushed in batches instead of writing to the
# database twice for every single group message.
_ACTIVITY_PENDING = {}
_ACTIVITY_USERNAMES = {}
_ACTIVITY_FLUSH_LOCK = asyncio.Lock()
_LAST_ACTIVITY_FLUSH = 0.0


def _flush_activity_sync(batch):
    failed = {}
    for (chat_id, user_id), (count, first_seen) in batch.items():
        try:
            scope = f"s:{chat_id}"
            stats = db.get(scope, user_id) or {"n": 0, "first": first_seen}
            stats["n"] = int(stats.get("n", 0)) + count
            stats.setdefault("first", first_seen)
            db.put(scope, user_id, stats)
        except Exception:
            failed[(chat_id, user_id)] = (count, first_seen)
            log.exception("Could not flush activity for user %s in chat %s", user_id, chat_id)
    return failed


async def flush_activity():
    """Persist pending activity counters without blocking the Telegram event loop."""
    async with _ACTIVITY_FLUSH_LOCK:
        if not _ACTIVITY_PENDING:
            return
        batch = dict(_ACTIVITY_PENDING)
        _ACTIVITY_PENDING.clear()

    failed = await asyncio.to_thread(_flush_activity_sync, batch)
    if failed:
        async with _ACTIVITY_FLUSH_LOCK:
            for key, value in failed.items():
                old = _ACTIVITY_PENDING.get(key)
                if old:
                    _ACTIVITY_PENDING[key] = (old[0] + value[0], min(old[1], value[1]))
                else:
                    _ACTIVITY_PENDING[key] = value


@watcher(10)
async def track_users(update, ctx):
    """Track activity cheaply; persist counters in periodic batches."""
    chat, user = update.effective_chat, update.effective_user
    key = (chat.id, user.id)
    current = _ACTIVITY_PENDING.get(key)
    first_seen = current[1] if current else now()
    _ACTIVITY_PENDING[key] = ((current[0] if current else 0) + 1, first_seen)

    username = (user.username or "").lower()
    if username and _ACTIVITY_USERNAMES.get(user.id) != username:
        _ACTIVITY_USERNAMES[user.id] = username
        db.put("usernames", username, user.id)

    global _LAST_ACTIVITY_FLUSH
    current_time = time.monotonic()
    if current_time - _LAST_ACTIVITY_FLUSH >= 10:
        _LAST_ACTIVITY_FLUSH = current_time
        asyncio.create_task(flush_activity())
