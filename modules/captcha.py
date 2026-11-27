"""Premium captcha: a new member who is a Telegram Premium user is muted and must BOOST the group (default 4 boosts)
before they can chat. They press the boost button, boost the group, then press "Verify Captcha".
The bot counts the user's boosts with getUserChatBoosts, so it must be an admin of the group.
Optionally (/captchamode all) every other new member gets a simple "Verify" button captcha.

Every text this module shows is written in the small-caps font ("ꜱєᴄᴛɪᴏɴ") through sc().
Commands: /captcha /captchaboosts /captchamode /captchatime /captchapass /captchahelp"""
import asyncio
import re

from telegram import ChatPermissions, InlineKeyboardMarkup as Markup

import db
from core import (callback, command, gbtn, is_admin, join_hook, left_hook, log, mention, register_help,
                  reply, resolve_user, target, temp_notice, user_photo)
from modules.guard import _restore

register_help("captcha", [
    ("captcha", "View captcha settings or enable/disable verification. In Premium mode, Premium members must meet the group's boost requirement before chatting. Usage: /captcha on or /captcha off."),
    ("captchaboosts", "Set the number of boosts required from a Premium member. Usage: /captchaboosts &lt;1-10&gt;. Default: 4."),
    ("captchamode", "Choose who must complete verification. Use premium to verify Premium members with the boost check, or all to show a captcha to everyone. Default: premium."),
    ("captchatime", "Set the time allowed to complete verification. Members who do not finish in time are removed. Usage: /captchatime &lt;minutes&gt; or /captchatime off. Default: 10 minutes."),
    ("captchapass", "Allow a muted member to pass verification without meeting the boost requirement. Reply to their message or provide their user ID or @username."),
    ("captchahelp", "View details about Premium verification and the permissions the bot needs."),
])

# ───────────────────────── font ─────────────────────────
_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅєꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))
# parts that must stay as they are: HTML tags, entities (&lt;), /commands, #hashtags
_KEEP = re.compile(r"(<[^>]*>|&[a-z]+;|[/!][A-Za-z_]+|#\w+)")


def sc(text):
    """'Verify Captcha' -> 'ᴠєʀɪꜰʏ ᴄᴀᴘᴛᴄʜᴀ'. Tags, entities, /commands and #hashtags are left alone."""
    parts = _KEEP.split(text)
    return "".join(p if i % 2 else "".join(_SC.get(c.lower(), c) for c in p) for i, p in enumerate(parts))


DEFAULTS = {"on": False, "boosts": 4, "mode": "premium", "timeout": 10}
PENDING = {}                 # (chat_id, user_id) -> message id of the captcha card
_BG_TASKS = set()


def get_cfg(chat_id):
    cfg = dict(DEFAULTS)
    cfg.update(db.get(f"c:{chat_id}", "captcha", {}) or {})
    return cfg


def save_cfg(chat_id, cfg):
    db.put(f"c:{chat_id}", "captcha", cfg)


async def boosts_of(bot, chat_id, uid):
    """Number of boosts the user currently gives to the chat, or None when the bot cannot read it."""
    try:
        r = await bot.get_user_chat_boosts(chat_id, uid)
        return len(r.boosts)
    except Exception as e:
        log.warning("captcha: could not read boosts of %s in %s: %s", uid, chat_id, e)
        return None


def boost_url(chat):
    if chat.username:
        return f"https://t.me/boost/{chat.username}"
    return f"https://t.me/boost?c={str(chat.id).replace('-100', '', 1)}"


