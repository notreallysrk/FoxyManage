
"""Interactive Locks: manage group content permissions from a button panel."""

import re

from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Markup

import db
from core import (
    callback,
    command,
    esc,
    is_admin,
    join_hook,
    register_help,
    reply,
    target,
    watcher,
)


register_help("locks", [
    ("locks", "Open the interactive locks and permissions panel."),
    ("lock", "Lock a content type. Usage: /lock <type>"),
    ("unlock", "Unlock a content type. Usage: /unlock <type>"),
    ("locktype", "Browse all available lock types."),
])


LOCKS = {
    "audio": "Audio files and music.",
    "bots": "Adding bots by non-admin members.",
    "button": "Messages containing inline buttons.",
    "command": "Bot commands sent by members.",
    "contact": "Shared contact cards.",
    "document": "Files and documents.",
    "email": "Messages containing email addresses.",
    "forward": "Forwarded messages.",
    "game": "Telegram games.",
    "gif": "GIFs and animations.",
    "inline": "Messages sent through inline bots.",
    "invitelink": "Telegram group and channel invite links.",
    "location": "Locations and venues.",
    "phone": "Messages containing phone numbers.",
    "photo": "Photos and images.",
    "poll": "Polls and quizzes.",
    "rtl": "Right-to-left text, including Arabic and Hebrew.",
    "sticker": "Stickers.",
    "text": "Plain text messages.",
    "url": "Links and URLs.",
    "video": "Videos.",
    "videonote": "Round video notes.",
    "voice": "Voice messages.",
    "all": "All messages and content from non-admin members.",
}

LOCKS_PER_PAGE = 6

RTL_RE = re.compile(r"[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F]")
INVITE_RE = re.compile(
    r"(t\.me/(joinchat|\+)|telegram\.me/joinchat)",
    re.I,
)


def get_locked(chat_id):
    """Return the saved lock list for a group."""
    return set(db.get(f"c:{chat_id}", "locks", []) or [])


def save_locked(chat_id, locked):
    """Save the current lock list."""
    db.put(f"c:{chat_id}", "locks", sorted(locked))


