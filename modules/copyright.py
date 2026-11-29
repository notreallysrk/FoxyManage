"""Copyright Scanner: fast zero-token rules for suspicious copyrighted-content sharing."""
import re
import time

from telegram import ChatPermissions, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup
from telegram.constants import ChatType, MessageEntityType

import db
from core import callback, command, esc, is_admin, register_help, reply, target, watcher

SETTING_KEY = "copyright_scanner"
CACHE_TTL = 5.0
_config_cache = {}

CATEGORY_INFO = {
    "tests": ("📚", "Leaked Test Series", "Leaked Allen, Aakash, PW and Motion test-series material."),
    "courses": ("🎓", "Pirated Courses", "Leaked or pirated paid courses and course dumps."),
    "books": ("📖", "Paid Books", "Pirated paid books, PDFs and copyrighted study material."),
}
DEFAULT_TERMS = {
    "tests": [
        "leaked test series", "test series leaked", "allen leaked", "aakash leaked",
        "pw leaked", "physics wallah leaked", "motion leaked", "allen test series leak",
        "aakash test series leak", "pw test series leak", "motion test series leak",
    ],
    "courses": [
        "pirated course", "pirated courses", "leaked course", "leaked courses",
        "course leak", "course dump", "paid course free", "paid courses free",
        "cracked course", "cracked courses", "paid batch leaked", "batch leaked",
        "course drive link", "premium course free",
    ],
    "books": [
        "pirated book", "pirated books", "paid book pdf free", "paid books pdf free",
        "copyrighted book free", "paid study material free", "leaked study material",
        "pirated study material", "paid pdf free download", "book scan pdf free",
    ],
}
PIRACY_SIGNALS = (
    "leaked", "leak", "pirated", "piracy", "cracked", "crack", "dump",
    "free download", "free pdf", "paid course free", "paid book free",
    "drive link", "mega link", "telegram link",
)
CATEGORY_ALIASES = {
    "test": "tests", "tests": "tests", "series": "tests", "testseries": "tests",
    "course": "courses", "courses": "courses",
    "book": "books", "books": "books", "material": "books",
}
ACTION_LABELS = {"delete": "🗑 Delete", "mute": "🔇 Mute", "ban": "⛔ Ban"}
ACTIONS = ("delete", "mute", "ban")

register_help("copyright", [
    ("scan", "Open Copyright Scanner settings. Admins: /scan on|off, /scan action delete|mute|ban."),
    ("scan add", "Add a custom phrase to the scanner. Usage: /scan add <phrase>."),
    ("scan remove", "Remove a custom phrase. Usage: /scan remove <phrase>."),
    ("scan whitelist", "Whitelist a phrase so matching messages are ignored. Usage: /scan whitelist add|remove <phrase>."),
])


def _default_config():
    return {
        "enabled": False,
        "action": "delete",
        "categories": {"tests": True, "courses": True, "books": True},
        "custom_terms": [],
        "whitelist": [],
    }


def _get_config(chat_id):
    now = time.monotonic()
    cached = _config_cache.get(chat_id)
    if cached and now - cached[0] < CACHE_TTL:
        return dict(cached[1])
    saved = db.get(f"c:{chat_id}", SETTING_KEY, None)
    config = _default_config()
    if isinstance(saved, dict):
        config.update(saved)
    if not isinstance(config.get("categories"), dict):
        config["categories"] = _default_config()["categories"]
    for category in CATEGORY_INFO:
        config["categories"].setdefault(category, True)
    config["action"] = config.get("action") if config.get("action") in ACTIONS else "delete"
    config["custom_terms"] = list(config.get("custom_terms") or [])[:100]
    config["whitelist"] = list(config.get("whitelist") or [])[:100]
    if len(_config_cache) > 3000:
        _config_cache.clear()
    _config_cache[chat_id] = (now, config)
    return dict(config)


def _save_config(chat_id, config):
    db.put(f"c:{chat_id}", SETTING_KEY, config)
    _config_cache[chat_id] = (time.monotonic(), dict(config))


