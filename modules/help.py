
import html
import re
from telegram import InlineKeyboardMarkup as Markup
from telegram.constants import ChatType
import db
from config import OWNER_ID, POWERED_BY, START_IMAGE, START_VIDEO, HELP_IMAGE, SUPPORT_URL, UPDATES_URL
from core import (HELP, build_message, callback, command, emo, emo_icon, emoji_ids, esc, log, mention, reply, sbtn, send_log, smallcaps, user_photo)

HELP_ORDER = [
    "federation", "filters", "locks", "notes", "reports", "user",
    "welcome", "moderation", "biolink", "nsfw", "captcha", "chatbot", "copyright", "owner"
]
LABELS = {
    "federation": "Fᴇᴅᴇʀᴀᴛɪᴏɴ",
    "filters": "Fɪʟᴛᴇʀs",
    "locks": "Lᴏᴄᴋs",
    "notes": "Nᴏᴛᴇs",
    "reports": "Rᴇᴘᴏʀᴛs",
    "user": "Uѕᴇʀ",
    "welcome": "Wᴇʟᴄᴏᴍᴇ",
    "moderation": "Mᴏᴅᴇʀᴀᴛɪᴏɴ",
    "biolink": "BɪᴏLɪɴᴋ",
    "nsfw": "Nѕғᴡ",
    "captcha": "Cᴀᴘᴛᴄʜᴀ",
    "chatbot": "Cʜᴀᴛʙᴏᴛ",
    "copyright": "Cᴏᴘʏʀɪɢʜᴛ Sᴄᴀɴɴᴇʀ",
    "owner": "Oᴡɴᴇʀ"
}
PAGE_CHARS = 780
HELP_MENU_SIZE = 9


def help_sections():
    return [s for s in HELP_ORDER if s in HELP] + [s for s in HELP if s not in HELP_ORDER]


def powered_by(ctx):
    name = POWERED_BY or (ctx.bot.first_name if ctx and ctx.bot else "") or "Foxy"
    return f'<i>Powered by</i> <a href="{esc(UPDATES_URL)}">{esc(name)}</a>'


def help_header(ctx, user):
    return f"✦✦ <b>Usage Guide for {mention(user.id, user.first_name)}</b>"


def help_pages(section):
    lines = []
    for name, desc in HELP[section]:
        if " " in name:
            command_label = f"<b>{html.escape(name)}</b>"
        else:
            command_label = f"<code>/{html.escape(name)}</code>"
        safe_desc = html.escape(str(desc))
        lines.append(f"• {command_label} — {safe_desc}")
    pages, current = [], ""
    for line in lines:
        if current and len(current) + len(line) + 1 > PAGE_CHARS:
            pages.append(current)
            current = ""
        current += ("\n" if current else "") + line
    if current:
        pages.append(current)
    return pages or ["No commands are listed in this section."]


def help_text(section, ctx=None, page=0):
    pages = help_pages(section)
    page = max(0, min(page, len(pages) - 1))
    title = html.escape(LABELS.get(section, section.title()))
    more = f" ({page + 1}/{len(pages)})" if len(pages) > 1 else ""
    return (
        f"<b>{title} Commands{more}</b>\n\n"
        f"{pages[page]}\n\n"
        f"{powered_by(ctx)}"
    )


