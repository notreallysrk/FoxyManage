
"""Anti bio-link: detect and handle links in Telegram user bios."""
import re
import time

from telegram import ChatPermissions, InlineKeyboardMarkup as Markup
from telegram.constants import ChatType

import db
from config import SUPPORT_URL, UPDATES_URL
from core import (
    gbtn, callback, command, cooldown_ok, esc, is_admin, log, mention,
    register_help, reply, resolve_user, target, temp_notice, watcher
)
from modules.guard import bio_card, protect_card, send_cards

ACTIONS = ("mute", "ban", "delete")

register_help("biolink", [
    ("biolink", "View or enable the Bio Link filter. Members with links or @usernames in their Telegram bio will receive warnings and the configured action. Usage: /biolink on or /biolink off."),
    ("biolinkaction", "Choose the action taken after the warning limit: mute, ban or delete messages. Usage: /biolinkaction mute|ban|delete."),
    ("biolinklimit", "Set the number of warnings allowed before the action is applied. Usage: /biolinklimit <1-10>. Default: 3."),
    ("biolinkallow", "Exempt a member from the Bio Link filter. Reply to their message or provide their user ID or @username."),
    ("biolinkunallow", "Remove a member from the Bio Link exemption list."),
    ("biolinkallowed", "View all members exempted from the Bio Link filter.")
])

BIO_TTL = 600
LINK_TTL = 10
_BIO = {}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
LINK_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.(?:me|dog)/|(?<![\w.@])@[A-Za-z]\w{4,31}"
    r"|\b[a-z0-9-]+\.(?:com|net|org|io|me|co|in|xyz|info|link|site|online|club|top|app|bio|ly|gg|cc|tv|vip|live|shop|store)\b)",
    re.I
)


def has_link(bio):
    return bool(LINK_RE.search(EMAIL_RE.sub(" ", bio or "")))


def bio_match(bio):
    """Return the detected link or username for the protection card."""
    clean = EMAIL_RE.sub(" ", bio or "")
    m = LINK_RE.search(clean)
    if not m:
        return ""
    tok = re.match(r"\S+", clean[m.start():])
    return (tok.group(0) if tok else m.group(0)).rstrip(".,;:!?)")[:100]


async def get_bio(ctx, uid):
    hit = _BIO.get(uid)
    if hit and time.time() - hit[0] < (LINK_TTL if has_link(hit[1]) else BIO_TTL):
        return hit[1]
    try:
        bio = (await ctx.bot.get_chat(uid)).bio or ""
    except Exception:
        bio = ""
    if len(_BIO) > 5000:
        _BIO.clear()
    _BIO[uid] = (time.time(), bio)
    return bio


def get_cfg(chat_id):
    cfg = {
        "on": False,
        "action": "mute",
        "limit": 3,
        "allow": [],
        **db.get(f"c:{chat_id}", "biolink", {})
    }
    if cfg["action"] not in ACTIONS:
        cfg["action"] = "mute"
    return cfg


def save_cfg(chat_id, cfg):
    db.put(f"c:{chat_id}", "biolink", cfg)


@command("biolink", "antibiolink")
async def cmd_biolink(update, ctx):
    chat = await target(update, ctx, admin=False)
    if not chat:
        return
    cfg = get_cfg(chat.id)
    if ctx.args and ctx.args[0].lower() in ("on", "off", "yes", "no"):
        if not await is_admin(chat, update.effective_user.id, ctx):
            return await reply(update, "⚠️ Only group administrators can change this setting.")
        cfg["on"] = ctx.args[0].lower() in ("on", "yes")
        save_cfg(chat.id, cfg)
        status = "enabled" if cfg["on"] else "disabled"
        return await reply(update, f"✅ Bio Link filter has been <b>{status}</b>.")
    await reply(
        update,
        f"🪪 <b>Bio Link Filter</b>\n\n"
        f"<b>Group:</b> {esc(chat.title)}\n"
        f"<b>Status:</b> {'✅ Enabled' if cfg['on'] else '❌ Disabled'}\n"
        f"<b>Warning limit:</b> {cfg['limit']}\n"
        f"<b>Action:</b> {cfg['action'].capitalize()}\n"
        f"<b>Exempted members:</b> {len(cfg['allow'])}\n\n"
        "<b>Available commands</b>\n"
        "/biolink on|off — Enable or disable the filter.\n"
        "/biolinklimit — Set the warning limit.\n"
        "/biolinkaction — Choose the action."
    )


