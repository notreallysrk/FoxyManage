"""Fast Gemini-powered Foxy chatbot for groups and private chats."""
import asyncio
import logging
import os
import re
import time

import httpx
from telegram.constants import ChatAction, ChatType

import db
from core import command, is_admin, log, register_help, reply, target, watcher

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_HISTORY_MESSAGES = 12
MAX_INPUT_CHARS = 1800
MAX_OUTPUT_TOKENS = 180
REQUEST_TIMEOUT = httpx.Timeout(12.0, connect=4.0)
SYSTEM_PROMPT = os.environ.get(
    "FOXY_CHATBOT_PROMPT",
    "You are Foxy, a cute, sweet, caring, playful and natural friend. "
    "Talk naturally in Hindi or Hinglish, matching the user's language. "
    "Keep replies short, warm, context-aware and human-sounding. "
    "Use emojis naturally but not excessively. Never say you are an AI or language model. "
    "Do not claim real-world actions or personal experiences you do not have. "
    "Avoid robotic introductions, repeated greetings and unnecessary explanations."
).strip()

FOXY_RE = re.compile(r"(?<![a-z0-9_])foxy(?![a-z0-9_])", re.I)
MENTION_RE = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z0-9_]{5,32})")
register_help("chatbot", [
    ("chatbot", "View chatbot status. Admins can use /chatbot on or /chatbot off in a group."),
    ("chatreset", "Clear your Foxy conversation memory in this chat."),
])

_client = None
_client_lock = asyncio.Lock()
_history_cache = {}
_enabled_cache = {}
_last_request = {}
_user_locks = {}
_warned_missing_key = False


async def _get_client():
    global _client
    if _client is None or _client.is_closed:
        async with _client_lock:
            if _client is None or _client.is_closed:
                _client = httpx.AsyncClient(
                    timeout=REQUEST_TIMEOUT,
                    limits=httpx.Limits(
                        max_connections=50,
                        max_keepalive_connections=20,
                        keepalive_expiry=30,
                    ),
                    headers={"Content-Type": "application/json"},
                )
    return _client


async def shutdown(app):
    global _client
    if _client and not _client.is_closed:
        await _client.aclose()
    _client = None


def _history_scope(chat_id, user_id):
    return f"chatbot:{chat_id}:{user_id}"


def _get_history(chat_id, user_id):
    key = (chat_id, user_id)
    cached = _history_cache.get(key)
    if cached is not None:
        return cached
    history = db.get(_history_scope(chat_id, user_id), "history", []) or []
    if not isinstance(history, list):
        history = []
    history = [
        item for item in history[-MAX_HISTORY_MESSAGES:]
        if isinstance(item, dict)
        and item.get("role") in ("user", "model")
        and isinstance(item.get("text"), str)
    ]
    if len(_history_cache) > 2000:
        _history_cache.clear()
    _history_cache[key] = history
    return history


def _save_history(chat_id, user_id, history):
    history = history[-MAX_HISTORY_MESSAGES:]
    _history_cache[(chat_id, user_id)] = history
    db.put(_history_scope(chat_id, user_id), "history", history)


def _enabled(chat_id):
    now = time.monotonic()
    cached = _enabled_cache.get(chat_id)
    if cached and now - cached[0] < 30:
        return cached[1]
    value = bool(db.get(f"c:{chat_id}", "chatbot_enabled", False))
    if len(_enabled_cache) > 3000:
        _enabled_cache.clear()
    _enabled_cache[chat_id] = (now, value)
    return value


def _set_enabled(chat_id, enabled):
    db.put(f"c:{chat_id}", "chatbot_enabled", bool(enabled))
    _enabled_cache[chat_id] = (time.monotonic(), bool(enabled))


def _triggered(msg, bot):
    text = msg.text or msg.caption or ""
    if FOXY_RE.search(text):
        return True

    replied = msg.reply_to_message
    if replied and replied.from_user and replied.from_user.id == bot.id:
        return True

    username = (bot.username or "").strip()
    if username and MENTION_RE.search(text):
        if any(
            match.group(1).casefold() == username.casefold()
            for match in MENTION_RE.finditer(text)
        ):
            return True

    return False


def _contents(history, user_text):
    contents = []
    for item in history[-MAX_HISTORY_MESSAGES:]:
        contents.append({
            "role": item["role"],
            "parts": [{"text": item["text"]}],
        })
    contents.append({"role": "user", "parts": [{"text": user_text[:MAX_INPUT_CHARS]}]})
    return contents


async def _ask_gemini(history, user_text):
    if not API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    client = await _get_client()
    url = API_URL.format(model=MODEL)
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": _contents(history, user_text),
        "generationConfig": {
            "temperature": 0.85,
            "topP": 0.9,
            "maxOutputTokens": MAX_OUTPUT_TOKENS,
        },
    }

    response = await client.post(
        url,
        params={"key": API_KEY},
        json=payload,
    )
    if response.status_code >= 400:
        try:
            detail = response.json().get("error", {}).get("message", "Gemini request failed")
        except Exception:
            detail = "Gemini request failed"
        raise RuntimeError(f"Gemini API {response.status_code}: {detail[:220]}")

    data = response.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini returned an empty response")

    parts = candidates[0].get("content", {}).get("parts", [])
    answer = "".join(
        part.get("text", "") for part in parts if isinstance(part, dict)
    ).strip()
    if not answer:
        raise RuntimeError("Gemini returned no text")
    return answer[:3900]