def _panel(chat, config):
    state = "🟢 Enabled" if config["enabled"] else "🔴 Disabled"
    action = ACTION_LABELS[config["action"]]
    rows = [[
        Btn(
            f"{'🟢' if config['enabled'] else '🔴'} Scanner: {'ON' if config['enabled'] else 'OFF'}",
            callback_data="copyright:toggle",
        )
    ]]
    for key, (emoji, label, _) in CATEGORY_INFO.items():
        rows.append([Btn(
            f"{'✅' if config['categories'].get(key, True) else '❌'} {emoji} {label}",
            callback_data=f"copyright:category:{key}",
        )])
    rows.append([Btn(f"⚙️ Punishment: {action}", callback_data="copyright:action")])
    rows.append([
        Btn("📋 Rules", callback_data="copyright:info"),
        Btn("❌ Close", callback_data="copyright:close"),
    ])
    custom_count = len(config["custom_terms"])
    whitelist_count = len(config["whitelist"])
    text = (
        f"🔎 <b>Copyright &amp; Content Scanner</b>\n"
        f"📍 <b>Group:</b> {esc(chat.title or 'Group')}\n\n"
        f"<b>Status:</b> {state}\n"
        f"<b>Punishment:</b> {action}\n"
        f"<b>Custom phrases:</b> {custom_count}\n"
        f"<b>Whitelisted phrases:</b> {whitelist_count}\n\n"
        "This scanner uses instant, zero-token phrase and filename matching. "
        "It does not upload group messages or files to an AI service.\n\n"
        "Use the buttons to configure detection categories and punishment."
    )
    return text, Markup(rows)


async def _show_panel(update, ctx, chat):
    config = _get_config(chat.id)
    text, markup = _panel(chat, config)
    msg = update.callback_query.message if update.callback_query else None
    if msg:
        try:
            await msg.edit_text(text, reply_markup=markup)
        except Exception as error:
            if "not modified" not in str(error).lower():
                raise
    else:
        await reply(update, text, reply_markup=markup)


def _normalise(text):
    text = (text or "").casefold()
    text = re.sub(r"https?://", " ", text)
    text = re.sub(r"[^a-z0-9@.+_-]+", " ", text)
    return " ".join(text.split())


def _extract_content(message):
    parts = [message.text or "", message.caption or ""]
    document = message.document
    if document:
        parts.append(document.file_name or "")
        parts.append(document.mime_type or "")
    for entity in list(message.entities or []) + list(message.caption_entities or []):
        if entity.type == MessageEntityType.TEXT_LINK and entity.url:
            parts.append(entity.url)
    return _normalise(" ".join(parts))


def _find_match(content, config):
    if not content:
        return None
    for phrase in config["whitelist"]:
        phrase = _normalise(str(phrase))
        if phrase and phrase in content:
            return None

    for category, terms in DEFAULT_TERMS.items():
        if not config["categories"].get(category, True):
            continue
        for phrase in terms:
            if phrase in content:
                return category, phrase

    for phrase in config["custom_terms"]:
        phrase = _normalise(str(phrase))
        if phrase and phrase in content:
            return "custom", phrase
    return None


def _is_admin_message(message):
    return bool(message.from_user and message.from_user.is_bot) or False


