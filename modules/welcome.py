"""Welcome / goodbye messages: text or media (photo, video, GIF, sticker, voice, document), formatting,
placeholders and coloured inline buttons. /markdownhelp shows the full guide."""
import html
import re

from telegram import InlineKeyboardMarkup as Markup
from telegram.error import TelegramError

import db
from core import (COMMANDS, command, esc, fill_for, is_admin, join_hook, left_hook, log, md_from_entities, parse_buttons,
                  build_message, visible_len, CUSTOM_EMOJI_MD, register_help, reply, target, callback, sbtn)

register_help("welcome", [
    ("markdownhelp", "Open the formatting guide for message styles, placeholders, inline buttons and button colours."),
    ("welcome", "Preview the current welcome message. Use /welcome on or /welcome off to enable or disable welcomes."),
    ("setwelcome", "Set a custom welcome message using text or supported media. You can reply to media or include the text in its caption."),
    ("resetwelcome", "Restore the default welcome message."),
    ("goodbye", "Preview the current goodbye message. Use /goodbye on or /goodbye off to enable or disable goodbyes."),
    ("setgoodbye", "Set a custom goodbye message using the same text and media options as /setwelcome."),
    ("resetgoodbye", "Restore the default goodbye message."),
])

DEFAULT_WELCOME = "Hey {first}, welcome to {chatname}!"
DEFAULT_GOODBYE = "Goodbye {first}!"
MAX_TEXT, MAX_CAPTION = 1000, 1024

GUIDE_HOME = (
    "<b>Welcome / Goodbye Formatting</b>\n\n"
    "Choose a topic below to see the syntax and examples currently supported by this bot.\n\n"
    "Use /setwelcome to save a welcome message and /welcome to preview it."
)

GUIDE_PAGES = {
    "markdown": (
        "<b>Markdown formatting</b>\n\n"
        "<b>Bold</b>\n<code>*your text*</code>\n\n"
        "<i>Italic</i>\n<code>_your text_</code>\n\n"
        "<u>Underline</u>\n<code>__your text__</code>\n\n"
        "<s>Strikethrough</s>\n<code>~your text~</code>\n\n"
        "<tg-spoiler>Spoiler</tg-spoiler>\n<code>||hidden text||</code>\n\n"
        "<b>Inline code</b>\n<code>`code here`</code>\n\n"
        "<b>Code block</b>\n<code>```\ncode here\n```</code>\n\n"
        "<b>Clickable text link</b>\n<code>[Open site](https://example.com)</code>\n\n"
        "<b>Telegram message formatting</b>\n"
        "When you set a welcome by replying to a Telegram message, hidden text links and premium custom emoji are preserved. "
        "For reliable bold, italic, underline and other styles, use the syntax examples above."
    ),
    "fillings": (
        "<b>Personalize every greeting</b>\n"
        "Use these placeholders in your welcome or goodbye text. The bot replaces them with the member's or group's details.\n\n"
        "<code>{first}</code> — member's first name\n"
        "<code>{last}</code> — member's last name\n"
        "<code>{fullname}</code> — member's full name\n"
        "<code>{mention}</code> — clickable mention of the member\n"
        "<code>{username}</code> — @username, or a mention if there is no username\n"
        "<code>{id}</code> — member's Telegram ID\n"
        "<code>{chatname}</code> — this group's name\n"
        "<code>{count}</code> — current member count, when available\n\n"
        "<b>Example</b>\n"
        "<pre>Welcome {mention}!\nYou are member #{count} in {chatname}.\nEnjoy your stay!</pre>"
    ),
    "buttons": (
        "<b>Inline buttons</b>\n\n"
        "Put each button on its own line:\n"
        "<code>[Rules](buttonurl://https://example.com/rules)</code>\n\n"
        "A plain link line also becomes a button:\n"
        "<code>[Channel](https://t.me/mychannel)</code>\n\n"
        "<b>Choose a button colour</b>\n"
        "Add the colour after the link, inside the button brackets:\n"
        "<code>:primary</code> — blue button\n"
        "<code>:success</code> — green button\n"
        "<code>:danger</code> — red button\n\n"
        "<b>Colour examples</b>\n"
        "<code>[News](buttonurl://https://t.me/news:primary)</code>\n"
        "<code>[Rules](buttonurl://https://t.me/rules:success)</code>\n"
        "<code>[Support](buttonurl://https://t.me/support:danger)</code>\n\n"
        "<b>Place buttons on the same row</b>\n"
        "Add <code>:same</code> to the next button to place it beside the previous one:\n"
        "<code>[News](buttonurl://https://t.me/news:primary)</code>\n"
        "<code>[Support](buttonurl://https://t.me/support:success:same)</code>\n\n"
        "You can add up to 8 buttons in total, with up to 4 buttons per row. "
        "Button links must use <code>http://</code>, <code>https://</code> or <code>tg://</code>. "
        "A line containing ordinary Markdown links, such as <code>[Channel](https://t.me/channel)</code>, "
        "is also converted into buttons."
    ),
    "media": (
        "<b>Set up your greetings</b>\n\n"
        "<b>Welcome commands</b>\n"
        "<code>/welcome</code> — check the setting and preview the current welcome\n"
        "<code>/welcome on</code> — turn welcomes on\n"
        "<code>/welcome off</code> — turn welcomes off\n"
        "<code>/setwelcome your text</code> — save a custom welcome\n"
        "<code>/resetwelcome</code> — restore the default welcome\n\n"
        "<b>Goodbye commands</b>\n"
        "<code>/goodbye</code> — check the setting and preview the goodbye\n"
        "<code>/goodbye on</code> / <code>/goodbye off</code> — enable or disable goodbyes\n"
        "<code>/setgoodbye your text</code> — save a custom goodbye\n"
        "<code>/resetgoodbye</code> — restore the default goodbye\n\n"
        "<b>Supported media</b>\n"
        "You can use a photo, video, GIF/animation, sticker, voice message or document. "
        "Reply to media with <code>/setwelcome</code> or <code>/setgoodbye</code>, "
        "or send the media with the command in its caption.\n\n"
        "If you use a sticker with text, the sticker is sent first and the text follows in a separate message. "
        "Text messages support up to 1000 characters; media captions support up to 1024 characters."
    ),
}