def card_text(user, need, have):
    head = (f"ⓘ <b>{sc('User')}</b> - {mention(user.id, user.first_name)}\n"
            f"ⓘ <b>{sc('UserID')}</b> - <code>{user.id}</code>\n"
            f"ⓘ <b>{sc('Status')}</b> - 🔒 {sc('Muted (Captcha Pending)')}\n\n")
    if need:
        left = max(need - have, 0)
        return (f"<blockquote>🛡 <b>#PremiumUser {sc('Captcha Verification!')}</b>\n\n" + head +
                "💡 <i>" + sc("You are a Telegram Premium user! In this group, Premium members must give "
                              f"{need} boost{'s' if need != 1 else ''} to the group using the button below to solve the captcha and chat.") + "</i>\n\n"
                f"📊 <b>{sc('Current Boosts:')}</b> {have}/{need}\n"
                f"🚀 <b>{sc('Remaining:')}</b> {left} {sc('more boost(s) needed')}\n\n"
                f"<i>{sc('Click the button below to boost, then click Verify Captcha!')}</i></blockquote>")
    return (f"<blockquote>🛡 <b>{sc('Captcha Verification!')}</b>\n\n" + head +
            f"<i>{sc('Press the button below to prove you are not a bot and start chatting.')}</i></blockquote>")


def card_markup(chat, uid, need):
    rows = []
    if need:
        rows.append([gbtn(f"🚀 {sc('Boost The Group')} ({need} {sc('Boosts')})", "success", url=boost_url(chat))])
    rows.append([gbtn(f"🔄 {sc('Verify Captcha')}", "primary", callback_data=f"cap:v:{uid}:{need}")])
    return Markup(rows)


async def _delete(bot, chat_id, mid):
    try:
        await bot.delete_message(chat_id, mid)
    except Exception:
        pass


async def _expire(bot, chat_id, uid, seconds):
    """Kick (ban + unban) a user who did not solve the captcha in time."""
    await asyncio.sleep(seconds)
    mid = PENDING.pop((chat_id, uid), None)
    if mid is None:
        return
    try:
        await bot.ban_chat_member(chat_id, uid)
        await bot.unban_chat_member(chat_id, uid, only_if_banned=True)
    except Exception as e:
        log.warning("captcha: could not kick %s from %s: %s", uid, chat_id, e)
    await _delete(bot, chat_id, mid)


def _spawn(coro):
    task = asyncio.get_running_loop().create_task(coro)
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)


@join_hook(10)
async def captcha_join(update, ctx, u, adder_admin):
    chat = update.effective_chat
    cfg = get_cfg(chat.id)
    if not cfg["on"] or u.is_bot or adder_admin or (chat.id, u.id) in PENDING:
        return
    premium = bool(getattr(u, "is_premium", None))
    if not premium and cfg["mode"] != "all":
        return
    if await is_admin(chat, u.id, ctx):
        return
    need, have = (cfg["boosts"] if premium else 0), 0
    if need:
        have = await boosts_of(ctx.bot, chat.id, u.id)
        if have is None:                      # can't read boosts (bot not admin?): never lock anybody out
            return
        if have >= need:                      # already boosted enough
            return
    try:
        await ctx.bot.restrict_chat_member(chat.id, u.id, ChatPermissions.no_permissions())
    except Exception as e:
        log.warning("captcha: could not mute %s in %s: %s", u.id, chat.id, e)
        return
    text, kb = card_text(u, need, have), card_markup(chat, u.id, need)
    photo, m = await user_photo(ctx.bot, u.id), None
    try:
        if photo:
            try:
                m = await ctx.bot.send_photo(chat.id, photo, caption=text, reply_markup=kb)
            except Exception as e:
                log.warning("captcha: photo failed, sending text only: %s", e)
        if m is None:
            m = await ctx.bot.send_message(chat.id, text, reply_markup=kb)
    except Exception:
        log.exception("captcha: could not send the card in %s", chat.id)
        try:
            await _restore(ctx, chat.id, u.id)           # no card = no way to verify: give the user their rights back
        except Exception:
            pass
        return
    PENDING[(chat.id, u.id)] = m.message_id
    if cfg["timeout"]:
        _spawn(_expire(ctx.bot, chat.id, u.id, int(cfg["timeout"]) * 60))


@left_hook
async def captcha_left(update, ctx, u):
    mid = PENDING.pop((update.effective_chat.id, u.id), None)
    if mid is not None:
        await _delete(ctx.bot, update.effective_chat.id, mid)


