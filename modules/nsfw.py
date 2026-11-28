
"""Offline NSFW filter for groups."""
import asyncio
import importlib.util
import io
import os
import re
import tempfile
import threading
from functools import lru_cache

import httpx
from telegram import InlineKeyboardMarkup as Markup
from telegram.constants import ChatType

import db
from config import NSFW_THRESHOLD, SIGHTENGINE_SECRET, SIGHTENGINE_USER, SUPPORT_URL, UPDATES_URL
from core import (gbtn, command, cooldown_ok, esc, is_admin, log, mention, register_help, reply, resolve_user, split_quoted,
                  args_text, target, temp_notice, watcher)
from modules.guard import nsfw_card, protect_card, send_cards
from modules.warns import ACTIONS, apply_action

register_help("nsfw", [
    ("nsfw", "View or enable the NSFW filter. Removes blocked keywords and detected adult images. Usage: /nsfw on or /nsfw off."),
    ("nsfwaction", "Set the moderation action for blocked content. Usage: /nsfwaction delete|warn|mute|ban."),
    ("nsfwlevel", "Set image detection sensitivity. Strict mode also checks revealing swimwear and lingerie images. Usage: /nsfwlevel strict|normal."),
    ("nsfwtest", "Test image detection by replying to a photo or sticker with /nsfwtest. Admins only."),
    ("nsfwallow", "Exempt a member from NSFW moderation. Reply to their message or provide their user ID or @username."),
    ("nsfwunallow", "Remove a member from the NSFW exemption list."),
    ("nsfwlist", "View custom blocked words for this group."),
    ("addnsfw", "Add a word or phrase to the block list. Usage: /addnsfw <word>."),
    ("rmnsfw", "Remove a custom blocked word or phrase. Usage: /rmnsfw <word>."),
])

LOCAL_SCAN = importlib.util.find_spec("nudenet") is not None and importlib.util.find_spec("PIL") is not None
API_SCAN = bool(SIGHTENGINE_USER and SIGHTENGINE_SECRET)
MEDIA_SCAN = LOCAL_SCAN or API_SCAN

DEFAULT_WORDS = (
    "porn", "porno", "pornhub", "xvideos", "xnxx", "xxx", "nsfw", "hentai", "onlyfans", "nudes",
    "sex video", "sex videos", "blowjob", "camgirl", "adult video", "adult videos",
    "xhamster", "redtube", "brazzers", "chudai", "sexchat", "sex chat", "nude", "naked pics", "nude pics",
)


def get_cfg(chat_id):
    return {"on": False, "action": "delete", "words": [], "level": "strict", "allow": [], **db.get(f"c:{chat_id}", "nsfw", {})}


def save_cfg(chat_id, cfg):
    db.put(f"c:{chat_id}", "nsfw", cfg)


@lru_cache(maxsize=256)
def _word_re(words):
    return re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in words) + r")(?!\w)", re.I)


def text_match(text, custom_words):
    """Return the blocked word found in text, or None."""
    text = text.replace("\u200b", "").replace("\u200c", "").replace("\u200d", "")
    m = _word_re(tuple(DEFAULT_WORDS) + tuple(custom_words)).search(text)
    return m.group(1).lower() if m else None


def text_hit(text, custom_words):
    return text_match(text, custom_words) is not None


_SCANNED = {}


def media_ref(msg):
    """Return a downloadable image reference, if available."""
    if msg.photo:
        sizes = sorted(msg.photo, key=lambda p: p.width * p.height)
        return next((p for p in sizes if max(p.width, p.height) >= 640), sizes[-1])
    if msg.sticker:
        s = msg.sticker
        return s.thumbnail if (s.is_animated or s.is_video) else s
    if msg.animation:
        return msg.animation.thumbnail
    if msg.video:
        return msg.video.thumbnail
    if msg.video_note:
        return msg.video_note.thumbnail
    d = msg.document
    if d and (d.mime_type or "").startswith("image/") and (d.file_size or 0) < 8_000_000:
        return d
    return None


_DET = None
_DET_ERR = None
_DET_LOCK = threading.Lock()


def _load_detector():
    global _DET, _DET_ERR
    if _DET is not None or _DET_ERR:
        return _DET
    with _DET_LOCK:
        if _DET is None and not _DET_ERR:
            try:
                from nudenet import NudeDetector
                _DET = NudeDetector()
                log.info("NSFW: local NudeNet model loaded")
            except Exception as e:
                _DET_ERR = f"{type(e).__name__}: {e}"
                log.error("NSFW: could not load NudeNet (%s): image scanning is OFF", _DET_ERR)
    return _DET


