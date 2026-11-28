
"""Interactive Locks: native Telegram permissions with fallback moderation."""
import re
import httpx
from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, ChatPermissions
import db
from config import TOKEN
from core import callback, command, esc, is_admin, join_hook, log, register_help, reply, target, watcher

register_help("locks", [
    ("locks", "Open the interactive locks and permissions panel."),
    ("lock", "Lock a content type. Usage: /lock <type>"),
    ("unlock", "Unlock a content type. Usage: /unlock <type>"),
    ("locktype", "Browse all available lock types."),
])

LOCKS = {
    "text": "Blocks members from sending messages. Telegram has no separate text-only permission.",
    "media": "Blocks photos, videos, audio, documents, stickers, GIFs and voice messages.",
    "photo": "Photos and images.",
    "video": "Videos.",
    "audio": "Audio files and music.",
    "voice": "Voice messages.",
    "document": "Files and documents.",
    "sticker": "Stickers. Telegram also blocks GIFs with this permission.",
    "gif": "GIFs and animations. Telegram also blocks stickers with this permission.",
    "poll": "Polls and quizzes.",
    "contact": "Shared contact cards.",
    "forward": "Forwarded messages.",
    "url": "Links and URLs.",
    "invitelink": "Telegram group and channel invite links.",
    "command": "Bot commands sent by members.",
    "button": "Messages containing inline buttons.",
    "bots": "Adding bots by non-admin members.",
    "email": "Messages containing email addresses.",
    "game": "Telegram games.",
    "inline": "Messages sent through inline bots.",
    "location": "Locations and venues.",
    "phone": "Messages containing phone numbers.",
    "rtl": "Right-to-left text, including Arabic and Hebrew.",
    "videonote": "Round video notes.",
    "all": "All messages and content from non-admin members.",
}

LABELS = {
    "text": ("📝", "Messages"),
    "media": ("🖼", "All Media"),
    "photo": ("📸", "Photos"),
    "video": ("🎥", "Videos"),
    "audio": ("🎵", "Audios"),
    "voice": ("🎤", "Voice"),
    "document": ("📁", "Docs"),
    "sticker": ("👾", "Stickers"),
    "gif": ("🎞", "GIFs"),
    "poll": ("📊", "Polls"),
    "contact": ("👤", "Contacts"),
    "forward": ("↪️", "Forwards"),
    "url": ("🔗", "Links"),
    "invitelink": ("🔒", "Invite Links"),
    "command": ("⌨️", "Commands"),
    "button": ("🔘", "Buttons"),
    "bots": ("🤖", "Bots"),
    "email": ("✉️", "Emails"),
    "game": ("🎮", "Games"),
    "inline": ("🔎", "Inline"),
    "location": ("📍", "Locations"),
    "phone": ("📞", "Phone"),
    "rtl": ("🔤", "RTL Text"),
    "videonote": ("📹", "Video Notes"),
    "all": ("🚫", "All Messages"),
}

LOCKS_PER_PAGE = 10
BASE_PERMISSION_KEY = "lock_permissions_base"

PERMISSION_FIELDS = (
    "can_send_messages",
    "can_send_audios",
    "can_send_documents",
    "can_send_photos",
    "can_send_videos",
    "can_send_video_notes",
    "can_send_voice_notes",
    "can_send_polls",
    "can_send_other_messages",
    "can_add_web_page_previews",
)

MEDIA_PERMISSIONS = (
    "can_send_audios",
    "can_send_documents",
    "can_send_photos",
    "can_send_videos",
    "can_send_video_notes",
    "can_send_voice_notes",
    "can_send_other_messages",
)

ALL_PERMISSIONS = (
    "can_send_messages",
    "can_send_audios",
    "can_send_documents",
    "can_send_photos",
    "can_send_videos",
    "can_send_video_notes",
    "can_send_voice_notes",
    "can_send_polls",
    "can_send_other_messages",
)

NATIVE_LOCKS = {
    "text",
    "media",
    "photo",
    "video",
    "audio",
    "voice",
    "document",
    "sticker",
    "gif",
    "poll",
    "videonote",
    "all",
}

