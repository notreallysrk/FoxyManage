
"""Welcome and goodbye messages with formatting, placeholders, media and inline buttons."""
import html
import re

from telegram import InlineKeyboardMarkup as Markup
from telegram.error import TelegramError

import db
from core import (
    COMMANDS, command, esc, fill_for, is_admin, join_hook, left_hook, log,
    md_from_entities, parse_buttons, build_message, visible_len,
    CUSTOM_EMOJI_MD, register_help, reply, target, callback, sbtn,
)

register_help("welcome", [
    ("markdownhelp", "View the complete formatting guide, including text styles, placeholders, media and inline buttons."),
    ("welcome", "Check the welcome message status and preview it. Use /welcome on or /welcome off to change the setting."),
    ("setwelcome", "Create a custom welcome message using text, media, formatting and inline buttons."),
    ("resetwelcome", "Restore the default welcome message."),
    ("goodbye", "Check the goodbye message status and preview it. Use /goodbye on or /goodbye off to change the setting."),
    ("setgoodbye", "Create a custom goodbye message using text, media, formatting and inline buttons."),
    ("resetgoodbye", "Restore the default goodbye message."),
])

DEFAULT_WELCOME = "Hey {first}, welcome to {chatname}!"
DEFAULT_GOODBYE = "Goodbye {first}!"
MAX_TEXT, MAX_CAPTION = 1000, 1024

GUIDE_HOME = (
    "<b>Welcome & Goodbye Guide</b>\n\n"
    "Create personalised messages for members joining or leaving your group.\n\n"
    "<b>Available features</b>\n"
    "• Text formatting and placeholders\n"
    "• Custom inline buttons and colours\n"
    "• Photos, videos, GIFs and documents\n"
    "• Telegram premium custom emoji\n\n"
    "<b>Quick commands</b>\n"
    "• <code>/setwelcome</code> — Set a welcome message.\n"
    "• <code>/welcome</code> — Preview the welcome message.\n"
    "• <code>/setgoodbye</code> — Set a goodbye message.\n"
    "• <code>/goodbye</code> — Preview the goodbye message.\n\n"
    "<i>Select a topic below to view its instructions.</i>"
)

