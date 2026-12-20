import os
import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("NOX_BRIDGE")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
TEXT_API = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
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
    return {"ok": True, "has_gemini_key": bool(GEMINI_API_KEY)}


@app.post("/api/search")
async def search_fact(req: SearchRequest) -> Dict[str, Any]:
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY topilmadi (.env)")

    system_text = (
        "Siz NOX Bot qidiruv moduli siz. Foydalanuvchi savoliga Google Search orqali "
        "aniq, qisqa va manbali javob bering. " + (req.system_hint or "")
    ).strip()

    payload: Dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_text}]},
        "contents": [{"role": "user", "parts": [{"text": req.query}]}],
        "tools": [{"google_search": {}}],
    }

    async with httpx.AsyncClient(timeout=45.0) as client:
        res = await client.post(TEXT_API, json=payload)
        data = res.json()
        candidate = data.get("candidates", [{}])[0]
        text = candidate.get("content", {}).get("parts", [{}])[0].get("text")
        if not text:
            err = data.get("error", {}).get("message") or "Qidiruv natijasi chiqmadi."
            raise HTTPException(status_code=502, detail=err)

        chunks = candidate.get("groundingMetadata", {}).get("groundingChunks", [])
        sources = []
        for ch in chunks:
            web = ch.get("web", {})
            if web.get("uri") and web.get("title"):
                sources.append({"title": web["title"], "url": web["uri"]})

        db = load_db()
        db.setdefault("notes", []).append({
            "source": req.source,
            "user_id": req.user_id,
            "query": req.query,
            "answer": text[:1500],
        })
        db["notes"] = db["notes"][-100:]
        save_db(db)

        return {"answer": text, "sources": sources[:5]}


@app.post("/api/sync-state")
def sync_state(req: SyncStateRequest) -> Dict[str, Any]:
    db = load_db()
    db.setdefault("users", {})[req.user_id] = {
        "plan": req.plan,
        "lifetime_pro": req.lifetime_pro,
        "is_admin": req.is_admin,
        "memories": req.memories[-120:],
    }
    save_db(db)
    return {"ok": True}


@app.get("/api/state/{user_id}")
def get_state(user_id: str) -> Dict[str, Any]:
    db = load_db()
    user = db.get("users", {}).get(user_id, {
        "plan": "free",
        "lifetime_pro": False,
        "is_admin": False,
        "memories": [],
    })
    return {"ok": True, "user": user}