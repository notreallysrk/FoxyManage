
"""Report messages and notify group administrators."""
import re

from telegram import InlineKeyboardMarkup as Markup
from telegram.constants import ChatType

from core import gbtn, command, cooldown_ok, esc, is_admin, log, mention, plain_text, register_help, reply, watcher

register_help("reports", [
    ("report", "Report a message by replying to it with /report. You can also use @admin or @admins. Group administrators are tagged in the group and notified by private message when possible."),
])

TAGS_PER_MESSAGE = 5


def message_link(chat, message_id):
    if chat.username:
        return f"https://t.me/{chat.username}/{message_id}"
    cid = str(chat.id)
    if cid.startswith("-100"):
        return f"https://t.me/c/{cid[4:]}/{message_id}"
    return None


def tag(user):
    """Create a visible, clickable mention for an administrator."""
    return f'<a href="tg://user?id={user.id}">•</a>'


async def do_report(update, ctx):
    chat, user, msg = update.effective_chat, update.effective_user, update.effective_message
    if chat.type == ChatType.PRIVATE:
        return await reply(update, "ℹ️ Use this command in a group.")
    target_msg = msg.reply_to_message
    if not target_msg:
        return await reply(update, "ℹ️ Reply to the message you want to report.")
    rep = target_msg.from_user
    if rep and rep.id == ctx.bot.id:
        return await reply(update, "I can't report my own messages. 🙂")
    if rep and rep.id == user.id:
        return await reply(update, "⚠️ You can't report your own message.")
    if rep and await is_admin(chat, rep.id, ctx):
        return await reply(update, "⚠️ You can't report a group administrator.")
    if not cooldown_ok((chat.id, user.id, "report"), 15):
        return
    try:
        admins = [a.user for a in await ctx.bot.get_chat_administrators(chat.id) if not a.user.is_bot]
    except Exception:
        log.exception("Report: could not list admins of %s", chat.id)
        return await reply(update, "❌ I couldn't retrieve this group's administrator list.")
    if not admins:
        return await reply(update, "⚠️ No group administrators were found.")
    who = mention(rep.id, rep.first_name) if rep else "the sender"
    link = message_link(chat, target_msg.message_id)
    kb = Markup([[gbtn("👁 View Reported Message", url=link)]]) if link else None
    head = f"⚠️ {mention(user.id, user.first_name)} reported {who} to the group administrators."
    chunks = [admins[i:i + TAGS_PER_MESSAGE] for i in range(0, len(admins), TAGS_PER_MESSAGE)]
    first = True
    for chunk in chunks:
        text = (head if first else "👮 Additional administrators:") + "\n" + " ".join(tag(a) for a in chunk)
        try:
            await target_msg.reply_text(text, reply_markup=kb if first else None)
        except Exception:
            await msg.reply_text(text, reply_markup=kb if first else None)
        first = False
    reported_text = target_msg.text or target_msg.caption or ""
    dm = (f"⚠️ <b>New Group Report</b>\n"
          f"Group: <b>{esc(chat.title or 'Unknown group')}</b>\n"
          f"Reported by: {mention(user.id, user.first_name)}\n"
          f"Reported member: {who}\n"
          + (f"\n<i>{esc(reported_text[:300])}</i>" if reported_text else ""))
    for a in admins:
        if a.id == user.id:
            continue
        try:
            await ctx.bot.send_message(a.id, dm, reply_markup=kb)
        except Exception:
            pass


@command("report")
async def cmd_report(update, ctx):
    await do_report(update, ctx)


@watcher(60)
async def report_watcher(update, ctx):
    msg = update.effective_message
    text = plain_text(msg)
    if text and re.search(r"(^|\s)@admins?(\s|$)", text, re.I) and msg.reply_to_message:
        await do_report(update, ctx)
        return True
