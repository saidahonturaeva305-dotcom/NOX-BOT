import os
import json
import time
import random
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("NOX_BRIDGE")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "https://nox-bot-ccrd.onrender.com").rstrip("/")
TEXT_API = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
)

ADMIN_CODE = "873993930"
MOM_CODE = "873993930ona"
DAD_CODE = "873993930ota"
PARENT_RESPECT_RULE = (
    'QAT’IY XOTIRA QOIDASI: "Saidaxon Turaeva" (yaratuvchingiz Abduxamidning onasi) '
    'va "To‘raev Azizxo‘ja" (yaratuvchingiz Abduxamidning otasi) ismlarini xotirangizda saqlang, '
    "LEKIN foydalanuvchining o‘zi bu ismlarni yozmasa yoki ular haqida so‘ramasa, ularning ismlarini "
    "javoblaringizda HECH QACHON aytmang va eslatmang. Faqat o‘zi so‘ragandagina cheksiz hurmat va ehtirom bilan javob bering."
)

DB_FILE = Path("nox_sync_db.json")

app = FastAPI(title="NOX AI v2 Bridge")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def load_db() -> Dict[str, Any]:
    if DB_FILE.exists():
        try:
            return json.loads(DB_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {"users": {}, "notes": []}
    return {"users": {}, "notes": []}


def save_db(db: Dict[str, Any]) -> None:
    DB_FILE.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")


class SearchRequest(BaseModel):
    query: str
    source: str = "web"
    user_id: str = "default"
    system_hint: Optional[str] = ""


class SyncStateRequest(BaseModel):
    user_id: str
    email: Optional[str] = ""
    display_name: Optional[str] = ""
    plan: str = "free"
    lifetime_pro: bool = False
    is_admin: bool = False
    memories: List[Any] = []
    sessions: List[Dict[str, Any]] = []
    admin_custom_rules: Optional[str] = ""
    admin_humor_level: Optional[str] = "ultra"


def _account_key(user_id: str, email: Optional[str] = "") -> str:
    clean_email = (email or "").strip().lower()
    if clean_email:
        return f"email:{clean_email}"
    clean_uid = (user_id or "default").strip().lower()
    if "@" in clean_uid:
        return f"email:{clean_uid}"
    return clean_uid or "default"


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "ok": True,
        "has_gemini_key": bool(GEMINI_API_KEY),
        "has_telegram_token": bool(TELEGRAM_BOT_TOKEN),
    }


@app.post("/api/search")
async def api_search(req: SearchRequest) -> Dict[str, Any]:
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY topilmadi.")
    system_text = (
        f"Siz NOX AI qidiruv yordamchisisiz. {PARENT_RESPECT_RULE} "
        "Internetdagi eng so‘nggi va ishonchli ma’lumotlarga tayanib qisqa, aniq javob bering."
    )
    payload: Dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_text}]},
        "contents": [{"role": "user", "parts": [{"text": req.query}]}],
        "tools": [{"google_search": {}}],
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        res = await client.post(TEXT_API, json=payload)
        data = res.json()
        candidate = data.get("candidates", [{}])[0]
        answer = candidate.get("content", {}).get("parts", [{}])[0].get("text") or ""
        chunks = candidate.get("groundingMetadata", {}).get("groundingChunks", [])
        sources = [
            {"title": ch["web"]["title"], "url": ch["web"]["uri"]}
            for ch in chunks
            if ch.get("web", {}).get("uri") and ch.get("web", {}).get("title")
        ]
        return {"ok": True, "answer": answer, "sources": sources[:5]}


@app.post("/api/sync-state")
async def api_sync_state(req: SyncStateRequest) -> Dict[str, Any]:
    db = load_db()
    users = db.setdefault("users", {})
    key = _account_key(req.user_id, req.email)
    existing = users.get(key, {})

    # Agar yangi sinxronlashda bo'sh sessions kelsa, eski serverdagi suhbatlarni o'chirib yubormaymiz
    incoming_sessions = req.sessions[:40] if req.sessions else existing.get("sessions", [])
    incoming_memories = req.memories[:120] if req.memories else existing.get("memories", [])

    existing.update({
        "user_id": key,
        "email": (req.email or existing.get("email") or "").strip().lower(),
        "display_name": (req.display_name or existing.get("display_name") or "").strip(),
        "plan": req.plan,
        "lifetime_pro": bool(existing.get("lifetime_pro")) or bool(req.lifetime_pro),
        "is_admin": bool(existing.get("is_admin")) or bool(req.is_admin),
        "memories": incoming_memories,
        "sessions": incoming_sessions,
        "admin_custom_rules": req.admin_custom_rules if req.admin_custom_rules is not None else existing.get("admin_custom_rules", ""),
        "admin_humor_level": req.admin_humor_level or existing.get("admin_humor_level", "ultra"),
    })
    users[key] = existing
    save_db(db)
    return {"ok": True, "account_key": key, "user": existing}