@callback(r"^cap:")
async def captcha_button(update, ctx):
    q = update.callback_query
    parts = q.data.split(":")
    chat, user = q.message.chat, q.from_user
    try:
        uid, need = int(parts[2]), int(parts[3])
    except (IndexError, ValueError):
        return await q.answer()
    if user.id != uid:
        return await q.answer(sc("This captcha is not for you."), show_alert=True)
    if need:
        have = await boosts_of(ctx.bot, chat.id, uid)
        if have is None:
            return await q.answer(sc("I can't read boosts right now. Ask an admin to make me an admin, or to use /captchapass for you."),
                                  show_alert=True)
        if have < need:
            await q.answer(sc("Boosts:") + f" {have}/{need}. " + sc(f"Boost {need - have} more time(s), then press Verify Captcha again."),
                           show_alert=True)
            try:                                              # refresh the counter on the card
                text, kb = card_text(user, need, have), card_markup(chat, uid, need)
                if q.message.photo:
                    await q.edit_message_caption(caption=text, reply_markup=kb)
                else:
                    await q.edit_message_text(text, reply_markup=kb)
            except Exception:
                pass                                          # "message is not modified" etc.
            return
    try:
        await _restore(ctx, chat.id, uid)
    except Exception:
        return await q.answer(sc("I couldn't unmute you. Ask an admin for help."), show_alert=True)
    PENDING.pop((chat.id, uid), None)
    await q.answer(sc("✅ Captcha solved!"))
    await _delete(ctx.bot, chat.id, q.message.message_id)
    await temp_notice(ctx, chat.id, f"✅ {mention(user.id, user.first_name)} " + sc("solved the captcha")
                                    + (sc(" and boosted the group") + " 🚀. " + sc("Welcome!") if need else ". " + sc("Welcome!")), 30)


def _status(cfg):
    mode = sc("everyone (Premium users boost, others press Verify)") if cfg["mode"] == "all" else sc("Premium users only")
    limit = f"{cfg['timeout']} {sc('min')}" if cfg["timeout"] else sc("off")
    return (f"🛡 <b>{sc('Premium Captcha')}</b>\n\n"
            f"<b>{sc('Status:')}</b> {'✅ ' + sc('ON') if cfg['on'] else '❌ ' + sc('OFF')}\n"
            f"<b>{sc('Mode:')}</b> {mode}\n"
            f"<b>{sc('Boosts needed:')}</b> {cfg['boosts']}\n"
            f"<b>{sc('Time limit:')}</b> {limit}\n\n"
            "/captcha on|off · /captchaboosts &lt;1-10&gt; · /captchamode premium|all · /captchatime &lt;min|off&gt; · /captchahelp")