def _label_is_adult(label):
    """Detect exposed genitalia, buttocks, anus or female breasts."""
    l = str(label).upper()
    if "EXPOSED" not in l or not any(k in l for k in ("GENITALIA", "BUTTOCKS", "ANUS", "BREAST")):
        return False
    if "BREAST" in l and (l.startswith("MALE") or l.endswith("_M")):
        return False
    return True


def adult_score(detections):
    return max((float(d.get("score", 0) or 0) for d in detections if _label_is_adult(d.get("class", ""))), default=0.0)


REVEALING = ("FEMALE_BREAST_COVERED", "FEMALE_GENITALIA_COVERED", "BUTTOCKS_COVERED", "BELLY_EXPOSED")
STRICT_EXPOSED = min(0.3, NSFW_THRESHOLD)


def make_info(detections):
    exposed = adult_score(detections)
    best = {}
    for d in detections:
        c = str(d.get("class", "")).upper()
        best[c] = max(best.get(c, 0.0), float(d.get("score", 0) or 0))
    revealing = sum(1 for k in REVEALING if best.get(k, 0) >= 0.4) >= 3
    seen = sorted(((round(v, 2), k) for k, v in best.items() if v >= 0.2), reverse=True)
    return {"exposed": exposed, "revealing": revealing, "seen": seen}


def is_adult(info, level="strict"):
    if level == "strict":
        return info["exposed"] >= STRICT_EXPOSED or info["revealing"]
    return info["exposed"] >= NSFW_THRESHOLD


def _scan_local_sync(data):
    det = _load_detector()
    if det is None:
        return None
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        img.save(path, "JPEG", quality=92)
        return make_info(det.detect(path))
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def _scan_sightengine(data):
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(
                "https://api.sightengine.com/1.0/check.json",
                data={"models": "nudity-2.1", "api_user": SIGHTENGINE_USER, "api_secret": SIGHTENGINE_SECRET},
                files={"media": ("image.jpg", data)},
            )
        j = r.json()
    except Exception:
        log.exception("NSFW scan request failed")
        return None
    if j.get("status") != "success":
        log.warning("NSFW scan error: %s", j.get("error") or j)
        return None
    n = j.get("nudity", {})
    return {"exposed": max(float(n.get(k, 0) or 0) for k in ("sexual_activity", "sexual_display", "erotica")),
            "revealing": False, "seen": []}


async def scan_image(data):
    """Return scan information, or None if scanning was unavailable."""
    if LOCAL_SCAN:
        try:
            score = await asyncio.to_thread(_scan_local_sync, data)
        except Exception:
            log.exception("NSFW local scan failed")
            score = None
        if score is not None or not API_SCAN:
            return score
    if API_SCAN:
        return await _scan_sightengine(data)
    return None


async def media_info(ref):
    if ref.file_unique_id in _SCANNED:
        return _SCANNED[ref.file_unique_id]
    f = await ref.get_file()
    info = await scan_image(bytes(await f.download_as_bytearray()))
    if info is not None:
        if len(_SCANNED) > 2000:
            _SCANNED.clear()
        _SCANNED[ref.file_unique_id] = info
    return info


async def preload():
    """Load the detector at startup and report its status."""
    if LOCAL_SCAN:
        det = await asyncio.to_thread(_load_detector)
        return "✅ Local NudeNet loaded" if det else f"❌ NudeNet failed: {_DET_ERR}"
    return "✅ Sightengine API connected" if API_SCAN else "❌ Image scanning is off (NudeNet is not installed)"


def model_state():
    if LOCAL_SCAN:
        return "Enabled (local scanning)" if _DET_ERR is None else f"Error: {_DET_ERR}"
    return "Enabled (Sightengine)" if API_SCAN else "Disabled (NudeNet is not installed)"


_PACKS = {}
_PACK_RE = re.compile(r"(?<![a-z0-9])(nsfw|porn|porno|hentai|sex|nude|nudes|naked|xxx|lewd|ecchi|boobs|adult)(?![a-z0-9])", re.I)


async def sticker_pack_hit(ctx, st, custom_words):
    """Remove stickers from packs identified as adult by their name or title."""
    name = st.set_name
    if not name:
        return False
    if name not in _PACKS:
        title = ""
        try:
            title = (await ctx.bot.get_sticker_set(name)).title or ""
        except Exception:
            pass
        if len(_PACKS) > 2000:
            _PACKS.clear()
        _PACKS[name] = f"{name} {title}".replace("_", " ")
    t = _PACKS[name]
    return bool(_PACK_RE.search(t)) or text_hit(t, custom_words)