@command("scan")
async def cmd_scan(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    config = _get_config(chat.id)
    args = list(ctx.args or [])
    if not args:
        return await _show_panel(update, ctx, chat)

    action = args[0].lower()
    if action in ("on", "off"):
        config["enabled"] = action == "on"
        _save_config(chat.id, config)
        return await reply(update, f"🔎 Copyright Scanner {'🟢 enabled' if config['enabled'] else '🔴 disabled'}.")

    if action == "action":
        if len(args) < 2 or args[1].lower() not in ACTIONS:
            return await reply(update, "Usage: <code>/scan action delete|mute|ban</code>")
        config["action"] = args[1].lower()
        _save_config(chat.id, config)
        return await reply(update, f"⚙️ Scanner punishment set to <b>{ACTION_LABELS[config['action']]}</b>.")

    if action in ("add", "remove"):
        phrase = " ".join(args[1:]).strip()
        if len(phrase) < 3:
            return await reply(update, f"Usage: <code>/scan {action} &lt;phrase&gt;</code>")
        values = list(config["custom_terms"])
        if action == "add":
            if phrase.casefold() in [v.casefold() for v in values]:
                return await reply(update, "That phrase is already in the custom rules.")
            if len(values) >= 100:
                return await reply(update, "Custom phrase limit reached (100).")
            values.append(phrase[:100])
            notice = "added"
        else:
            values = [v for v in values if v.casefold() != phrase.casefold()]
            notice = "removed"
        config["custom_terms"] = values
        _save_config(chat.id, config)
        return await reply(update, f"✅ Custom phrase {notice}: <code>{esc(phrase)}</code>")

    if action == "whitelist":
        if len(args) < 3 or args[1].lower() not in ("add", "remove"):
            return await reply(update, "Usage: <code>/scan whitelist add|remove &lt;phrase&gt;</code>")
        operation = args[1].lower()
        phrase = " ".join(args[2:]).strip()
        if len(phrase) < 3:
            return await reply(update, "Please provide a phrase with at least 3 characters.")
        values = list(config["whitelist"])
        if operation == "add":
            if phrase.casefold() not in [v.casefold() for v in values]:
                values.append(phrase[:100])
            notice = "added to"
        else:
            values = [v for v in values if v.casefold() != phrase.casefold()]
            notice = "removed from"
        config["whitelist"] = values[:100]
        _save_config(chat.id, config)
        return await reply(update, f"✅ Phrase {notice} whitelist: <code>{esc(phrase)}</code>")

    if action == "status":
        return await _show_panel(update, ctx, chat)
    return await reply(
        update,
        "🔎 <b>Copyright Scanner</b>\n\n"
        "• <code>/scan</code> — Open settings\n"
        "• <code>/scan on</code> / <code>/scan off</code>\n"
        "• <code>/scan action delete|mute|ban</code>\n"
        "• <code>/scan add &lt;phrase&gt;</code>\n"
        "• <code>/scan remove &lt;phrase&gt;</code>\n"
        "• <code>/scan whitelist add|remove &lt;phrase&gt;</code>",
    )


@callback(r"^copyright:")
async def copyright_callback(update, ctx):
    query = update.callback_query
    chat = await target(update, ctx)
    if not chat:
        await query.answer()
        return
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    config = _get_config(chat.id)

    if action == "close":
        try:
            await query.message.delete()
        except Exception:
            pass
        await query.answer("Closed.")
        return
    if action == "toggle":
        config["enabled"] = not config["enabled"]
    elif action == "category" and len(parts) > 2 and parts[2] in CATEGORY_INFO:
        key = parts[2]
        config["categories"][key] = not config["categories"].get(key, True)
    elif action == "action":
        current = ACTIONS.index(config["action"])
        config["action"] = ACTIONS[(current + 1) % len(ACTIONS)]
    elif action == "info":
        await query.answer(
            "Instant zero-token phrase matching. Scans message text, captions, document filenames and text-link URLs. Add custom phrases or whitelist known false positives with /scan commands.",
            show_alert=True,
        )
        return
    _save_config(chat.id, config)
    await _show_panel(update, ctx, chat)
    await query.answer("Scanner settings updated.")


async def _punish(message, ctx, action, category, phrase):
    chat_id = message.chat_id
    user_id = message.from_user.id
    try:
        await message.delete()
    except Exception:
        # If deletion is unavailable, don't apply a stronger punishment silently.
        return False

    if action == "mute":
        await ctx.bot.restrict_chat_member(
            chat_id=chat_id,
            user_id=user_id,
            permissions=ChatPermissions(can_send_messages=False),
        )
    elif action == "ban":
        await ctx.bot.ban_chat_member(chat_id=chat_id, user_id=user_id)

    from core import log
    log.info(
        "Copyright Scanner action=%s chat=%s user=%s category=%s matched=%s",
        action, chat_id, user_id, category, phrase,
    )
    return True


@watcher(25)
async def copyright_scanner_watcher(update, ctx):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if (
        not message or not chat or chat.type == ChatType.PRIVATE or
        not user or user.is_bot
    ):
        return

    config = _get_config(chat.id)
    if not config["enabled"]:
        return

    content = _extract_content(message)
    match = _find_match(content, config)
    if not match:
        return

    # Admins and group owners are exempt. This API check only runs after a match.
    if await is_admin(chat, user.id, ctx):
        return

    category, phrase = match
    try:
        if await _punish(message, ctx, config["action"], category, phrase):
            return True
    except Exception as error:
        from core import log
        log.warning(
            "Copyright Scanner could not apply %s in chat %s: %s",
            config["action"], chat.id, error,
        )
        try:
            await reply(
                update,
                "⚠️ Copyright Scanner detected suspicious content, but could not apply the configured action. Check my delete/restrict/ban admin permissions.",
            )
        except Exception:
            pass