@command("biolinkaction")
async def cmd_biolinkaction(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    if not ctx.args or ctx.args[0].lower() not in ACTIONS:
        return await reply(
            update,
            "⚙️ <b>Usage:</b> /biolinkaction mute|ban|delete\n\n"
            "• <b>Mute:</b> Restrict the member from sending messages.\n"
            "• <b>Ban:</b> Remove the member from the group.\n"
            "• <b>Delete:</b> Delete messages containing violations."
        )
    cfg = get_cfg(chat.id)
    cfg["action"] = ctx.args[0].lower()
    save_cfg(chat.id, cfg)
    await reply(update, f"✅ Bio Link action set to <b>{cfg['action'].capitalize()}</b>.")


@command("biolinklimit")
async def cmd_biolinklimit(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    if not ctx.args or not ctx.args[0].isdigit() or not 1 <= int(ctx.args[0]) <= 10:
        return await reply(update, "⚙️ <b>Usage:</b> /biolinklimit <1-10>\n\nSet how many warnings a member can receive before the selected action is applied.")
    cfg = get_cfg(chat.id)
    cfg["limit"] = int(ctx.args[0])
    save_cfg(chat.id, cfg)
    await reply(update, f"✅ Warning limit updated to <b>{cfg['limit']}</b>.")


@command("biolinkallow")
async def cmd_biolinkallow(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    r = await resolve_user(update, ctx, ctx.args)
    if r:
        cfg = get_cfg(chat.id)
        if r[0] not in cfg["allow"]:
            cfg["allow"].append(r[0])
        save_cfg(chat.id, cfg)
        await reply(update, f"✅ {mention(r[0], r[1])} is now exempt from the Bio Link filter.")


@command("biolinkunallow")
async def cmd_biolinkunallow(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    r = await resolve_user(update, ctx, ctx.args)
    if r:
        cfg = get_cfg(chat.id)
        cfg["allow"] = [u for u in cfg["allow"] if u != r[0]]
        save_cfg(chat.id, cfg)
        await reply(update, f"✅ {mention(r[0], r[1])} is no longer exempt from the Bio Link filter.")


@command("biolinkallowed")
async def cmd_biolinkallowed(update, ctx):
    chat = await target(update, ctx, admin=False)
    if not chat:
        return
    allow = get_cfg(chat.id)["allow"]
    await reply(
        update,
        "<b>🛡 Bio Link Exemption List</b>\n\n" + "\n".join(
            f"• {mention(u, u)}" for u in allow
        ) if allow else "ℹ️ No members are currently exempt from the Bio Link filter."
    )


def _buttons(extra=None):
    rows = [[
        gbtn("📢 Updates", url=UPDATES_URL),
        gbtn("💬 Support", url=SUPPORT_URL)
    ]]
    if extra:
        rows.insert(0, [extra])
    return Markup(rows)


FULL = dict(
    can_send_messages=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
    can_invite_users=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True
)


@watcher(40)
async def biolink_watcher(update, ctx):
    chat, user, msg = update.effective_chat, update.effective_user, update.effective_message
    if chat.type == ChatType.PRIVATE:
        return
    cfg = db.get(f"c:{chat.id}", "biolink")
    if not cfg or not cfg.get("on") or user.id in cfg.get("allow", []):
        return
    bio = await get_bio(ctx, user.id)
    if not has_link(bio):
        if db.get(f"bw:{chat.id}", user.id) is not None:
            db.delete(f"bw:{chat.id}", user.id)
        return
    if await is_admin(chat, user.id, ctx):
        return
    try:
        await msg.delete()
    except Exception:
        pass
    if not cooldown_ok((chat.id, user.id, "biolink"), 10):
        return True
    cfg = get_cfg(chat.id)
    action, limit = cfg["action"], cfg["limit"]
    n = (db.get(f"bw:{chat.id}", user.id) or 0) + 1
    reached = action != "delete" and n >= limit
    muted = False
    if action == "delete":
        db.put(f"bw:{chat.id}", user.id, n)
        result, strike = "✅ <b>Message deleted. No further action was taken.</b>", str(n)
    elif not reached:
        db.put(f"bw:{chat.id}", user.id, n)
        result = (
            f"⚠️ <b>Warning {n}/{limit}</b> — you will be "
            f"{'muted' if action == 'mute' else 'banned'} when the warning limit is reached."
        )
        strike = f"{n}/{limit}"
    else:
        db.delete(f"bw:{chat.id}", user.id)
        strike = f"{n}/{limit}"
        try:
            if action == "ban":
                await ctx.bot.ban_chat_member(chat.id, user.id)
                result = "🚫 <b>Member has been banned from the group.</b>"
            else:
                await ctx.bot.restrict_chat_member(
                    chat.id,
                    user.id,
                    ChatPermissions(can_send_messages=False)
                )
                result, muted = "🔇 <b>Member has been muted.</b>", True
        except Exception:
            log.exception("biolink action failed in %s", chat.id)
            result = "⚠️ I need permission to delete messages and restrict or ban members."
    link = bio_match(bio)
    await send_cards(
        ctx,
        chat,
        user,
        "bio",
        bio_card(user, link, n, result),
        protect_card(user, "bio", link, strike),
        muted=muted
    )
    return True


@callback(r"^bio:")
async def bio_unmute_cb(update, ctx):
    q = update.callback_query
    _, cid, uid = q.data.split(":")
    cid, uid = int(cid), int(uid)
    if q.from_user.id != uid:
        return await q.answer("⚠️ This button is only for the restricted member.", show_alert=True)
    _BIO.pop(uid, None)
    if has_link(await get_bio(ctx, uid)):
        return await q.answer(
            "⚠️ Your bio still contains a link or @username. Remove it first, then try again.",
            show_alert=True
        )
    try:
        await ctx.bot.restrict_chat_member(cid, uid, ChatPermissions(**FULL))
    except Exception:
        return await q.answer("⚠️ I couldn't restore your permissions. Please contact a group administrator.", show_alert=True)
    db.delete(f"bw:{cid}", uid)
    await q.answer("✅ Bio link removed. You have been unmuted!")
    await q.message.edit_text(
        f"✅ {mention(uid, q.from_user.first_name)} has removed the Bio Link and can now chat.",
        reply_markup=_buttons()
    )