def guide_markup():
    return Markup([
        [sbtn("Markdown Formatting", "primary", callback_data="welcome_guide:markdown"),
         sbtn("Fillings", "primary", callback_data="welcome_guide:fillings")],
        [sbtn("Buttons", "primary", callback_data="welcome_guide:buttons"),
         sbtn("Media & Setup", "primary", callback_data="welcome_guide:media")],
        [sbtn("Back", "success", callback_data="help:welcome:0:0")],
    ])


def guide_back_markup():
    return Markup([[sbtn("Back", "success", callback_data="welcome_guide:home")]])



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


# ───────────────────────── media ─────────────────────────
def extract_media(m):
    """{'type', 'file_id'} for the media of message `m`, or None."""
    if m.photo:
        return {"type": "photo", "file_id": m.photo[-1].file_id}
    if m.animation:                      # before document: GIFs also carry a document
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
    """Send a welcome/goodbye (text or media + caption + buttons) to chat_id."""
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
        send = {"photo": bot.send_photo, "video": bot.send_video, "animation": bot.send_animation,
                "voice": bot.send_voice, "document": bot.send_document}[kind]
        return await send(chat_id, fid, caption=txt if has_text else None, reply_markup=kb, **fmt)

    plain = _plain(txt)                  # no tags: also drops <tg-emoji> (premium emoji) and bad nesting
    attempts = [(txt, True, {}), (plain, True, {"parse_mode": None})]
    if media and has_text:               # media itself rejected (old file_id, too long caption...): text only
        attempts.append((plain, False, {"parse_mode": None}))
    for i, (t, with_media, fmt) in enumerate(attempts):
        try:
            return await deliver(t, with_media, **fmt)
        except TelegramError as e:
            log.warning("greeting attempt %d/%d failed in %s: %s", i + 1, len(attempts), chat_id, e)
    log.error("greeting could not be sent to %s", chat_id)


