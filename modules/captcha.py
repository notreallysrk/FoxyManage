
"""Premium captcha verification and group boost protection."""
import asyncio
import re

from telegram import ChatPermissions, InlineKeyboardMarkup as Markup

import db
from core import (
    callback, command, gbtn, is_admin, join_hook, left_hook, log, mention,
    register_help, reply, resolve_user, target, temp_notice, user_photo
)
from modules.guard import _restore

register_help("captcha", [
    ("captcha", "View captcha settings or enable or disable verification. Usage: /captcha on or /captcha off."),
    ("captchaboosts", "Set the number of group boosts required from Premium members. Usage: /captchaboosts <1-10>. Default: 4."),
    ("captchamode", "Choose who must complete verification. Use premium for Premium members only or all for every new member. Usage: /captchamode premium|all."),
    ("captchatime", "Set the verification time limit in minutes. Members who fail to verify in time will be removed. Usage: /captchatime <minutes> or /captchatime off. Default: 10 minutes."),
    ("captchapass", "Manually approve a member and allow them to chat. Reply to their message or provide their user ID or @username."),
    ("captchahelp", "Learn how Premium Captcha works and how to configure it.")
])

_SC = dict(zip(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅєꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"
))
_KEEP = re.compile(r"(<[^>]*>|&[a-z]+;|[/!][A-Za-z_]+|#\w+)")


def sc(text):
    parts = _KEEP.split(text)
    return "".join(
        part if i % 2 else "".join(_SC.get(c.lower(), c) for c in part)
        for i, part in enumerate(parts)
    )


DEFAULTS = {"on": False, "boosts": 4, "mode": "premium", "timeout": 10}
PENDING = {}
_BG_TASKS = set()


def get_cfg(chat_id):
    cfg = dict(DEFAULTS)
    cfg.update(db.get(f"c:{chat_id}", "captcha", {}) or {})
    return cfg


def save_cfg(chat_id, cfg):
    db.put(f"c:{chat_id}", "captcha", cfg)


async def boosts_of(bot, chat_id, uid):
    try:
        result = await bot.get_user_chat_boosts(chat_id, uid)
        return len(result.boosts)
    except Exception as e:
        log.warning("captcha: could not read boosts of %s in %s: %s", uid, chat_id, e)
        return None


def boost_url(chat):
    if chat.username:
        return f"https://t.me/boost/{chat.username}"
    return f"https://t.me/boost?c={str(chat.id).replace('-100', '', 1)}"


def card_text(user, need, have):
    head = (
        f"ⓘ <b>{sc('User')}</b> — {mention(user.id, user.first_name)}\n"
        f"ⓘ <b>{sc('User ID')}</b> — <code>{user.id}</code>\n"
        f"ⓘ <b>{sc('Status')}</b> — 🔒 {sc('Verification pending')}\n\n"
    )

    if need:
        remaining = max(need - have, 0)
        return (
            f"<blockquote>🛡 <b>#PremiumUser {sc('Captcha Verification')}</b>\n\n"
            f"{head}"
            f"💡 <i>{sc('As a Telegram Premium user, you must boost this group')} "
            f"<b>{need}</b> {sc('time(s) to complete verification and start chatting.')}</i>\n\n"
            f"📊 <b>{sc('Current boosts:')}</b> {have}/{need}\n"
            f"🚀 <b>{sc('Remaining:')}</b> {remaining} {sc('boost(s) needed')}\n\n"
            f"<i>{sc('Boost the group using the button below, then press Verify Captcha.')}</i>"
            f"</blockquote>"
        )

    return (
        f"<blockquote>🛡 <b>{sc('Captcha Verification')}</b>\n\n"
        f"{head}"
        f"<i>{sc('Please press the button below to verify your account and start chatting.')}</i>"
        f"</blockquote>"
    )


def card_markup(chat, uid, need):
    rows = []
    if need:
        rows.append([
            gbtn(
                f"🚀 {sc('Boost Group')} ({need} {sc('Boosts')})",
                "success",
                url=boost_url(chat)
            )
        ])
    rows.append([
        gbtn(
            f"🔄 {sc('Verify Captcha')}",
            "primary",
            callback_data=f"cap:v:{uid}:{need}"
        )
    ])
    return Markup(rows)


async def _delete(bot, chat_id, mid):
    try:
        await bot.delete_message(chat_id, mid)
    except Exception:
        pass


