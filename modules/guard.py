
"""Shared protection cards and admin actions for Bio Link and NSFW detection."""
from telegram import ChatPermissions, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

import db
from config import FOOTER_TEXT, UPDATES_URL
from core import callback, esc, fmt_time, is_admin, log, mention, now, temp_notice, user_photo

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
    can_send_voice_notes=True,
)

# kind -> (settings scope, counter scope, icon, label)
KINDS = {
    "bio": ("biolink", "bw", "🪪", "Bio Link"),
    "nsfw": ("nsfw", "nw", "🔞", "NSFW"),
}

TEMP_SECONDS = 60


def _btn(text, style="success", **kw):
    if style:
        kw["api_kwargs"] = {"style": style}
    return Btn(text, **kw)


def footer():
    return f'✦ <a href="{esc(UPDATES_URL)}">{esc(FOOTER_TEXT)}</a> ✦'


def buttons(bot, kind, uid, muted=False, unmuted=False, whitelisted=False):
    add = (
        f"https://t.me/{bot.username}?startgroup=true"
        "&admin=delete_messages+restrict_members+pin_messages+invite_users"
    )

    top = []

    if muted:
        top.append(_btn("🔊 Unmute User", "danger", callback_data=f"gu:um:{kind}:{uid}"))
    elif unmuted:
        top.append(_btn("✅ User Unmuted", callback_data="gu:noop"))

    top.append(_btn("➕ Add Bot to Group", "success", url=add))

    last = (
        _btn("✅ User Whitelisted", callback_data="gu:noop")
        if whitelisted
        else _btn("🛡 Whitelist User", "primary", callback_data=f"gu:wl:{kind}:{uid}")
    )

    return Markup([top, [last]])


def bio_card(user, link, n, result):
    return (
        "<blockquote>🪪 <b>Bio Link Detected</b>\n"
        "🗑 <b>Action:</b> Message deleted — a link was found in the user's bio.\n"
        "🛡 <b>Required:</b> Remove the bio link or request admin whitelisting.\n\n"
        f"👤 <b>User:</b> {mention(user.id, user.first_name)}\n"
        f"🪪 <b>Detected Link:</b> {esc(link)}\n"
        f"⚠️ <b>Warnings:</b> {n}\n"
        f"{result}\n\n"
        f"{footer()}</blockquote>"
    )


def nsfw_card(user, what, n, result=""):
    return (
        "<blockquote>🔞 <b>NSFW Content Detected</b>\n"
        "🗑 <b>Action:</b> Message deleted — inappropriate content was detected.\n"
        "🛡 <b>Required:</b> Follow the group's content guidelines or request admin whitelisting.\n\n"
        f"👤 <b>User:</b> {mention(user.id, user.first_name)}\n"
        f"🔎 <b>Detected:</b> {esc(what)}\n"
        f"⚠️ <b>Warnings:</b> {n}\n"
        + (f"{result}\n" if result else "")
        + f"\n{footer()}</blockquote>"
    )


def protect_card(user, kind, match, strike):
    _, _, icon, label = KINDS[kind]

    return (
        "<blockquote>🛡 <b>Protection Log</b>\n"
        f"👤 <b>User:</b> {mention(user.id, user.first_name)} (<code>{user.id}</code>)\n"
        f"🔎 <b>Protection Type:</b> {icon} {label}\n"
        f"📌 <b>Matched Content:</b> {esc(match)}\n"
        f"⚠️ <b>Strike:</b> {strike}\n"
        "✅ <b>Status:</b> Protection active\n"
        f"🕒 <b>Time:</b> {fmt_time(now())}</blockquote>"
    )


async def send_cards(ctx, chat, user, kind, card, protect, muted=False):
    """Send detection and protection cards; both are removed after one minute."""
    kb = buttons(ctx.bot, kind, user.id, muted=muted)
    photo = await user_photo(ctx.bot, user.id)

    try:
        await temp_notice(
            ctx,
            chat.id,
            card,
            TEMP_SECONDS,
            photo=photo,
            reply_markup=kb,
        )
        await temp_notice(ctx, chat.id, protect, TEMP_SECONDS)
    except Exception:
        log.exception("Could not send protection cards in chat %s", chat.id)


async def _restore(ctx, chat_id, uid):
    """Restore the group's normal permissions for a restricted user."""
    try:
        perms = (await ctx.bot.get_chat(chat_id)).permissions
    except Exception:
        perms = None

    await ctx.bot.restrict_chat_member(
        chat_id,
        uid,
        perms or ChatPermissions(**FULL),
    )


@callback(r"^gu:")
async def guard_buttons(update, ctx):
    q = update.callback_query
    parts = q.data.split(":")

    if len(parts) < 2:
        return await q.answer()

    if parts[1] == "noop":
        return await q.answer()

    chat = q.message.chat

    if not await is_admin(chat, q.from_user.id, ctx):
        return await q.answer(
            "Only group administrators can use this action.",
            show_alert=True,
        )

    try:
        kind, uid = parts[2], int(parts[3])
    except (IndexError, ValueError):
        return await q.answer("Invalid protection action.", show_alert=True)

    if kind not in KINDS:
        return await q.answer()

    scope, counter = KINDS[kind][0], KINDS[kind][1]

    labels = [
        b.text
        for row in q.message.reply_markup.inline_keyboard
        for b in row
    ]

    was_muted = "🔊 Unmute User" in labels
    was_whitelisted = "✅ User Whitelisted" in labels

    if parts[1] == "um":
        try:
            await _restore(ctx, chat.id, uid)
        except Exception:
            return await q.answer(
                "Unable to restore permissions. Please check my Restrict Members permission.",
                show_alert=True,
            )

        await q.answer("User successfully unmuted!")

        kb = buttons(
            ctx.bot,
            kind,
            uid,
            unmuted=True,
            whitelisted=was_whitelisted,
        )

    elif parts[1] == "wl":
        cfg = db.get(f"c:{chat.id}", scope, {})
        allow = cfg.setdefault("allow", [])

        if uid not in allow:
            allow.append(uid)

        db.put(f"c:{chat.id}", scope, cfg)
        db.delete(f"{counter}:{chat.id}", uid)

        if was_muted:
            try:
                await _restore(ctx, chat.id, uid)
            except Exception:
                log.warning(
                    "Whitelist: could not unmute user %s in chat %s",
                    uid,
                    chat.id,
                )

        await q.answer("User successfully whitelisted!")

        kb = buttons(
            ctx.bot,
            kind,
            uid,
            unmuted=was_muted or "✅ User Unmuted" in labels,
            whitelisted=True,
        )

    else:
        return await q.answer("Unknown protection action.", show_alert=True)

    try:
        await q.edit_message_reply_markup(kb)
    except Exception:
        pass