# ───────────────────────── commands ─────────────────────────
def _greeting_cmds(kind, default_on, default_text):
    async def show(update, ctx):
        chat = await target(update, ctx, admin=False)
        if not chat:
            return
        cfg = db.get(f"c:{chat.id}", kind, {})
        if ctx.args and ctx.args[0].lower() in ("on", "off", "yes", "no"):
            if not await is_admin(chat, update.effective_user.id, ctx):
                return await reply(update, "Admins only.")
            cfg["on"] = ctx.args[0].lower() in ("on", "yes")
            db.put(f"c:{chat.id}", kind, cfg)
            return await reply(update, f"{kind.title()} message turned {'on' if cfg['on'] else 'off'}.")
        on = cfg.get("on", default_on)
        await reply(update, f"{kind.title()} is <b>{'on' if on else 'off'}</b>. Current message (preview):")
        await send_greeting(ctx.bot, update.effective_chat.id, cfg, default_text, update.effective_user, chat)

    async def setter(update, ctx):
        chat = await target(update, ctx)
        if not chat:
            return
        msg = update.effective_message
        rep = msg.reply_to_message
        own = msg.text or msg.caption or ""                       # video/photo sent with the command as caption
        full = md_from_entities(own, msg.entities if msg.text else msg.caption_entities)   # hidden links + premium emoji
        parts = full.split(None, 1)
        txt, media = (parts[1] if len(parts) > 1 else ""), extract_media(msg)
        if rep and not media:
            media = extract_media(rep)
        if rep:
            if not txt:                                  # text after the command wins over the caption
                txt = (md_from_entities(rep.caption, rep.caption_entities) if media
                       else md_from_entities(rep.text or rep.caption, rep.entities or rep.caption_entities)) or ""
        txt = txt.strip()
        if not txt and not media:
            return await reply(update, f"Usage: /set{kind} &lt;text&gt;, or reply to a photo / video / GIF / sticker / "
                                       "voice / document. See /markdownhelp")
        clean, rows, err = parse_buttons(txt, True)
        if err:
            return await reply(update, "⚠️ " + esc(err))
        n_emoji = len(CUSTOM_EMOJI_MD.findall(clean))
        limit = MAX_CAPTION if media and media["type"] != "sticker" else MAX_TEXT
        if visible_len(clean) > limit:
            return await reply(update, f"⚠️ Text is too long: {visible_len(clean)} characters, the limit is {limit}"
                                       f"{' for a caption' if limit == MAX_CAPTION else ' (1024 for a media caption)'}.")
        cfg = db.get(f"c:{chat.id}", kind, {})
        cfg["text"], cfg["media"], cfg["on"] = txt, media, True
        db.put(f"c:{chat.id}", kind, cfg)
        what = f" with {media['type']}" if media else ""
        nbtn = sum(len(r) for r in rows)
        what += f", {nbtn} button{'s' if nbtn != 1 else ''}" if nbtn else ""
        what += f", {n_emoji} premium emoji" if n_emoji else ""
        warn = ""
        if not nbtn and re.search(r"buttonurl", clean, re.I):
            warn = ("\n\n⚠️ No button was created. A button must be on its own line, like:\n"
                    "<code>[Rules](buttonurl://https://example.com/rules)</code>\n"
                    "I received this text:\n<code>" + esc(txt[:600]) + "</code>")
        extra = " The text is sent right after the sticker." if media and media["type"] == "sticker" and txt else ""
        await reply(update, f"{kind.title()} message saved{what}.{extra} Check it with /{kind}.{warn}")

    async def resetter(update, ctx):
        chat = await target(update, ctx)
        if chat:
            db.delete(f"c:{chat.id}", kind)
            await reply(update, f"{kind.title()} message reset to default.")

    COMMANDS[kind] = show
    COMMANDS["set" + kind] = setter
    COMMANDS["reset" + kind] = resetter


_greeting_cmds("welcome", True, DEFAULT_WELCOME)
_greeting_cmds("goodbye", False, DEFAULT_GOODBYE)


# ───────────────────────── automatic sending ─────────────────────────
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
    await send_greeting(ctx.bot, chat.id, cfg, DEFAULT_WELCOME, u, chat, count)


@left_hook
async def goodbye_left(update, ctx, u):
    chat = update.effective_chat
    cfg = db.get(f"c:{chat.id}", "goodbye", {})
    if not cfg.get("on", False) or u.is_bot:
        return
    await send_greeting(ctx.bot, chat.id, cfg, DEFAULT_GOODBYE, u, chat)