async def _expire(bot, chat_id, uid, seconds):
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
        if have is None or have >= need:
            return

    try:
        await ctx.bot.restrict_chat_member(
            chat.id,
            u.id,
            ChatPermissions.no_permissions()
        )
    except Exception as e:
        log.warning("captcha: could not mute %s in %s: %s", u.id, chat.id, e)
        return

    text = card_text(u, need, have)
    kb = card_markup(chat, u.id, need)
    photo = await user_photo(ctx.bot, u.id)
    message = None

    try:
        if photo:
            try:
                message = await ctx.bot.send_photo(
                    chat.id,
                    photo,
                    caption=text,
                    reply_markup=kb
                )
            except Exception as e:
                log.warning("captcha: photo failed, sending text only: %s", e)

        if message is None:
            message = await ctx.bot.send_message(
                chat.id,
                text,
                reply_markup=kb
            )

    except Exception:
        log.exception("captcha: could not send the card in %s", chat.id)
        try:
            await _restore(ctx, chat.id, u.id)
        except Exception:
            pass
        return

    PENDING[(chat.id, u.id)] = message.message_id

    if cfg["timeout"]:
        _spawn(
            _expire(
                ctx.bot,
                chat.id,
                u.id,
                int(cfg["timeout"]) * 60
            )
        )


@left_hook
async def captcha_left(update, ctx, u):
    mid = PENDING.pop((update.effective_chat.id, u.id), None)
    if mid is not None:
        await _delete(ctx.bot, update.effective_chat.id, mid)


@callback(r"^cap:")
async def captcha_button(update, ctx):
    query = update.callback_query
    parts = query.data.split(":")
    chat = query.message.chat
    user = query.from_user

    try:
        uid, need = int(parts[2]), int(parts[3])
    except (IndexError, ValueError):
        return await query.answer()

    if user.id != uid:
        return await query.answer(
            sc("This verification button is not assigned to you."),
            show_alert=True
        )

    if need:
        have = await boosts_of(ctx.bot, chat.id, uid)

        if have is None:
            return await query.answer(
                sc("I cannot check your boosts right now. Please ask an admin for help or request manual approval with /captchapass."),
                show_alert=True
            )

        if have < need:
            await query.answer(
                sc("Boosts:") + f" {have}/{need}. "
                + sc(f"Please add {need - have} more boost(s), then verify again."),
                show_alert=True
            )

            try:
                text = card_text(user, need, have)
                kb = card_markup(chat, uid, need)

                if query.message.photo:
                    await query.edit_message_caption(
                        caption=text,
                        reply_markup=kb
                    )
                else:
                    await query.edit_message_text(
                        text,
                        reply_markup=kb
                    )
            except Exception:
                pass

            return

    try:
        await _restore(ctx, chat.id, uid)
    except Exception:
        return await query.answer(
            sc("Unable to restore your permissions. Please contact a group admin."),
            show_alert=True
        )

    PENDING.pop((chat.id, uid), None)
    await query.answer(sc("✅ Verification completed!"))
    await _delete(ctx.bot, chat.id, query.message.message_id)

    notice = (
        f"✅ {mention(user.id, user.first_name)} "
        + sc("has successfully completed verification")
        + (". " + sc("Group boosts verified") + " 🚀. " if need else ". ")
        + sc("Welcome to the group!")
    )

    await temp_notice(ctx, chat.id, notice, 30)


def _status(cfg):
    mode = (
        sc("Everyone (Premium members boost, others verify)")
        if cfg["mode"] == "all"
        else sc("Premium members only")
    )
    limit = f"{cfg['timeout']} {sc('min')}" if cfg["timeout"] else sc("Off")

    return (
        f"🛡 <b>{sc('Premium Captcha Settings')}</b>\n\n"
        f"<b>{sc('Status:')}</b> "
        f"{'✅ ' + sc('Enabled') if cfg['on'] else '❌ ' + sc('Disabled')}\n"
        f"<b>{sc('Verification mode:')}</b> {mode}\n"
        f"<b>{sc('Required boosts:')}</b> {cfg['boosts']}\n"
        f"<b>{sc('Time limit:')}</b> {limit}\n\n"
        f"<b>{sc('Available commands')}</b>\n"
        "/captcha on|off\n"
        "/captchaboosts &lt;1-10&gt;\n"
        "/captchamode premium|all\n"
        "/captchatime &lt;minutes|off&gt;\n"
        "/captchahelp"
    )