GUIDE_PAGES = {
    "markdown": (
        "<b>Text Formatting</b>\n\n"
        "<b>Bold</b>\n<code>*your text*</code>\n\n"
        "<i>Italic</i>\n<code>_your text_</code>\n\n"
        "<u>Underline</u>\n<code>__your text__</code>\n\n"
        "<s>Strikethrough</s>\n<code>~your text~</code>\n\n"
        "<tg-spoiler>Spoiler</tg-spoiler>\n<code>||hidden text||</code>\n\n"
        "<b>Inline code</b>\n<code>`code here`</code>\n\n"
        "<b>Code block</b>\n<code>```\ncode here\n```</code>\n\n"
        "<b>Clickable link</b>\n<code>[Open website](https://example.com)</code>\n\n"
        "<b>Telegram formatting</b>\n"
        "When setting a message by replying to an existing Telegram message, "
        "supported hidden links and premium custom emoji are preserved."
    ),
    "fillings": (
        "<b>Message Placeholders</b>\n\n"
        "Use these placeholders to personalise your welcome and goodbye messages. "
        "The bot automatically replaces them with the relevant information.\n\n"
        "<code>{first}</code> — Member's first name\n"
        "<code>{last}</code> — Member's last name\n"
        "<code>{fullname}</code> — Member's full name\n"
        "<code>{mention}</code> — Clickable member mention\n"
        "<code>{username}</code> — Member's username, or a mention if unavailable\n"
        "<code>{id}</code> — Member's Telegram ID\n"
        "<code>{chatname}</code> — Group name\n"
        "<code>{count}</code> — Current member count, when available\n\n"
        "<b>Example</b>\n"
        "<pre>Welcome {mention}!\n"
        "You are member #{count} in {chatname}.\n"
        "Enjoy your stay!</pre>"
    ),
    "buttons": (
        "<b>Inline Buttons</b>\n\n"
        "Write each button on a separate line.\n\n"
        "<b>Basic button</b>\n"
        "<code>[Rules](buttonurl://https://example.com/rules)</code>\n\n"
        "<b>Simple link button</b>\n"
        "<code>[Channel](https://t.me/mychannel)</code>\n\n"
        "<b>Button colours</b>\n"
        "• <code>:primary</code> — Blue\n"
        "• <code>:success</code> — Green\n"
        "• <code>:danger</code> — Red\n\n"
        "<b>Examples</b>\n"
        "<code>[News](buttonurl://https://t.me/news:primary)</code>\n"
        "<code>[Rules](buttonurl://https://t.me/rules:success)</code>\n"
        "<code>[Support](buttonurl://https://t.me/support:danger)</code>\n\n"
        "<b>Multiple buttons in one row</b>\n"
        "Add <code>:same</code> to the next button to place it beside the previous one.\n\n"
        "<code>[News](buttonurl://https://t.me/news:primary)</code>\n"
        "<code>[Support](buttonurl://https://t.me/support:success:same)</code>\n\n"
        "<b>Button limits</b>\n"
        "• Maximum 8 buttons in total.\n"
        "• Maximum 4 buttons in one row.\n"
        "• Supported links: <code>http://</code>, <code>https://</code> and <code>tg://</code>."
    ),
    "media": (
        "<b>Media & Message Setup</b>\n\n"
        "<b>Welcome commands</b>\n"
        "<code>/welcome</code> — View status and preview the message.\n"
        "<code>/welcome on</code> — Enable welcome messages.\n"
        "<code>/welcome off</code> — Disable welcome messages.\n"
        "<code>/setwelcome &lt;text&gt;</code> — Save a custom welcome.\n"
        "<code>/resetwelcome</code> — Restore the default welcome.\n\n"
        "<b>Goodbye commands</b>\n"
        "<code>/goodbye</code> — View status and preview the message.\n"
        "<code>/goodbye on</code> — Enable goodbye messages.\n"
        "<code>/goodbye off</code> — Disable goodbye messages.\n"
        "<code>/setgoodbye &lt;text&gt;</code> — Save a custom goodbye.\n"
        "<code>/resetgoodbye</code> — Restore the default goodbye.\n\n"
        "<b>Supported media</b>\n"
        "Photos, videos, GIFs, stickers, voice messages and documents.\n\n"
        "<b>How to set media</b>\n"
        "Reply to a media message with <code>/setwelcome</code> or "
        "<code>/setgoodbye</code>. You can also send the command in the media caption.\n\n"
        "<i>If a sticker is used with text, the text is sent in a separate message.</i>\n\n"
        "<b>Message limits</b>\n"
        "• Text: 1000 characters.\n"
        "• Media caption: 1024 characters."
    ),
}


def guide_markup():
    return Markup([
        [
            sbtn("✍️ Formatting", "primary", callback_data="welcome_guide:markdown"),
            sbtn("👤 Placeholders", "primary", callback_data="welcome_guide:fillings"),
        ],
        [
            sbtn("🔘 Buttons", "primary", callback_data="welcome_guide:buttons"),
            sbtn("🖼️ Media & Setup", "primary", callback_data="welcome_guide:media"),
        ],
        [sbtn("⬅️ Back", "success", callback_data="help:welcome:0:0")],
    ])


def guide_back_markup():
    return Markup([
        [sbtn("⬅️ Back to Guide", "success", callback_data="welcome_guide:home")]
    ])


@command("markdownhelp", "formatting")
async def cmd_mdhelp(update, ctx):
    await reply(update, GUIDE_HOME, reply_markup=guide_markup())


@callback(r"^welcome_guide:")
async def welcome_guide_cb(update, ctx):
    q = update.callback_query
    page = q.data.split(":", 1)[1]
    await q.answer()

    if page == "home":
        text, markup = GUIDE_HOME, guide_markup()
    elif page in GUIDE_PAGES:
        text, markup = GUIDE_PAGES[page], guide_back_markup()
    else:
        return

    try:
        if q.message.photo or q.message.video:
            await q.message.edit_caption(caption=text, reply_markup=markup)
        else:
            await q.message.edit_text(text, reply_markup=markup)
    except Exception as e:
        if "not modified" not in str(e).lower():
            log.warning("Welcome guide edit failed: %s", e)