LOCK_PERMISSIONS = {
    "text": ("can_send_messages",),
    "media": MEDIA_PERMISSIONS,
    "photo": ("can_send_photos",),
    "video": ("can_send_videos",),
    "audio": ("can_send_audios",),
    "voice": ("can_send_voice_notes",),
    "document": ("can_send_documents",),
    "sticker": ("can_send_other_messages",),
    "gif": ("can_send_other_messages",),
    "poll": ("can_send_polls",),
    "videonote": ("can_send_video_notes",),
    "all": ALL_PERMISSIONS,
}

RTL_RE = re.compile(r"[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F]")
INVITE_RE = re.compile(r"(t\.me/(joinchat|\+)|telegram\.me/joinchat)", re.I)


def get_locked(chat_id):
    return set(db.get(f"c:{chat_id}", "locks", []) or [])


def save_locked(chat_id, locked):
    db.put(f"c:{chat_id}", "locks", sorted(locked))


def get_permission_base(chat_id):
    return db.get(f"c:{chat_id}", BASE_PERMISSION_KEY, None)


def save_permission_base(chat_id, permissions):
    db.put(f"c:{chat_id}", BASE_PERMISSION_KEY, permissions)


async def capture_base_permissions(chat, ctx):
    fresh_chat = await ctx.bot.get_chat(chat.id)
    current = getattr(fresh_chat, "permissions", None)

    if current is None:
        raise RuntimeError(
            "Telegram did not return the group's default permissions. "
            "Cannot safely save permissions for restoration."
        )

    base = {}
    for field in PERMISSION_FIELDS:
        value = getattr(current, field, None)
        base[field] = value

    save_permission_base(chat.id, base)
    return base


async def apply_native_permissions(chat, ctx, locked):
    native_locked = set(locked) & NATIVE_LOCKS
    base = get_permission_base(chat.id)

    try:
        if native_locked and base is None:
            base = await capture_base_permissions(chat, ctx)

        if not native_locked:
            if base is None:
                return True, "No native permission changes to restore."

            permissions = ChatPermissions(**base)
            await ctx.bot.set_chat_permissions(
                chat_id=chat.id,
                permissions=permissions,
                use_independent_chat_permissions=True,
            )
            save_permission_base(chat.id, None)
            return True, "Original group permissions restored."

        updated = dict(base)
        for name in native_locked:
            for permission in LOCK_PERMISSIONS[name]:
                updated[permission] = False

        permissions = ChatPermissions(**updated)
        await ctx.bot.set_chat_permissions(
            chat_id=chat.id,
            permissions=permissions,
            use_independent_chat_permissions=True,
        )
        return True, "Telegram permissions updated."

    except Exception as error:
        log.warning(
            "Native lock permission update failed in chat %s: %s",
            chat.id,
            error,
            exc_info=True,
        )
        return False, str(error)