@command("captcha")
async def cmd_captcha(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    cfg = get_cfg(chat.id)
    arg = ctx.args[0].lower() if ctx.args else ""

    if arg not in ("on", "off"):
        return await reply(update, _status(cfg))

    cfg["on"] = arg == "on"
    save_cfg(chat.id, cfg)

    msg = (
        sc("Premium Captcha is now")
        + f" <b>{sc('Enabled' if cfg['on'] else 'Disabled')}</b>."
    )

    if cfg["on"]:
        try:
            me = await ctx.bot.get_chat_member(chat.id, ctx.bot.id)
            ok = (
                me.status == "administrator"
                and getattr(me, "can_restrict_members", False)
            )
        except Exception:
            ok = False

        if not ok:
            msg += (
                "\n\n⚠️ "
                + sc("I need administrator permissions to run verification.")
                + "\n"
                + sc("Please grant me the Restrict Members permission.")
                + " "
                + sc("The Ban Users permission is also required for automatic removal.")
            )

    await reply(update, msg)


@command("captchaboosts")
async def cmd_captchaboosts(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    cfg = get_cfg(chat.id)

    if not ctx.args or not ctx.args[0].isdigit() or not 1 <= int(ctx.args[0]) <= 10:
        return await reply(
            update,
            sc("Usage:") + " /captchaboosts &lt;1-10&gt; "
            + f"({sc('Current setting:')} {cfg['boosts']})"
        )

    cfg["boosts"] = int(ctx.args[0])
    save_cfg(chat.id, cfg)

    await reply(
        update,
        sc("Required group boosts updated to")
        + f" <b>{cfg['boosts']}</b>."
    )


@command("captchamode")
async def cmd_captchamode(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    cfg = get_cfg(chat.id)
    arg = ctx.args[0].lower() if ctx.args else ""

    if arg not in ("premium", "all"):
        return await reply(
            update,
            sc("Usage:") + " /captchamode premium|all "
            + f"({sc('Current setting:')} {sc(cfg['mode'])})"
        )

    cfg["mode"] = arg
    save_cfg(chat.id, cfg)

    if arg == "premium":
        msg = sc("Captcha verification is now enabled for Premium members only.")
    else:
        msg = sc("Captcha verification is enabled for everyone. Premium members must boost the group; other members only need to verify.")

    await reply(update, msg)


@command("captchatime")
async def cmd_captchatime(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    cfg = get_cfg(chat.id)
    arg = ctx.args[0].lower() if ctx.args else ""

    if arg in ("off", "0"):
        cfg["timeout"] = 0
    elif arg.isdigit() and 1 <= int(arg) <= 1440:
        cfg["timeout"] = int(arg)
    else:
        now = cfg["timeout"] or sc("Off")
        return await reply(
            update,
            sc("Usage:") + " /captchatime &lt;1-1440&gt; or off "
            + f"({sc('Current setting:')} {now})"
        )

    save_cfg(chat.id, cfg)
    limit = (
        f"{cfg['timeout']} {sc('min')}"
        if cfg["timeout"]
        else sc("Off")
    )

    msg = sc("Verification time limit updated to") + f" <b>{limit}</b>."

    if cfg["timeout"]:
        msg += " " + sc("Members who do not verify before the deadline will be removed.")

    await reply(update, msg)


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
        return await reply(
            update,
            sc("Unable to approve this member. Please check my Restrict Members permission.")
        )

    mid = PENDING.pop((chat.id, uid), None)

    if mid is not None:
        await _delete(ctx.bot, chat.id, mid)

    await reply(
        update,
        f"✅ {mention(uid, name)} "
        + sc("has been approved and can now chat.")
    )


@command("captchahelp")
async def cmd_captchahelp(update, ctx):
    await reply(
        update,
        f"🛡 <b>{sc('Premium Captcha — Help Center')}</b>\n\n"
        f"<b>{sc('About')}</b>\n"
        + sc(
            "Premium Captcha helps protect your group from automated accounts. "
            "When a Premium member joins, the bot temporarily restricts their "
            "permissions and asks them to meet the configured group boost requirement."
        )
        + "\n\n"
        f"<b>{sc('How verification works')}</b>\n"
        + sc(
            "1. A new member joins the group.\n"
            "2. The bot checks whether the member is a Premium user.\n"
            "3. The member is temporarily muted and receives a verification card.\n"
            "4. They boost the group using the provided button.\n"
            "5. They press Verify Captcha. The bot checks their boosts and restores their permissions when the requirement is met."
        )
        + "\n\n"
        f"<b>{sc('Available commands')}</b>\n"
        "/captcha on|off — " + sc("Enable or disable verification.") + "\n"
        "/captchaboosts &lt;1-10&gt; — " + sc("Set the required number of boosts.") + "\n"
        "/captchamode premium|all — " + sc("Choose which members must verify.") + "\n"
        "/captchatime &lt;minutes&gt;|off — " + sc("Set or disable the verification deadline.") + "\n"
        "/captchapass — " + sc("Manually approve a member.") + "\n\n"
        f"<b>{sc('Setup requirements')}</b>\n"
        + sc(
            "• Add the bot as a group administrator.\n"
            "• Grant the Restrict Members permission.\n"
            "• Grant the Ban Users permission for automatic removal after timeout.\n"
            "• Make sure the group supports Telegram boosts.\n"
            "• Use /captcha on to enable the feature."
        )
        + "\n\n"
        f"<i>{sc('Important: Only the member assigned to a verification card can use its Verify button. If the bot cannot check a member’s boosts, it will not mute that member.')}</i>"
    )
