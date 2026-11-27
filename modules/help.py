"""/help menu and /start. Each module adds its own section with register_help().

Look of every help page: a picture on top, an underlined heading, the commands as "➻ /cmd : DESCRIPTION" inside a
quote block, a "powered by" line and a • BACK • button. Long sections are split into pages (◀ PREV / NEXT ▶)."""
import html
import re

from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup
from telegram.constants import ChatType

import db
from config import OWNER_URL, POWERED_BY, START_IMAGE, SUPPORT_URL, UPDATES_URL
from core import (HELP, build_message, callback, command, emo, emo_icon, emoji_ids, esc, log, mention, reply, sbtn,
                  send_log, smallcaps, user_photo)

# Order of the buttons in /help; sections that are not listed here are appended at the end.
HELP_ORDER = ["federation", "filters", "locks", "notes", "reports", "user", "welcome", "moderation",
              "biolink", "nsfw", "captcha", "owner"]
LABELS = {"nsfw": "NSFW", "biolink": "BioLink"}
PAGE_CHARS = 780          # body size of one help page (a photo caption may hold 1024 characters in total)


def help_sections():
    names = [s for s in HELP_ORDER if s in HELP] + [s for s in HELP if s not in HELP_ORDER]
    return names


def _shout(text):
    """Description in CAPITAL letters; /commands inside it stay as they are so they remain tappable."""
    plain = html.unescape(text)
    out = "".join(t if t.startswith(("/", "!")) else t.upper() for t in re.split(r"(\s+)", plain))
    return html.escape(out, quote=False)


def powered_by(ctx):
    name = (POWERED_BY or (ctx.bot.first_name if ctx and ctx.bot else "") or "Lisa").upper()
    return f'⊙ <b>POWERED BY :-</b> <a href="{esc(UPDATES_URL)}">⌜{esc(name)}⌟</a>'


def help_header(ctx):
    return ("⊙ <u><b>HELP MENU :</b></u>\n\n"
            "<blockquote>➻ CHOOSE A CATEGORY BELOW TO SEE ITS COMMANDS.\n"
            "➻ ALL COMMANDS WORK WITH THE FOLLOWING: / !</blockquote>\n\n" + powered_by(ctx))


def help_pages(section):
    """Command lines of a section, split into pages that fit in a photo caption."""
    lines = []
    for name, desc in HELP[section]:
        head = f"/{name}" if " " not in name else name
        lines.append(f"➻ {head} : {_shout(desc)}")
    pages, cur = [], ""
    for ln in lines:
        if cur and len(cur) + len(ln) + 1 > PAGE_CHARS:
            pages.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + ln
    if cur:
        pages.append(cur)
    return pages or ["➻ NO COMMANDS."]


def help_text(section, ctx=None, page=0):
    pages = help_pages(section)
    page = max(0, min(page, len(pages) - 1))
    title = _shout(LABELS.get(section, section.title()))
    more = f" ({page + 1}/{len(pages)})" if len(pages) > 1 else ""
    return (f"⊙ <u><b>{title} COMMANDS{more} :</b></u>\n\n"
            f"<blockquote>{pages[page]}</blockquote>\n\n" + powered_by(ctx))


def help_markup():
    names = help_sections()
    rows = [[sbtn(LABELS.get(s, s.title()), "primary", callback_data=f"help:{s}") for s in names[i:i + 2]]
            for i in range(0, len(names), 2)]
    rows.append([sbtn("close", "danger", callback_data="help:close")])
    return Markup(rows)


def section_markup(section, page=0):
    n, rows = len(help_pages(section)), []
    page = max(0, min(page, n - 1))
    if n > 1:
        nav = []
        if page > 0:
            nav.append(sbtn("◀ PREV", "primary", callback_data=f"help:{section}:{page - 1}"))
        if page < n - 1:
            nav.append(sbtn("NEXT ▶", "primary", callback_data=f"help:{section}:{page + 1}"))
        rows.append(nav)
    rows.append([sbtn("• BACK •", "success", callback_data="help:back")])
    return Markup(rows)


async def help_image(ctx):
    """Picture for the help pages: START_IMAGE, else the bot's profile picture ('' = none, text only)."""
    if START_IMAGE:
        return START_IMAGE
    if "start_photo" not in ctx.bot_data:
        ctx.bot_data["start_photo"] = await user_photo(ctx.bot, ctx.bot.id) or ""
    return ctx.bot_data["start_photo"]


async def send_help(update, ctx, text, kb):
    """Help message with the picture on top; plain text if there is no picture or it cannot be sent."""
    img = await help_image(ctx)
    if img:
        try:
            return await update.effective_message.reply_photo(img, caption=text, reply_markup=kb)
        except Exception:
            log.warning("help picture failed, sending text only", exc_info=True)
            if not START_IMAGE:
                ctx.bot_data["start_photo"] = ""
    return await reply(update, text, reply_markup=kb)


async def _show(q, text, kb):
    """Edit the help message in place (a picture message keeps its picture and only the caption changes)."""
    try:
        if q.message.photo:
            await q.message.edit_caption(caption=text, reply_markup=kb)
        else:
            await q.message.edit_text(text, reply_markup=kb)
    except Exception as e:
        if "not modified" not in str(e).lower():
            log.warning("help edit failed: %s", e)