def lock_keyboard(chat_id, page=0):
    names = list(LOCKS)
    total = max(1, (len(names) + LOCKS_PER_PAGE - 1) // LOCKS_PER_PAGE)
    page = max(0, min(page, total - 1))
    locked = get_locked(chat_id)
    rows = []

    for name in names[page * LOCKS_PER_PAGE:(page + 1) * LOCKS_PER_PAGE]:
        emoji, label = LABELS[name]
        status = "🔴 Locked" if name in locked else "🟢 Unlocked"
        style = "danger" if name in locked else "success"
        rows.append([
            Btn(
                f"{emoji} {label}",
                callback_data=f"locks:toggle:{name}:{page}",
                api_kwargs={"style": "primary"},
            ),
            Btn(
                status,
                callback_data=f"locks:toggle:{name}:{page}",
                api_kwargs={"style": style},
            ),
            Btn(
                "❓",
                callback_data=f"locks:info:{name}:{page}",
                api_kwargs={"style": "primary"},
            ),
        ])

    previous = (
        Btn("◀️", callback_data=f"locks:page:{page - 1}", api_kwargs={"style": "danger"})
        if page else
        Btn("◀️", callback_data="locks:noop", api_kwargs={"style": "danger"})
    )
    close = Btn("❌", callback_data="locks:close", api_kwargs={"style": "danger"})
    next_page = (
        Btn("▶️", callback_data=f"locks:page:{page + 1}", api_kwargs={"style": "primary"})
        if page < total - 1 else
        Btn("▶️", callback_data="locks:noop", api_kwargs={"style": "primary"})
    )
    rows.append([previous, close, next_page])
    return Markup(rows), page, total


def lock_panel_text(chat, page, total):
    locked = get_locked(chat.id)
    return (
        f"🔒 Permissions & Locks • 🦊 {esc(chat.title or 'Group')}\n"
        f"(Page {page + 1}/{total})\n"
        f"Locked types: {len(locked)}/{len(LOCKS)}\n"
        "🟢 Unlocked  |  🔴 Locked\n\n"
        "Native Telegram permissions are used where supported.\n"
        "Other lock types use the moderation watcher.\n\n"
        "Tap buttons to toggle permissions or ❓ for details."
    )


def lock_navigation_markup(page, total):
    previous = Btn(
        "◀️",
        callback_data=f"locks:page:{page - 1}" if page > 0 else "locks:noop",
        api_kwargs={"style": "danger"},
    )
    close = Btn("❌", callback_data="locks:close", api_kwargs={"style": "danger"})
    next_page = Btn(
        "▶️",
        callback_data=f"locks:page:{page + 1}" if page < total - 1 else "locks:noop",
        api_kwargs={"style": "primary"},
    )
    return Markup([[previous, close, next_page]]).to_dict()


def lock_panel_rich(chat, page):
    names = list(LOCKS)
    total = max(1, (len(names) + LOCKS_PER_PAGE - 1) // LOCKS_PER_PAGE)
    page = max(0, min(page, total - 1))
    locked = get_locked(chat.id)
    rows = [
        '<tr><th align="center">Lock Name</th>'
        '<th align="center">Lock Status</th>'
        '<th align="center">Usage</th></tr>'
    ]

    current = names[page * LOCKS_PER_PAGE:(page + 1) * LOCKS_PER_PAGE]
    for name in current:
        emoji, label = LABELS[name]
        active = name in locked
        status = "🔴 Locked" if active else "🟢 Unlocked"
        style = "danger" if active else "success"
        rows.append(
            "<tr>"
            f'<td align="center" valign="middle"><tg-button type="callback_data" data="locks:toggle:{name}:{page}">&nbsp;&nbsp;{emoji} {label}&nbsp;&nbsp;</tg-button></td>'
            f'<td align="center" valign="middle"><tg-button type="callback_data" style="{style}" data="locks:toggle:{name}:{page}">&nbsp;&nbsp;{status}&nbsp;&nbsp;</tg-button></td>'
            f'<td align="center" valign="middle"><tg-button type="callback_data" style="primary" data="locks:info:{name}:{page}">&nbsp;&nbsp;❓&nbsp;&nbsp;</tg-button></td>'
            "</tr>"
        )

    title = esc(chat.title or "Group")
    html = (
        f"<h2>🔒 Permissions &amp; Locks • 🦊 {title}</h2>"
        f"<p>(Page {page + 1}/{total})</p>"
        f"<table bordered striped>{''.join(rows)}</table>"
        "<blockquote>Tap buttons to toggle permissions or ❓ for lock usage.</blockquote>"
    )
    return html, total


async def rich_api(method, payload):
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"https://api.telegram.org/bot{TOKEN}/{method}",
            json=payload,
        )
        data = response.json()

    if not data.get("ok"):
        raise RuntimeError(data.get("description", f"{method} failed"))
    return data.get("result")


async def show_locks_panel(update, ctx, chat, message=None, page=0):
    html, total = lock_panel_rich(chat, page)

    try:
        if message is None:
            await rich_api("sendRichMessage", {
                "chat_id": chat.id,
                "rich_message": {"html": html},
                "reply_markup": lock_navigation_markup(page, total),
            })
        else:
            await rich_api("editMessageText", {
                "chat_id": message.chat_id,
                "message_id": message.message_id,
                "rich_message": {"html": html},
                "reply_markup": lock_navigation_markup(page, total),
            })
    except Exception:
        log.warning(
            "Rich Locks panel failed; using standard message fallback.",
            exc_info=True,
        )
        markup, page, total = lock_keyboard(chat.id, page)
        text = lock_panel_text(chat, page, total)

        if message is None:
            await reply(update, text, reply_markup=markup)
        else:
            await message.edit_text(text, reply_markup=markup)


async def update_lock_state(chat, ctx, locked):
    success, error = await apply_native_permissions(chat, ctx, locked)
    if not success:
        return False, error
    return True, None


@command("locks")
async def cmd_locks(update, ctx):
    chat = await target(update, ctx)
    if chat:
        await show_locks_panel(update, ctx, chat)


@command("locktype", "locktypes")
async def cmd_locktype(update, ctx):
    rows = [
        [
            Btn(
                f"🔒 {name.title()}",
                callback_data=f"locks:info:{name}:0",
                api_kwargs={"style": "primary"},
            )
        ]
        for name in LOCKS
    ]
    rows.append([Btn("⬅️ Locks Panel", callback_data="locks:page:0")])
    await reply(
        update,
        "📚 Available Lock Types\n\nSelect a lock type to see what it blocks.",
        reply_markup=Markup(rows),
    )


@callback(r"^locks:")
async def locks_callback(update, ctx):
    query = update.callback_query
    if not query:
        return

    parts = query.data.split(":")
    if len(parts) < 2:
        await query.answer()
        return

    action = parts[1]
    chat = await target(update, ctx)

    if not chat:
        await query.answer(
            "Connect to a group as an admin first.",
            show_alert=True,
        )
        return

    if not await is_admin(chat, update.effective_user.id, ctx):
        await query.answer(
            "Only group admins can change lock settings.",
            show_alert=True,
        )
        return

    if action == "close":
        try:
            await query.message.delete()
        except Exception:
            pass
        await query.answer("Locks panel closed.")
        return

    if action == "noop":
        await query.answer()
        return

    if action == "page":
        try:
            page = int(parts[2])
        except (IndexError, ValueError):
            page = 0
        await show_locks_panel(
            update,
            ctx,
            chat,
            message=query.message,
            page=page,
        )
        await query.answer()
        return

    if action == "info":
        if len(parts) < 3 or parts[2] not in LOCKS:
            await query.answer("Unknown lock type.", show_alert=True)
            return

        name = parts[2]
        status = "🔴 Locked" if name in get_locked(chat.id) else "🟢 Unlocked"
        details = (
            f"{LABELS[name][1]}\n\n"
            f"{LOCKS[name]}\n\n"
            f"Status: {status}"
        )
        await query.answer(details, show_alert=True)
        return

    if action == "toggle":
        if len(parts) < 4 or parts[2] not in LOCKS:
            await query.answer("Unknown lock type.", show_alert=True)
            return

        name = parts[2]
        try:
            page = int(parts[3])
        except ValueError:
            page = 0

        locked = get_locked(chat.id)
        previous = set(locked)

        if name in locked:
            locked.remove(name)
            notice = f"🟢 {LABELS[name][1]} unlocked."
        else:
            locked.add(name)
            notice = f"🔴 {LABELS[name][1]} locked."

        success, error = await update_lock_state(chat, ctx, locked)

        if not success:
            await query.answer(
                f"Could not update Telegram permissions: {error[:180]}",
                show_alert=True,
            )
            return

        save_locked(chat.id, locked)
        await show_locks_panel(
            update,
            ctx,
            chat,
            message=query.message,
            page=page,
        )
        await query.answer(notice)
        return

    await query.answer()


@command("lock")
async def cmd_lock(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    names = [arg.lower() for arg in ctx.args]
    if not names:
        await reply(
            update,
            "Usage: /lock <type>\n"
            "Example: /lock sticker\n\n"
            "Use /locks to browse all lock types.",
        )
        return

    invalid = [name for name in names if name not in LOCKS]
    if invalid:
        await reply(
            update,
            "Unknown lock type: " + ", ".join(invalid) +
            "\nUse /locktype to see available types.",
        )
        return

    locked = get_locked(chat.id)
    locked.update(names)

    success, error = await update_lock_state(chat, ctx, locked)
    if not success:
        await reply(
            update,
            "⚠️ Could not update Telegram permissions.\n"
            f"Reason: {esc(error)}",
        )
        return

    save_locked(chat.id, locked)
    await reply(
        update,
        "🔴 Locked: " + ", ".join(names) +
        "\n\nNative Telegram permissions applied where supported.\n"
        "Use /locks to manage permissions.",
    )


@command("unlock")
async def cmd_unlock(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    names = [arg.lower() for arg in ctx.args]
    if not names:
        await reply(
            update,
            "Usage: /unlock <type>\n"
            "Example: /unlock sticker\n\n"
            "Use /locks to browse all lock types.",
        )
        return

    invalid = [name for name in names if name not in LOCKS]
    if invalid:
        await reply(
            update,
            "Unknown lock type: " + ", ".join(invalid) +
            "\nUse /locktype to see available types.",
        )
        return

    locked = get_locked(chat.id)
    locked.difference_update(names)

    success, error = await update_lock_state(chat, ctx, locked)
    if not success:
        await reply(
            update,
            "⚠️ Could not restore Telegram permissions.\n"
            f"Reason: {esc(error)}",
        )
        return

    save_locked(chat.id, locked)
    await reply(
        update,
        "🟢 Unlocked: " + ", ".join(names) +
        "\n\nOriginal permissions restored where applicable.\n"
        "Use /locks to manage permissions.",
    )


def violations(msg):
    found = {"all"}
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    entity_types = {entity.type for entity in entities}
    text = msg.text or msg.caption or ""

    if msg.audio:
        found.add("audio")
    if msg.reply_markup and getattr(msg.reply_markup, "inline_keyboard", None):
        found.add("button")
    if "bot_command" in entity_types:
        found.add("command")
    if msg.contact:
        found.add("contact")
    if msg.document and not msg.animation:
        found.add("document")
    if "email" in entity_types:
        found.add("email")
    if msg.forward_origin:
        found.add("forward")
    if msg.game:
        found.add("game")
    if msg.animation:
        found.add("gif")
    if msg.via_bot:
        found.add("inline")
    if INVITE_RE.search(text) or any(
        entity.type == "text_link" and INVITE_RE.search(entity.url or "")
        for entity in entities
    ):
        found.add("invitelink")
    if msg.location or msg.venue:
        found.add("location")
    if "phone_number" in entity_types:
        found.add("phone")
    if msg.photo:
        found.add("photo")
    if msg.poll:
        found.add("poll")
    if RTL_RE.search(text):
        found.add("rtl")
    if msg.sticker:
        found.add("sticker")
    if msg.text and "bot_command" not in entity_types:
        found.add("text")
    if entity_types & {"url", "text_link"}:
        found.add("url")
    if msg.video:
        found.add("video")
    if msg.video_note:
        found.add("videonote")
    if msg.voice:
        found.add("voice")

    if (
        msg.photo or msg.video or msg.audio or msg.voice or
        msg.document or msg.animation or msg.sticker or msg.video_note
    ):
        found.add("media")

    return found


@join_hook(20)
async def bots_lock_join(update, ctx, user, adder_admin):
    chat = update.effective_chat
    if (
        user.is_bot and
        "bots" in get_locked(chat.id) and
        not adder_admin and
        user.id != ctx.bot.id
    ):
        try:
            await ctx.bot.ban_chat_member(chat.id, user.id)
        except Exception:
            pass
        return True


@watcher(30)
async def lock_watcher(update, ctx):
    chat = update.effective_chat
    user = update.effective_user
    msg = update.effective_message

    if not chat or not user or not msg:
        return

    locked = get_locked(chat.id)
    if not locked:
        return

    # Native Telegram permission locks must not trigger message deletion.
    fallback_locks = locked - NATIVE_LOCKS
    if not fallback_locks:
        return

    if violations(msg) & fallback_locks and not await is_admin(
        chat,
        user.id,
        ctx,
    ):
        try:
            await msg.delete()
        except Exception:
            pass
        return True
