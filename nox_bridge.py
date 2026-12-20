import os
import json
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
    plan: str = "free"
    lifetime_pro: bool = False
    is_admin: bool = False
    memories: List[str] = []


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
    existing = users.get(req.user_id, {})
    existing.update({
        "plan": req.plan,
        "lifetime_pro": req.lifetime_pro,
        "is_admin": req.is_admin,
        "memories": req.memories[:120],
    })
    users[req.user_id] = existing
    save_db(db)
    return {"ok": True, "user": existing}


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
            "