def help_markup(menu_page=0):
    names = help_sections()
    total_pages = max(1, (len(names) + HELP_MENU_SIZE - 1) // HELP_MENU_SIZE)
    menu_page = menu_page % total_pages
    start = menu_page * HELP_MENU_SIZE
    selected = names[start:start + HELP_MENU_SIZE]
    rows = [
        [sbtn(LABELS.get(s, s.title()), "primary", callback_data=f"help:{s}:0:{menu_page}")
         for s in selected[i:i + 3]]
        for i in range(0, len(selected), 3)
    ]
    prev_page = (menu_page - 1) % total_pages
    next_page = (menu_page + 1) % total_pages
    rows.append([
        sbtn("↶ Pʀᴇᴠɪᴏᴜs", "success", callback_data=f"help:menu:{prev_page}:prev"),
        sbtn("Nᴇxᴛ ↷", "success", callback_data=f"help:menu:{next_page}:next")
    ])
    return Markup(rows)


def section_markup(section, page=0, menu_page=0):
    n = len(help_pages(section))
    page = max(0, min(page, n - 1))
    rows = []
    if n > 1:
        rows.append([
            sbtn("↶ Pʀᴇᴠɪᴏᴜs", "success", callback_data=f"help:{section}:{max(0, page - 1)}:{menu_page}"),
            sbtn("Nᴇxᴛ ↷", "success", callback_data=f"help:{section}:{min(n - 1, page + 1)}:{menu_page}")
        ])
    rows.append([sbtn("✧ Bᴀᴄᴋ ✧", "danger", callback_data=f"help:back:{menu_page}")])
    return Markup(rows)


def welcome_intro_text():
    return (
        "<b>Greetings</b>\n\n"
        "Welcome new members with a custom message, and send a goodbye when someone leaves. "
        "You can personalize your text, use supported media, and add formatting and inline buttons.\n\n"
        "<b>Admin commands</b>\n"
        "• <code>/welcome</code> — preview the current welcome message and check its status.\n"
        "• <code>/welcome on</code> — enable welcome messages.\n"
        "• <code>/welcome off</code> — disable welcome messages.\n"
        "• <code>/setwelcome &lt;text&gt;</code> — set a custom welcome message, or reply to supported media.\n"
        "• <code>/resetwelcome</code> — restore the default welcome message.\n\n"
        "• <code>/goodbye</code> — preview the current goodbye message and check its status.\n"
        "• <code>/goodbye on</code> — enable goodbye messages.\n"
        "• <code>/goodbye off</code> — disable goodbye messages.\n"
        "• <code>/setgoodbye &lt;text&gt;</code> — set a custom goodbye message, or reply to supported media.\n"
        "• <code>/resetgoodbye</code> — restore the default goodbye message.\n\n"
        "<i>Select Formatting below for examples of the options supported by this bot.</i>"
    )


def welcome_intro_markup(menu_page=0):
    return Markup([[
        sbtn("✧ Bᴀᴄᴋ ✧", "danger", callback_data=f"help:back:{menu_page}"),
        sbtn("Fᴏʀᴍᴀᴛᴛɪɴɢ", "primary", callback_data="welcome_guide:home")
    ]])


async def help_image(ctx):
    if HELP_IMAGE:
        return HELP_IMAGE
    if START_IMAGE:
        return START_IMAGE
    if "start_photo" not in ctx.bot_data:
        ctx.bot_data["start_photo"] = await user_photo(ctx.bot, ctx.bot.id) or ""
    return ctx.bot_data["start_photo"]


async def send_help(update, ctx, text, kb):
    img = await help_image(ctx)
    if img:
        try:
            return await update.effective_message.reply_photo(photo=img, caption=text, reply_markup=kb)
        except Exception:
            log.warning("Help image failed", exc_info=True)
            if not HELP_IMAGE and not START_IMAGE:
                ctx.bot_data["start_photo"] = ""
    return await reply(update, text, reply_markup=kb)


async def _show(q, text, kb):
    try:
        if q.message.photo or q.message.video:
            await q.message.edit_caption(caption=text, reply_markup=kb)
        else:
            await q.message.edit_text(text, reply_markup=kb)
    except Exception as e:
        if "not modified" not in str(e).lower():
            log.warning("Help edit failed: %s", e)


@callback(r"^help:")
async def help_cb(update, ctx):
    q = update.callback_query
    arg = q.data.split(":", 1)[1]
    await q.answer()

    if arg.startswith("menu:"):
        page = arg.split(":")[1]
        page = int(page) if page.isdigit() else 0
        return await _show(q, help_header(ctx, q.from_user), help_markup(page))

    if arg.startswith("back"):
        parts = arg.split(":")
        page = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        return await _show(q, help_header(ctx, q.from_user), help_markup(page))

    parts = arg.split(":")
    section = parts[0]
    page = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    menu_page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0

    if section == "welcome":
        return await _show(q, welcome_intro_text(), welcome_intro_markup(menu_page))

    if section in HELP:
        await _show(q, help_text(section, ctx, page), section_markup(section, page, menu_page))


@command("help")
async def cmd_help(update, ctx):
    if update.effective_chat.type != ChatType.PRIVATE:
        kb = Markup([[sbtn("Help", "primary", url=f"https://t.me/{ctx.bot.username}?start=help")]])
        return await reply(update, "Contact me in private for the full command list.", reply_markup=kb)
    user = update.effective_user
    return await send_help(update, ctx, help_header(ctx, user), help_markup())


def start_content(ctx, user, custom):
    bot = esc(ctx.bot.first_name or "Lisa")
    text = (f"🖤 <b>Welcome {mention(user.id, user.first_name)}, I'm</b>\n"
            f"<b>{bot}!</b>\n"
            "<blockquote>I'm always here to chat! Let's connect, share moments, make memories, and have fun together!</blockquote>\n"
            "<i>Use /help to see all features!</i>")
    add = f"https://t.me/{ctx.bot.username}?startgroup=true&admin=delete_messages+restrict_members+pin_messages+invite_users"
    rows = [
        [sbtn("Kidnap", "danger", url=add)],
        [sbtn("Pookie", "primary", url=f"tg://user?id={OWNER_ID}"), sbtn("Homies", "success", url=SUPPORT_URL)],
        [sbtn("Thoughts", "primary", url=UPDATES_URL)]
    ]
    return text, Markup(rows)


@command("start")
async def cmd_start(update, ctx):
    user, chat = update.effective_user, update.effective_chat
    if chat.type != ChatType.PRIVATE:
        return await reply(update, "I'm alive! Use /help in private to see what I can do.")
    payload = ctx.args[0] if ctx.args else ""
    uname = f"@{esc(user.username)}" if user.username else "—"
    await send_log(ctx.bot, f"👤 <b>User started the bot</b>\nName: {mention(user.id, user.full_name)}\nUsername: {uname}\nID: <code>{user.id}</code>" + (f"\nPayload: <code>{esc(payload)}</code>" if payload else ""), photo=await user_photo(ctx.bot, user.id))
    if payload == "help":
        return await send_help(update, ctx, help_header(ctx, user), help_markup())
    if payload.startswith("rules_"):
        cid = payload[6:]
        rules = db.get(f"c:{cid}", "rules")
        if not rules:
            return await reply(update, "This chat has no rules set yet.")
        txt, kb = build_message(rules)
        return await reply(update, "<b>Rules</b>\n" + txt, reply_markup=kb)
    custom = bool(emoji_ids())
    img = START_IMAGE
    if not img:
        if "start_photo" not in ctx.bot_data:
            ctx.bot_data["start_photo"] = await user_photo(ctx.bot, ctx.bot.id) or ""
        img = ctx.bot_data["start_photo"]
    for use_custom in ((True, False) if custom else (False,)):
        text, kb = start_content(ctx, user, use_custom)
        try:
            if START_VIDEO:
                return await update.effective_message.reply_video(video=START_VIDEO, caption=text, reply_markup=kb)
            if img:
                return await update.effective_message.reply_photo(photo=img, caption=text, reply_markup=kb)
            return await reply(update, text, reply_markup=kb)
        except Exception:
            log.warning("Start media failed (premium emojis: %s)", use_custom, exc_info=True)
    text, kb = start_content(ctx, user, False)
    return await reply(update, text, reply_markup=kb)
