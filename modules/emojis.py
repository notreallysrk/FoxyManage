"""Owner-only /setemoji: choose the premium (animated) emojis used in the /start message and its buttons.

Telegram only lets a bot send custom emojis when the bot owner has Telegram Premium (or the bot bought extra
usernames on Fragment). Everybody sees them; Premium users see them animated, others see the normal emoji."""
from config import SUDO
from core import EMOJI_SLOTS, command, db, emoji_ids, esc, register_help, reply

register_help('owner', [
    ('setemoji', 'Owner only. /setemoji &lt;slot&gt; [&lt;slot&gt; ...] followed by the same number of premium emojis (or reply to a message '
                 'that has them). /setemoji all = every slot, in the order of /emojis'),
    ('emojis', 'Bot owner only. View all available emoji slots and check which ones have a Premium emoji assigned.'),
    ('resetemoji', 'Bot owner only. Reset one emoji slot or restore all slots. Usage: /resetemoji &lt;slot&gt; or /resetemoji all.'),
])


def custom_ids(msg):
    """Custom emoji ids in a message, in the order they were written."""
    ents = [e for e in (msg.entities or msg.caption_entities or []) if e.type == "custom_emoji"]
    return [e.custom_emoji_id for e in sorted(ents, key=lambda e: e.offset)]


@command("emojis")
async def cmd_emojis(update, ctx):
    if update.effective_user.id not in SUDO:
        return
    cur = emoji_ids()
    lines = [f"{n}. <code>{s}</code> {fb} — {'✅ premium emoji set' if s in cur else 'normal emoji'}"
             for n, (s, fb) in enumerate(EMOJI_SLOTS.items(), 1)]
    await reply(update, "<b>Emoji slots</b> (used in /start and its buttons)\n\n" + "\n".join(lines) +
                "\n\nExample: <code>/setemoji spark moderation</code> and then two premium emojis in the same message.\n"
                "Or <code>/setemoji all</code> with one premium emoji per slot, in the order above.")


@command("setemoji")
async def cmd_setemoji(update, ctx):
    msg, user = update.effective_message, update.effective_user
    if user.id not in SUDO:
        return
    words = [w.lower() for w in ctx.args if w.lower() in EMOJI_SLOTS or w.lower() == "all"]
    slots = list(EMOJI_SLOTS) if "all" in words else words
    ids = custom_ids(msg) or (custom_ids(msg.reply_to_message) if msg.reply_to_message else [])
    if not slots or not ids:
        return await reply(update, "Usage: /setemoji &lt;slot&gt; [&lt;slot&gt; ...] and the same number of <b>premium emojis</b> "
                                   "in the message (or reply to a message that has them). See /emojis for the slots.")
    if len(ids) != len(slots):
        return await reply(update, f"You gave {len(slots)} slot(s) but {len(ids)} premium emoji(s). They must match.")
    cur = emoji_ids()
    cur.update(dict(zip(slots, ids)))
    db.put("bot", "emoji", cur)
    await reply(update, f"✅ Saved: {', '.join(esc(s) for s in slots)}. Send /start to see it.\n"
                        "If you still see the normal emojis, the bot owner needs Telegram Premium.")


@command("resetemoji")
async def cmd_resetemoji(update, ctx):
    if update.effective_user.id not in SUDO:
        return
    a = (ctx.args[0].lower() if ctx.args else "")
    cur = emoji_ids()
    if a == "all":
        cur = {}
    elif a in EMOJI_SLOTS:
        cur.pop(a, None)
    else:
        return await reply(update, "Usage: /resetemoji &lt;slot&gt; or /resetemoji all")
    db.put("bot", "emoji", cur)
    await reply(update, "Done, the normal emoji is used again.")