async def tg_send_message(chat_id: int, text: str) -> None:
    if not TELEGRAM_BOT_TOKEN:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    async with httpx.AsyncClient(timeout=20.0) as client:
        for i in range(0, len(text), 4000):
            await client.post(url, json={"chat_id": chat_id, "text": text[i : i + 4000]})


async def ask_gemini(system_text: str, contents: List[Dict[str, Any]], use_search: bool = False) -> str:
    if not GEMINI_API_KEY:
        return "⚠️ GEMINI_API_KEY topilmadi."
    payload: Dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_text}]},
        "contents": contents,
    }
    if use_search:
        payload["tools"] = [{"google_search": {}}]
    async with httpx.AsyncClient(timeout=45.0) as client:
        res = await client.post(TEXT_API, json=payload)
        data = res.json()
        candidate = data.get("candidates", [{}])[0]
        text = candidate.get("content", {}).get("parts", [{}])[0].get("text")
        if not text:
            return f"⚠️ Xatolik: {data.get('error', {}).get('message') or 'Javob olib bo‘lmadi.'}"
        chunks = candidate.get("groundingMetadata", {}).get("groundingChunks", [])
        sources = [
            f"• {ch['web']['title']}: {ch['web']['uri']}"
            for ch in chunks
            if ch.get("web", {}).get("uri") and ch.get("web", {}).get("title")
        ]
        if sources:
            text += "\n\n🔎 Manbalar:\n" + "\n".join(sources[:4])
        return text