@callback(r"^help:")
async def help_cb(update, ctx):
    q = update.callback_query
    arg = q.data.split(":", 1)[1]
    await q.answer()
    if arg == "close":
        return await q.message.delete()
    if arg == "back":
        return await _show(q, help_header(ctx), help_markup())
    section, page = arg, 0
    if ":" in arg:
        section, _, p = arg.rpartition(":")
        page = int(p) if p.isdigit() else 0
    if section in HELP:
        await _show(q, help_text(section, ctx, page), section_markup(section, page))


@command("help")
async def cmd_help(update, ctx):
    if update.effective_chat.type != ChatType.PRIVATE:
        kb = Markup([[sbtn("Help", "primary", url=f"https://t.me/{ctx.bot.username}?start=help")]])
        return await reply(update, "Contact me in private for the full command list.", reply_markup=kb)
    await send_help(update, ctx, help_header(ctx), help_markup())


def start_content(ctx, user, custom):
    sc = smallcaps
    e = lambda s: emo(s, custom)
    bot = esc(ctx.bot.first_name or "Lisa")
    text = (f"👋 <b>HEY ~ {mention(user.id, user.first_name)} / ‹3, I'M</b>\n"
            f"<b>{bot}</b>\n\n"
            f"{e('reports')} <b>BAN • MUTE • WARN • LOCK • FILTER</b>\n"
            "<b>KEEP YOUR GROUP CLEAN &amp; SAFE 24/7.</b>\n\n"
            "<blockquote>"
            f"{e('moderation')} <b>Moderation</b>: ban, mute, kick, warn\n"
            f"{e('locks')} <b>Locks &amp; Filters</b>: 24 lock types, keyword filters\n"
            f"{e('biolink')} <b>BioLink</b>: blocks users with a link in their bio\n"
            f"{e('nsfw')} <b>NSFW</b>: removes adult text, images and stickers\n"
            f"{e('welcome')} <b>Welcome</b>: text or media with buttons\n"
            f"{e('notes')} <b>Notes &amp; Rules</b>: save once, share anytime\n"
            f"{e('federation')} <b>Federations</b>: ban a user in many groups\n"
            f"{e('reports')} <b>Reports</b>: call the admins with @admin"
            "</blockquote>\n\n"
            f"{e('spark')} <b>ADD ME TO YOUR GROUP &amp; GIVE ME DELETE MESSAGES &amp; RESTRICT MEMBERS RIGHTS.</b>")
    add = f"https://t.me/{ctx.bot.username}?startgroup=true&admin=delete_messages+restrict_members+pin_messages+invite_users"
    ic = lambda s: emo_icon(s, custom)
    rows = [[sbtn("➕ ADD ME IN YOUR GROUP ➕", "success", url=add)]]
    row2 = []
    if OWNER_URL:
        row2.append(sbtn("💬 OWNER", "primary", url=OWNER_URL))
    row2.append(sbtn("💁 SUPPORT", "primary", url=SUPPORT_URL))
    rows.append(row2)
    rows.append([sbtn("📚 HELP AND COMMANDS", "success", callback_data="help:back")])
    return text, Markup(rows)


@command("start")
async def cmd_start(update, ctx):
    user, chat = update.effective_user, update.effective_chat
    if chat.type != ChatType.PRIVATE:
        return await reply(update, "I'm alive! Use /help in private to see what I can do.")
    payload = ctx.args[0] if ctx.args else ""
    # Logger: every /start in private is reported, as many times as the user presses it
    uname = f"@{esc(user.username)}" if user.username else "—"
    await send_log(ctx.bot, f"👤 <b>User started the bot</b>\n"
                            f"Name: {mention(user.id, user.full_name)}\n"
                            f"Username: {uname}\n"
                            f"ID: <code>{user.id}</code>" + (f"\nPayload: <code>{esc(payload)}</code>" if payload else ""),
                   photo=await user_photo(ctx.bot, user.id))
    if payload == "help":
        return await send_help(update, ctx, help_header(ctx), help_markup())
    if payload.startswith("rules_"):
        cid = payload[6:]
        rules = db.get(f"c:{cid}", "rules")
        if not rules:
            return await reply(update, "This chat has no rules set yet.")
        txt, kb = build_message(rules)
        return await reply(update, "<b>Rules</b>\n\n" + txt, reply_markup=kb)
    custom = bool(emoji_ids())                           # premium emojis are set: try them first
    text, kb = start_content(ctx, user, custom)
    img = START_IMAGE
    if not img:                                           # the bot's own profile picture, looked up once
        if "start_photo" not in ctx.bot_data:
            ctx.bot_data["start_photo"] = await user_photo(ctx.bot, ctx.bot.id) or ""
        img = ctx.bot_data["start_photo"]
    for use_custom in ((True, False) if custom else (False,)):    # premium emojis first, then plain emojis
        text, kb = start_content(ctx, user, use_custom)
        for pic in ((img, "") if img else ("",)):                  # then the picture, then plain text
            try:
                if pic:
                    return await update.effective_message.reply_photo(pic, caption=text, reply_markup=kb)
                return await reply(update, text, reply_markup=kb)
            except Exception:
                log.warning("start message failed (premium emojis: %s, picture: %s)", use_custom, bool(pic), exc_info=True)
                if pic and not use_custom:
                    ctx.bot_data["start_photo"] = ""               # do not try this picture again