def extract_media(m):
    """Return the media type and file ID, or None."""
    if m.photo:
        return {"type": "photo", "file_id": m.photo[-1].file_id}
    if m.animation:
        return {"type": "animation", "file_id": m.animation.file_id}
    if m.video:
        return {"type": "video", "file_id": m.video.file_id}
    if m.sticker:
        return {"type": "sticker", "file_id": m.sticker.file_id}
    if m.voice:
        return {"type": "voice", "file_id": m.voice.file_id}
    if m.document:
        return {"type": "document", "file_id": m.document.file_id}
    return None


def _plain(txt):
    return html.unescape(re.sub(r"<[^>]+>", "", txt))


async def send_greeting(bot, chat_id, cfg, default_text, user, chat, count=None):
    """Send a welcome or goodbye message with optional media and buttons."""
    raw = cfg.get("text", default_text if not cfg.get("media") else "")
    media = cfg.get("media")
    has_text = bool(parse_buttons(raw, True)[0])
    txt, kb = build_message(raw, fill_for(user, chat, count), link_lines=True)

    async def deliver(txt, with_media=True, **fmt):
        if not (media and with_media):
            return await bot.send_message(chat_id, txt, reply_markup=kb, **fmt)

        kind, fid = media["type"], media["file_id"]

        if kind == "sticker":
            await bot.send_sticker(chat_id, fid, reply_markup=None if has_text else kb)
            if has_text:
                await bot.send_message(chat_id, txt, reply_markup=kb, **fmt)
            return

        send = {
            "photo": bot.send_photo,
            "video": bot.send_video,
            "animation": bot.send_animation,
            "voice": bot.send_voice,
            "document": bot.send_document,
        }[kind]

        return await send(
            chat_id, fid, caption=txt if has_text else None,
            reply_markup=kb, **fmt
        )

    plain = _plain(txt)
    attempts = [(txt, True, {}), (plain, True, {"parse_mode": None})]

    if media and has_text:
        attempts.append((plain, False, {"parse_mode": None}))

    for i, (t, with_media, fmt) in enumerate(attempts):
        try:
            return await deliver(t, with_media, **fmt)
        except TelegramError as e:
            log.warning(
                "Greeting attempt %d/%d failed in %s: %s",
                i + 1, len(attempts), chat_id, e
            )

    log.error("Greeting could not be sent to %s", chat_id)