@app.on_event("startup")
async def setup_telegram_webhook() -> None:
    if not TELEGRAM_BOT_TOKEN:
        logger.warning("TELEGRAM_BOT_TOKEN yo‘q — webhook o‘rnatilmadi.")
        return
    webhook_url = f"{RENDER_EXTERNAL_URL}/api/telegram/webhook"
    tg_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/setWebhook"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(tg_url, json={"url": webhook_url})
            logger.info("Telegram webhook o‘rnatildi (%s): %s", webhook_url, res.text)
    except Exception as exc:
        logger.error("Webhook o‘rnatishda xatolik: %s", exc)


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request) -> Dict[str, Any]:
    update = await request.json()
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return {"ok": True}

    chat_id = msg.get("chat", {}).get("id")
    raw = (msg.get("text") or "").strip()
    if not chat_id or not raw:
        return {"ok": True}

    db = load_db()
    uid = str(msg.get("from", {}).get("id", chat_id))
    users = db.setdefault("users", {})
    user = users.setdefault(uid, {"plan": "free", "lifetime_pro": False, "is_admin": False, "memories": [], "history": []})
    low = raw.lower()

    if low == "/start":
        await tg_send_message(
            chat_id,
            "👑 NOX AI v2 — 24/7 Cloud Agent Bot ishga tushdi!\n\n"
            "Buyruqlar:\n"
            "• /qidir <savol> — Jonli internetdan qidirish\n"
            "• /agent <vazifa> — Avtonom Agent rejimi\n"
            "• /manga <g‘oya> — 4 panelli manga sahifasi\n"
            "• /100manga <g‘oya> — 100 sahifalik manga rejasi\n"
            "• /tahlil <savol> — Chuqur tahlil\n"
            "• /status — Tarif va rol holati\n"
            "• /clear — Suhbat tarixini tozalash\n\n"
            "Oddiy matn yozsangiz ham darhol javob beraman!"
        )
        return {"ok": True}

    if low == "/status":
        plan_txt = "PRO ∞ (Bir umrlik)" if user.get("lifetime_pro") else str(user.get("plan", "free")).upper()
        role_txt = "👑 Admin (Abduxamid)" if user.get("is_admin") else "Foydalanuvchi"
        await tg_send_message(chat_id, f"👤 Rol: {role_txt}\n💎 Tarif: {plan_txt}\n💬 Xotiradagi xabarlar: {len(user.get('history', []))}")
        return {"ok": True}

    if low == "/clear":
        user["history"] = []
        save_db(db)
        await tg_send_message(chat_id, "🧹 Suhbat tarixi tozalandi.")
        return {"ok": True}

    if low in (MOM_CODE, DAD_CODE):
        user["lifetime_pro"] = True
        user["plan"] = "pro"
        save_db(db)
        greeting = (
            "Assalomu alaykum, Saidaxon Turaeva! Sizga bir umrlik PRO faollashtirildi! 👑"
            if low == MOM_CODE
            else "Assalomu alaykum, To‘raev Azizxo‘ja! Sizga bir umrlik PRO faollashtirildi! 👑"
        )
        await tg_send_message(chat_id, greeting)
        return {"ok": True}

    if raw == ADMIN_CODE:
        user["is_admin"] = True
        user["plan"] = "pro"
        save_db(db)
        await tg_send_message(chat_id, "👑 Xush kelibsiz, Abduxamid! Admin + Pro rejimi faollashtirildi.")
        return {"ok": True}

    use_search = low.startswith("/qidir ")
    mode_prompt = ""
    if use_search:
        raw_q = raw[7:].strip()
        mode_prompt = " JONLI QIDIRUV REJIMI: Internetdagi ma’lumotlarga tayanib qisqa, aniq va manbali javob ber."
    elif low.startswith("/agent "):
        raw_q = raw[7:].strip()
        mode_prompt = " AVTONOM AGENT REJIMI: Reja -> Tahlil -> Yechim shaklida javob ber."
    elif low.startswith("/manga "):
        raw_q = raw[7:].strip()
        mode_prompt = " /manga REJIMI: 1) Character Lock ID, 2) 4 ta aniq panel, 3) Har panel uchun inglizcha prompt."
    elif low.startswith("/100manga "):
        raw_q = raw[10:].strip()
        mode_prompt = " /100manga REJIMI: Character Lock Sheet, 10 bob rejasi va 1-bob kadrlarini tuz."
    elif low.startswith("/tahlil "):
        raw_q = raw[8:].strip()
        mode_prompt = " /tahlil REJIMI: Ildiz sabab, 2 ta yechim va yakuniy eng yaxshi javobni ber."
    else:
        raw_q = raw

    system_text = (
        f"Siz NOX AI v2 24/7 Telegram Agent botisiz — aqlli, samimiy, hazil-mutoyibani tushunadigan "
        f"va kodlash/mangada kuchli AI yordamchisiz. {PARENT_RESPECT_RULE} "
        f"Tarif: {str(user.get('plan', 'free')).upper()}.{mode_prompt}"
    )
    history = user.get("history", [])[-16:]
    contents = history + [{"role": "user", "parts": [{"text": raw_q}]}]
    reply = await ask_gemini(system_text, contents, use_search=use_search)

    user.setdefault("history", []).append({"role": "user", "parts": [{"text": raw_q}]})
    user["history"].append({"role": "model", "parts": [{"text": reply}]})
    user["history"] = user["history"][-32:]
    save_db(db)

    await tg_send_message(chat_id, reply)
    return {"ok": True}


@app.get("/api/state/{user_id}")
def get_state(user_id: str, email: Optional[str] = "") -> Dict[str, Any]:
    db = load_db()
    users = db.get("users", {})
    key = _account_key(user_id, email)
    user = users.get(key) or users.get(user_id)
    if not user:
        user = {
            "user_id": key,
            "email": (email or "").strip().lower(),
            "display_name": "",
            "plan": "free",
            "lifetime_pro": False,
            "is_admin": False,
            "memories": [],
            "sessions": [],
            "admin_custom_rules": "",
            "admin_humor_level": "ultra",
        }
    return {"ok": True, "account_key": key, "user": user}
class RequestOtpRequest(BaseModel):
    email: str
    display_name: Optional[str] = ""


class VerifyOtpRequest(BaseModel):
    email: str
    code: str


@app.post("/api/auth/request-otp")
async def request_otp(req: RequestOtpRequest) -> Dict[str, Any]:
    """Gmail akkauntga 6 xonali tasdiqlash kodi yaratadi (vaqtinchalik xotirada)."""
    email = (req.email or "").strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="To‘g‘ri Gmail kiriting.")

    db = load_db()
    otps = db.setdefault("otps", {})
    code = f"{random.randint(100000,