@command("captcha")
async def cmd_captcha(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    cfg = get_cfg(chat.id)
    arg = (ctx.args[0].lower() if ctx.args else "")
    if arg not in ("on", "off"):
        return await reply(update, _status(cfg))
    cfg["on"] = arg == "on"
    save_cfg(chat.id, cfg)
    msg = sc("Premium captcha is now") + f" <b>{sc('ON' if cfg['on'] else 'OFF')}</b>."
    if cfg["on"]:
        try:
            me = await ctx.bot.get_chat_member(chat.id, ctx.bot.id)
            ok = me.status == "administrator" and getattr(me, "can_restrict_members", False)
        except Exception:
            ok = False
        if not ok:
            msg += ("\n\n⚠️ " + sc("I am not an admin with the") + f" <b>{sc('Restrict members')}</b> " +
                    sc("right (also give") + f" <b>{sc('Ban users')}</b> " + sc("for the time limit). "
                                                                               "Without it I can't mute new members or count boosts."))
    await reply(update, msg)


@command("captchaboosts")
async def cmd_captchaboosts(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    cfg = get_cfg(chat.id)
    if not ctx.args or not ctx.args[0].isdigit() or not 1 <= int(ctx.args[0]) <= 10:
        return await reply(update, sc("Usage:") + f" /captchaboosts &lt;1-10&gt; ({sc('now')} {cfg['boosts']})")
    cfg["boosts"] = int(ctx.args[0])
    save_cfg(chat.id, cfg)
    await reply(update, sc("Premium users must now give") + f" <b>{cfg['boosts']}</b> " + sc("boost(s)."))


@command("captchamode")
async def cmd_captchamode(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    cfg = get_cfg(chat.id)
    arg = (ctx.args[0].lower() if ctx.args else "")
    if arg not in ("premium", "all"):
        return await reply(update, sc("Usage:") + f" /captchamode premium|all ({sc('now')} {sc(cfg['mode'])})")
    cfg["mode"] = arg
    save_cfg(chat.id, cfg)
    await reply(update, sc("Only Premium users get the captcha.") if arg == "premium"
                else sc("Everyone gets a captcha: Premium users must boost, other users just press Verify."))


@command("captchatime")
async def cmd_captchatime(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    cfg = get_cfg(chat.id)
    arg = (ctx.args[0].lower() if ctx.args else "")
    if arg in ("off", "0"):
        cfg["timeout"] = 0
    elif arg.isdigit() and 1 <= int(arg) <= 1440:
        cfg["timeout"] = int(arg)
    else:
        now = cfg["timeout"] or sc("off")
        return await reply(update, sc("Usage:") + f" /captchatime &lt;{sc('minutes')} 1-1440&gt; " + sc("or off") + f" ({sc('now')} {now})")
    save_cfg(chat.id, cfg)
    limit = f"{cfg['timeout']} {sc('min')}" if cfg["timeout"] else sc("off")
    await reply(update, sc("Time limit:") + f" <b>{limit}</b>"
                + ("" if not cfg["timeout"] else " " + sc("(users who don't solve it are removed, they can join again).")))


@command("captchapass")
async def cmd_captchapass(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    found = await resolve_user(update, ctx, ctx.args)
    if not found:
        return
    uid, name, _ = found
    try:
        await _restore(ctx, chat.id, uid)
    except Exception:
        return await reply(update, sc("I couldn't unmute that user. Check my Restrict members right."))
    mid = PENDING.pop((chat.id, uid), None)
    if mid is not None:
        await _delete(ctx.bot, chat.id, mid)
    await reply(update, f"✅ {mention(uid, name)} " + sc("is allowed to chat now."))


@command("captchahelp")
async def cmd_captchahelp(update, ctx):
    await reply(update,
        f"🛡 <b>{sc('Premium Captcha — help')}</b>\n\n"
        f"<b>{sc('What it does')}</b>\n" +
        sc("When a Telegram Premium user joins, I mute them and post a captcha card (with their photo). "
           "They must boost the group the set number of times (default 4), then press ") + f"<b>{sc('Verify Captcha')}</b>. " +
        sc("I count their boosts and unmute them when it's enough. Users who already gave enough boosts are not muted at all.") + "\n\n"
        f"<b>{sc('Commands (admins)')}</b>\n"
        f"/captcha on|off — {sc('switch it on or off (no argument shows the settings)')}\n"
        f"/captchaboosts &lt;1-10&gt; — {sc('boosts needed')}\n"
        f"/captchamode premium|all — {sc('Premium users only, or everyone (others just press Verify)')}\n"
        f"/captchatime &lt;{sc('minutes')}&gt;|off — {sc('remove users who')} {sc('don' + chr(39) + 't solve it in time')}\n"
        f"/captchapass — {sc('reply to a user (or give an id) to let them in manually')}\n\n"
        f"<b>{sc('Setup')}</b>\n"
        "1. " + sc("Make me an admin with") + f" <b>{sc('Restrict members')}</b> (" + sc("and") + f" <b>{sc('Ban users')}</b> + <b>{sc('Delete messages')}</b>).\n"
        "2. " + sc("The group must be a supergroup with boosts available (Telegram boosts work in supergroups and channels).") + "\n"
        "3. " + sc("Send") + " /captcha on.\n\n"
        "<i>" + sc("Only the user on the card can press its buttons. If I can't read boosts I never mute anybody.") + "</i>")