@command("nsfw", "antinsfw")
async def cmd_nsfw(update, ctx):
    chat = await target(update, ctx, admin=False)
    if not chat:
        return
    cfg = get_cfg(chat.id)
    if ctx.args and ctx.args[0].lower() in ("on", "off", "yes", "no"):
        if not await is_admin(chat, update.effective_user.id, ctx):
            return await reply(update, "⚠️ Only group admins can change the NSFW filter settings.")
        cfg["on"] = ctx.args[0].lower() in ("on", "yes")
        save_cfg(chat.id, cfg)
        return await reply(update, f"✅ NSFW filter has been {'enabled' if cfg['on'] else 'disabled'}.")
    await reply(update, f"<b>🔞 NSFW Filter</b> — {esc(chat.title)}\n"
                        f"Status: <b>{'Enabled' if cfg['on'] else 'Disabled'}</b>\n"
                        f"Action: <b>{cfg['action']}</b>\n"
                        f"Custom words: <b>{len(cfg['words'])}</b>\n"
                        f"Exempted members: <b>{len(cfg['allow'])}</b>\n"
                        f"Image scanning: <b>{model_state()}</b>\n"
                        f"Detection level: <b>{cfg['level']}</b>\n\n"
                        "Use /nsfw on or /nsfw off to control the filter.\n"
                        "Use /nsfwaction and /nsfwlevel to configure moderation.")