def _greeting_cmds(kind, default_on, default_text):
    async def show(update, ctx):
        chat = await target(update, ctx, admin=False)
        if not chat:
            return

        cfg = db.get(f"c:{chat.id}", kind, {})

        if ctx.args and ctx.args[0].lower() in ("on", "off", "yes", "no"):
            if not await is_admin(chat, update.effective_user.id, ctx):
                return await reply(update, "⚠️ <b>Only group admins can change this setting.</b>")

            cfg["on"] = ctx.args[0].lower() in ("on", "yes")
            db.put(f"c:{chat.id}", kind, cfg)
            status = "enabled" if cfg["on"] else "disabled"
            return await reply(update, f"✅ <b>{kind.title()} messages have been {status}.</b>")

        on = cfg.get("on", default_on)
        status = "🟢 Enabled" if on else "🔴 Disabled"

        await reply(
            update,
            f"📌 <b>{kind.title()} Settings</b>\n\n"
            f"<b>Status:</b> {status}\n"
            "<b>Preview:</b> Current message is shown below."
        )
        await send_greeting(
            ctx.bot, update.effective_chat.id, cfg, default_text,
            update.effective_user, chat
        )

    async def setter(update, ctx):
        chat = await target(update, ctx)
        if not chat:
            return

        msg = update.effective_message
        rep = msg.reply_to_message
        own = msg.text or msg.caption or ""
        full = md_from_entities(
            own,
            msg.entities if msg.text else msg.caption_entities
        )
        parts = full.split(None, 1)
        txt, media = (parts[1] if len(parts) > 1 else ""), extract_media(msg)

        if rep and not media:
            media = extract_media(rep)

        if rep and not txt:
            txt = (
                md_from_entities(rep.caption, rep.caption_entities) if media
                else md_from_entities(
                    rep.text or rep.caption,
                    rep.entities or rep.caption_entities
                )
            ) or ""

        txt = txt.strip()

        if not txt and not media:
            return await reply(
                update,
                f"⚠️ <b>Message text or media is required.</b>\n\n"
                f"<b>Usage:</b> <code>/set{kind} &lt;text&gt;</code>\n"
                "You can also reply to a photo, video, GIF, sticker, voice message "
                "or document with this command.\n\n"
                "Use /markdownhelp to view the formatting guide."
            )

        clean, rows, err = parse_buttons(txt, True)
        if err:
            return await reply(update, "⚠️ " + esc(err))

        n_emoji = len(CUSTOM_EMOJI_MD.findall(clean))
        limit = MAX_CAPTION if media and media["type"] != "sticker" else MAX_TEXT

        if visible_len(clean) > limit:
            return await reply(
                update,
                f"⚠️ <b>Message is too long.</b>\n"
                f"Characters: {visible_len(clean)} / {limit}."
            )

        cfg = db.get(f"c:{chat.id}", kind, {})
        cfg["text"], cfg["media"], cfg["on"] = txt, media, True
        db.put(f"c:{chat.id}", kind, cfg)

        details = []
        if media:
            details.append(media["type"])

        nbtn = sum(len(r) for r in rows)
        if nbtn:
            details.append(f"{nbtn} button{'s' if nbtn != 1 else ''}")
        if n_emoji:
            details.append(f"{n_emoji} premium emoji")

        included = ", ".join(details) if details else "Text only"
        warn = ""

        if not nbtn and re.search(r"buttonurl", clean, re.I):
            warn = (
                "\n\n⚠️ <b>No inline button was created.</b>\n"
                "Write each button on its own line, for example:\n"
                "<code>[Rules](buttonurl://https://example.com/rules)</code>\n"
                "<b>Received text:</b>\n<code>" + esc(txt[:600]) + "</code>"
            )

        sticker_note = ""
        if media and media["type"] == "sticker" and txt:
            sticker_note = "\nℹ️ Text will be sent separately after the sticker."

        await reply(
            update,
            f"✅ <b>{kind.title()} message saved successfully!</b>\n\n"
            f"<b>Included:</b> {esc(included)}\n"
            "<b>Status:</b> 🟢 Enabled\n\n"
            f"Use /{kind} to preview your message."
            f"{sticker_note}{warn}"
        )

    async def resetter(update, ctx):
        chat = await target(update, ctx)
        if chat:
            db.delete(f"c:{chat.id}", kind)
            await reply(
                update,
                f"✅ <b>{kind.title()} message has been restored to its default.</b>"
            )

    COMMANDS[kind] = show
    COMMANDS["set" + kind] = setter
    COMMANDS["reset" + kind] = resetter


_greeting_cmds("welcome", True, DEFAULT_WELCOME)
_greeting_cmds("goodbye", False, DEFAULT_GOODBYE)


@join_hook(90)
async def welcome_join(update, ctx, u, adder_admin):
    chat = update.effective_chat
    cfg = db.get(f"c:{chat.id}", "welcome", {})

    if u.is_bot or not cfg.get("on", True):
        return

    try:
        count = await ctx.bot.get_chat_member_count(chat.id)
    except Exception:
        count = ""

    await send_greeting(
        ctx.bot, chat.id, cfg, DEFAULT_WELCOME, u, chat, count
    )


@left_hook
async def goodbye_left(update, ctx, u):
    chat = update.effective_chat
    cfg = db.get(f"c:{chat.id}", "goodbye", {})

    if not cfg.get("on", False) or u.is_bot:
        return

    await send_greeting(
        ctx.bot, chat.id, cfg, DEFAULT_GOODBYE, u, chat
    )