def lock_keyboard(chat_id, page=0):
    """Build the interactive locks panel keyboard."""
    names = list(LOCKS)
    total_pages = max(1, (len(names) + LOCKS_PER_PAGE - 1) // LOCKS_PER_PAGE)
    page = max(0, min(page, total_pages - 1))

    locked = get_locked(chat_id)
    start = page * LOCKS_PER_PAGE
    current = names[start:start + LOCKS_PER_PAGE]

    rows = []

    for name in current:
        status = "🔴 Locked" if name in locked else "🟢 Unlocked"
        style = "danger" if name in locked else "success"

        rows.append([
            Btn(
                f"🔒 {name.title()}",
                callback_data=f"locks:info:{name}:{page}",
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

    navigation = []

    if page > 0:
        navigation.append(
            Btn("◀️", callback_data=f"locks:page:{page - 1}")
        )

    navigation.append(
        Btn("❌ Close", callback_data="locks:close")
    )

    if page < total_pages - 1:
        navigation.append(
            Btn("▶️", callback_data=f"locks:page:{page + 1}")
        )

    rows.append(navigation)

    return Markup(rows), page, total_pages


def lock_panel_text(chat, page, total_pages):
    """Create the locks panel message."""
    locked = get_locked(chat.id)
    total_locked = len(locked)

    return (
        f"🔐 Locks & Permissions\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Group: {esc(chat.title or 'Group')}\n"
        f"Locked types: {total_locked}/{len(LOCKS)}\n\n"
        f"🟢 Unlocked  |  🔴 Locked\n\n"
        f"Tap a status button to change its permission.\n"
        f"Tap ❓ to view information about a lock.\n\n"
        f"Page: {page + 1}/{total_pages}\n"
        f"━━━━━━━━━━━━━━━━━━"
    )


async def show_locks_panel(update, ctx, chat, message=None, page=0):
    """Send or edit the interactive locks panel."""
    markup, page, total_pages = lock_keyboard(chat.id, page)
    text = lock_panel_text(chat, page, total_pages)

    if message is not None:
        await message.edit_text(
            text,
            reply_markup=markup,
        )
    else:
        await reply(
            update,
            text,
            reply_markup=markup,
        )


@command("locks")
async def cmd_locks(update, ctx):
    """Open the interactive locks panel."""
    chat = await target(update, ctx)
    if not chat:
        return

    await show_locks_panel(update, ctx, chat)


@command("locktype", "locktypes")
async def cmd_locktype(update, ctx):
    """Show available lock types."""
    names = list(LOCKS)
    rows = []

    for name in names:
        rows.append([
            Btn(
                f"🔒 {name.title()}",
                callback_data=f"locks:info:{name}:0",
                api_kwargs={"style": "primary"},
            )
        ])

    rows.append([
        Btn("⬅️ Locks Panel", callback_data="locks:page:0")
    ])

    await reply(
        update,
        "📚 Available Lock Types\n\n"
        "Select a lock type to see what it blocks.",
        reply_markup=Markup(rows),
    )


@callback(r"^locks:")
async def locks_callback(update, ctx):
    """Handle locks panel buttons."""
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
        if len(parts) < 3:
            await query.answer()
            return

        name = parts[2]
        if name not in LOCKS:
            await query.answer("Unknown lock type.", show_alert=True)
            return

        locked = get_locked(chat.id)
        status = "🔴 Locked" if name in locked else "🟢 Unlocked"

        await query.answer(
            f"{name.title()}\n\n{LOCKS[name]}\n\nStatus: {status}",
            show_alert=True,
        )
        return

    if action == "toggle":
        if len(parts) < 4:
            await query.answer()
            return

        name = parts[2]

        try:
            page = int(parts[3])
        except ValueError:
            page = 0

        if name not in LOCKS:
            await query.answer("Unknown lock type.", show_alert=True)
            return

        locked = get_locked(chat.id)

        if name in locked:
            locked.remove(name)
            save_locked(chat.id, locked)
            message = f"🟢 {name.title()} unlocked."
        else:
            locked.add(name)
            save_locked(chat.id, locked)
            message = f"🔴 {name.title()} locked."

        await show_locks_panel(
            update,
            ctx,
            chat,
            message=query.message,
            page=page,
        )
        await query.answer(message)
        return

    await query.answer()


@command("lock")
async def cmd_lock(update, ctx):
    """Lock one or more content types."""
    chat = await target(update, ctx)
    if not chat:
        return

    names = [arg.lower() for arg in ctx.args]

    if not names:
        await reply(
            update,
            "Usage: /lock <type>\n"
            "Example: /lock photo\n\n"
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
    save_locked(chat.id, locked)

    await reply(
        update,
        "🔴 Locked: " + ", ".join(names) +
        "\nUse /locks to manage permissions.",
    )


@command("unlock")
async def cmd_unlock(update, ctx):
    """Unlock one or more content types."""
    chat = await target(update, ctx)
    if not chat:
        return

    names = [arg.lower() for arg in ctx.args]

    if not names:
        await reply(
            update,
            "Usage: /unlock <type>\n"
            "Example: /unlock photo\n\n"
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
    save_locked(chat.id, locked)

    await reply(
        update,
        "🟢 Unlocked: " + ", ".join(names) +
        "\nUse /locks to manage permissions.",
    )


def violations(msg):
    """Return all lock types matched by a Telegram message."""
    violations_found = {"all"}

    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    entity_types = {entity.type for entity in entities}
    text = msg.text or msg.caption or ""

    if msg.audio:
        violations_found.add("audio")

    if (
        msg.reply_markup
        and getattr(msg.reply_markup, "inline_keyboard", None)
    ):
        violations_found.add("button")

    if "bot_command" in entity_types:
        violations_found.add("command")

    if msg.contact:
        violations_found.add("contact")

    if msg.document and not msg.animation:
        violations_found.add("document")

    if "email" in entity_types:
        violations_found.add("email")

    if msg.forward_origin:
        violations_found.add("forward")

    if msg.game:
        violations_found.add("game")

    if msg.animation:
        violations_found.add("gif")

    if msg.via_bot:
        violations_found.add("inline")

    if (
        INVITE_RE.search(text)
        or any(
            entity.type == "text_link"
            and INVITE_RE.search(entity.url or "")
            for entity in entities
        )
    ):
        violations_found.add("invitelink")

    if msg.location or msg.venue:
        violations_found.add("location")

    if "phone_number" in entity_types:
        violations_found.add("phone")

    if msg.photo:
        violations_found.add("photo")

    if msg.poll:
        violations_found.add("poll")

    if RTL_RE.search(text):
        violations_found.add("rtl")

    if msg.sticker:
        violations_found.add("sticker")

    if msg.text and "bot_command" not in entity_types:
        violations_found.add("text")

    if entity_types & {"url", "text_link"}:
        violations_found.add("url")

    if msg.video:
        violations_found.add("video")

    if msg.video_note:
        violations_found.add("videonote")

    if msg.voice:
        violations_found.add("voice")

    return violations_found


@join_hook(20)
async def bots_lock_join(update, ctx, user, adder_admin):
    """Block bots added by non-admin members when bot lock is enabled."""
    chat = update.effective_chat
    locked = get_locked(chat.id)

    if (
        user.is_bot
        and "bots" in locked
        and not adder_admin
        and user.id != ctx.bot.id
    ):
        try:
            await ctx.bot.ban_chat_member(chat.id, user.id)
        except Exception:
            pass

        return True


@watcher(30)
async def lock_watcher(update, ctx):
    """Delete messages that violate the group's lock settings."""
    chat = update.effective_chat
    user = update.effective_user
    msg = update.effective_message

    if not chat or not user or not msg:
        return

    locked = get_locked(chat.id)

    if not locked:
        return

    if violations(msg) & locked:
        if not await is_admin(chat, user.id, ctx):
            try:
                await msg.delete()
            except Exception:
                pass

            return True