@command("nsfwaction")
async def cmd_nsfwaction(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    if not ctx.args or ctx.args[0].lower() not in ACTIONS:
        return await reply(update, "⚙️ Usage: /nsfwaction delete|warn|mute|ban")
    cfg = get_cfg(chat.id)
    cfg["action"] = ctx.args[0].lower()
    save_cfg(chat.id, cfg)
    await reply(update, f"✅ NSFW moderation action set to <b>{cfg['action']}</b>.")


@command("nsfwlevel")
async def cmd_nsfwlevel(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    if not ctx.args or ctx.args[0].lower() not in ("strict", "normal"):
        return await reply(update, "⚙️ Usage: /nsfwlevel strict|normal\n\n"
                                   "<b>Strict:</b> Also checks revealing swimwear and lingerie images.\n"
                                   "<b>Normal:</b> Checks clearly explicit images only.")
    cfg = get_cfg(chat.id)
    cfg["level"] = ctx.args[0].lower()
    save_cfg(chat.id, cfg)
    await reply(update, f"✅ NSFW detection level set to <b>{cfg['level']}</b>.")


@command("nsfwtest")
async def cmd_nsfwtest(update, ctx):
    chat, msg = update.effective_chat, update.effective_message
    if not await is_admin(chat, update.effective_user.id, ctx):
        return await reply(update, "⚠️ Only group admins can test the image scanner.")
    rep_msg = msg.reply_to_message
    ref = media_ref(rep_msg) if rep_msg else None
    if ref is None:
        return await reply(update, "ℹ️ Reply to a photo, sticker, GIF or video with /nsfwtest.")
    if not MEDIA_SCAN:
        return await reply(update, f"⚠️ Image scanning is unavailable.\nStatus: {model_state()}")
    info = await media_info(ref)
    if info is None:
        return await reply(update, f"❌ Image scan failed.\nStatus: {model_state()}\nCheck the bot logs for details.")
    level = get_cfg(chat.id)["level"]
    seen = "\n".join(f"• {k}: {v}" for v, k in info["seen"][:10]) or "No detectable content found."
    await reply(update, f"<b>🔍 Image Scan Result</b>\nDetection level: <b>{level}</b>\n"
                        f"Exposed score: <b>{info['exposed']:.2f}</b>\n"
                        f"Revealing content: <b>{'Yes' if info['revealing'] else 'No'}</b>\n"
                        f"Would be removed: <b>{'Yes' if is_adult(info, level) else 'No'}</b>\n\n{seen}")


@command("nsfwallow")
async def cmd_nsfwallow(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    r = await resolve_user(update, ctx, ctx.args)
    if r:
        cfg = get_cfg(chat.id)
        if r[0] not in cfg["allow"]:
            cfg["allow"].append(r[0])
        save_cfg(chat.id, cfg)
        await reply(update, f"✅ {mention(r[0], r[1])} has been exempted from NSFW moderation.")


@command("nsfwunallow")
async def cmd_nsfwunallow(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    r = await resolve_user(update, ctx, ctx.args)
    if r:
        cfg = get_cfg(chat.id)
        cfg["allow"] = [u for u in cfg["allow"] if u != r[0]]
        save_cfg(chat.id, cfg)
        await reply(update, f"✅ {mention(r[0], r[1])} is no longer exempt from NSFW moderation.")


@command("nsfwlist")
async def cmd_nsfwlist(update, ctx):
    chat = await target(update, ctx, admin=False)
    if not chat:
        return
    words = get_cfg(chat.id)["words"]
    await reply(update, "<b>📝 Custom NSFW Block List</b>\n\n" + "\n".join(f"• <code>{esc(w)}</code>" for w in words)
                if words else "ℹ️ No custom words have been added.\nThe built-in block list remains active while the filter is enabled.")


@command("addnsfw")
async def cmd_addnsfw(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    word, _ = split_quoted(args_text(update.effective_message))
    word = word.lower().strip()
    if not word:
        return await reply(update, 'ℹ️ Usage: /addnsfw <word>\nFor multiple words, use quotes: /addnsfw "two words"')
    cfg = get_cfg(chat.id)
    if word not in cfg["words"]:
        cfg["words"].append(word)
    save_cfg(chat.id, cfg)
    await reply(update, f"✅ Added to the NSFW block list: <code>{esc(word)}</code>")


@command("rmnsfw")
async def cmd_rmnsfw(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return
    word, _ = split_quoted(args_text(update.effective_message))
    cfg = get_cfg(chat.id)
    if word.lower().strip() in cfg["words"]:
        cfg["words"].remove(word.lower().strip())
        save_cfg(chat.id, cfg)
        return await reply(update, f"✅ Removed from the NSFW block list: <code>{esc(word)}</code>")
    await reply(update, "ℹ️ That word is not in the custom block list.")


def _buttons():
    return Markup([[gbtn("📢 Updates", url=UPDATES_URL), gbtn("💬 Support", url=SUPPORT_URL)]])


@watcher(50)
async def nsfw_watcher(update, ctx):
    chat, user, msg = update.effective_chat, update.effective_user, update.effective_message
    if chat.type == ChatType.PRIVATE:
        return
    cfg = db.get(f"c:{chat.id}", "nsfw")
    if not cfg or not cfg.get("on") or user.id in cfg.get("allow", []):
        return
    words, level = cfg.get("words", []), cfg.get("level", "strict")
    text = msg.text or msg.caption or ""
    word = text_match(text, words) if text else None
    ref = media_ref(msg) if MEDIA_SCAN else None
    pack = bool(msg.sticker) and await sticker_pack_hit(ctx, msg.sticker, words)
    if not (word or pack) and ref is None:
        return
    admin = await is_admin(chat, user.id, ctx)
    if admin:
        word = None
        if not pack and ref is None:
            return
    if word:
        what = f"Blocked keyword: {word}"
    elif pack:
        what = f"Adult sticker pack ({msg.sticker.set_name})"
    else:
        try:
            info = await media_info(ref)
        except Exception:
            log.exception("NSFW media check failed")
            return
        if info is None:
            return
        verdict = is_adult(info, level)
        log.info("NSFW scan in %s: exposed=%.2f revealing=%s level=%s -> %s", chat.id, info["exposed"],
                 info["revealing"], level, "REMOVE" if verdict else "ok")
        if not verdict:
            return
        kind = "sticker" if msg.sticker else "image"
        what = (f"Explicit {kind} ({info['exposed']:.0%})" if info["exposed"] >= min(NSFW_THRESHOLD, 0.3)
                else f"Revealing {kind} (swimwear / lingerie)")
    try:
        await msg.delete()
    except Exception:
        pass
    if admin:
        if cooldown_ok((chat.id, user.id, "nsfw")):
            await temp_notice(ctx, chat.id, f"🔞 NSFW content from {mention(user.id, user.first_name)} was removed.",
                              10, reply_markup=_buttons())
        return True
    if not cooldown_ok((chat.id, user.id, "nsfw")):
        return True
    n = (db.get(f"nw:{chat.id}", user.id) or 0) + 1
    db.put(f"nw:{chat.id}", user.id, n)
    action, result, muted = cfg.get("action", "delete"), "", False
    try:
        out = await apply_action(ctx, chat, user, action, "NSFW content")
        if action == "mute":
            result, muted = "🔇 <b>User Has Been Muted!</b>", True
        elif action == "ban":
            result = "🚫 <b>User Has Been Banned!</b>"
        elif action == "warn" and out:
            result = out
    except Exception:
        log.exception("NSFW action %s failed in %s", action, chat.id)
        result = "⚠️ I need permission to delete messages and restrict or ban members."
    await send_cards(ctx, chat, user, "nsfw", nsfw_card(user, what, n, result), protect_card(user, "nsfw", what, n),
                     muted=muted)
    return True