async def _typing(ctx, chat_id):
    try:
        await ctx.bot.send_chat_action(chat_id, ChatAction.TYPING)
    except Exception:
        pass


async def _respond(update, ctx):
    global _warned_missing_key
    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not msg or not chat or not user or user.is_bot:
        return

    key = (chat.id, user.id)
    now = time.monotonic()
    if now - _last_request.get(key, 0) < 1.0:
        return

    lock = _user_locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        return

    async with lock:
        _last_request[key] = time.monotonic()
        try:
            await _typing(ctx, chat.id)
            history = _get_history(chat.id, user.id)
            user_text = (msg.text or msg.caption or "").strip()
            if msg.reply_to_message and msg.reply_to_message.text:
                quoted = msg.reply_to_message.text[:500]
                user_text = f"Message being replied to: {quoted}\nUser says: {user_text}"
            answer = await _ask_gemini(history, user_text)
            new_history = history + [
                {"role": "user", "text": user_text[:MAX_INPUT_CHARS]},
                {"role": "model", "text": answer[:3900]},
            ]
            _save_history(chat.id, user.id, new_history)
            await msg.reply_text(answer, parse_mode=None, disable_web_page_preview=True)
        except Exception as error:
            if "GEMINI_API_KEY is not configured" in str(error):
                if not _warned_missing_key:
                    log.warning("Chatbot disabled: GEMINI_API_KEY is not configured.")
                    _warned_missing_key = True
                return
            log.warning("Foxy chatbot request failed: %s", error)
            try:
                await msg.reply_text(
                    "Abhi thoda issue aa raha hai 😅 Ek baar phir try karo.",
                    parse_mode=None,
                )
            except Exception:
                pass


@command("chatbot")
async def cmd_chatbot(update, ctx):
    chat = await target(update, ctx)
    if not chat:
        return

    args = [arg.lower() for arg in ctx.args]
    if not args:
        enabled = _enabled(chat.id)
        return await reply(
            update,
            "<b>🦊 Foxy Chatbot</b>\n\n"
            f"<b>Status:</b> {'🟢 Enabled' if enabled else '🔴 Disabled'}\n"
            f"<b>Model:</b> <code>{MODEL}</code>\n"
            f"<b>Gemini API:</b> {'✅ Configured' if API_KEY else '❌ Missing GEMINI_API_KEY'}\n\n"
            "<b>Commands</b>\n"
            "• <code>/chatbot on</code> — Enable in this group.\n"
            "• <code>/chatbot off</code> — Disable in this group.\n"
            "• <code>/chatreset</code> — Clear your chat memory.\n\n"
            "Group triggers: <code>foxy</code>, reply to Foxy, or mention Foxy."
        )

    if args[0] not in ("on", "off"):
        return await reply(update, "Usage: <code>/chatbot on</code> or <code>/chatbot off</code>.")

    if not await is_admin(chat, update.effective_user.id, ctx):
        return await reply(update, "⚠️ Only group admins can change chatbot settings.")

    enabled = args[0] == "on"
    _set_enabled(chat.id, enabled)
    await reply(
        update,
        f"🦊 Foxy chatbot has been {'🟢 enabled' if enabled else '🔴 disabled'}"
        + (" in this group." if chat.type != ChatType.PRIVATE else "."),
    )


@command("chatreset")
async def cmd_chatreset(update, ctx):
    chat = update.effective_chat
    user = update.effective_user
    if not chat or not user:
        return
    scope = _history_scope(chat.id, user.id)
    db.delete(scope, "history")
    _history_cache.pop((chat.id, user.id), None)
    await reply(update, "🧹 Your Foxy conversation memory has been cleared.")


@watcher(90)
async def chatbot_watcher(update, ctx):
    """Cheap trigger gate: do no Gemini or history work unless a group trigger matches."""
    chat = update.effective_chat
    msg = update.effective_message
    user = update.effective_user
    if (
        not chat or chat.type == ChatType.PRIVATE or
        not msg or not user or user.is_bot
    ):
        return

    if not _enabled(chat.id):
        return
    if not _triggered(msg, ctx.bot):
        return
    await _respond(update, ctx)
    return True


async def private_chat_handler(update, ctx):
    """Private chats auto-reply; group chats are handled by the normal watcher chain."""
    chat = update.effective_chat
    user = update.effective_user
    msg = update.effective_message
    if (
        not chat or chat.type != ChatType.PRIVATE or
        not user or user.is_bot or not msg or not (msg.text or "").strip()
    ):
        return
    await _respond(update, ctx)
