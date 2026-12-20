"""
NOX AI v2 — Alohida Telegram AI Agent Bot (To‘liq va xatosiz versiya)
Talablar:
  pip install python-telegram-bot httpx python-dotenv

Ishga tushirish:
  1) .env fayl yaratib, quyidagilarni yozing:
       TELEGRAM_BOT_TOKEN=BotFather_bergan_token
       GEMINI_API_KEY=Google_AI_Studio_kalitingiz
  2) python nox_agent_bot.py
"""

import os
import json
import base64
import logging
from pathlib import Path
from typing import Dict, Any, List

import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("NOX_AGENT_BOT")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

TEXT_API = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
)
IMAGE_API = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"gemini-2.5-flash-image:generateContent?key={GEMINI_API_KEY}"
)

DB_FILE = Path("nox_bot_users.json")

# Maxfiy kodlar (NOX AI v2 bilan bir xil)
ADMIN_CODE = "873993930"
MOM_CODE = "873993930ona"
DAD_CODE = "873993930ota"

PARENT_RESPECT_RULE = (
    'QAT’IY XOTIRA QOIDASI: "Saidaxon Turaeva" (yaratuvchingiz Abduxamidning onasi) '
    'va "To‘raev Azizxo‘ja" (yaratuvchingiz Abduxamidning otasi) ismlarini eshitsangiz, '
    "ularga cheksiz hurmat, ehtirom va samimiyat bilan javob bering."
)


def load_db() -> Dict[str, Any]:
    if DB_FILE.exists():
        try:
            return json.loads(DB_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_db(db: Dict[str, Any]) -> None:
    DB_FILE.write_text(
        json.dumps(db, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_user(db: Dict[str, Any], user_id: int) -> Dict[str, Any]:
    uid = str(user_id)
    if uid not in db:
        db[uid] = {
            "plan": "free",
            "lifetime_pro": False,
            "is_admin": False,
            "history": [],
        }
    return db[uid]


async def call_gemini(
    system_text: str,
    contents: List[Dict[str, Any]],
    use_search: bool = False,
) -> str:
    payload: Dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_text}]},
        "contents": contents,
    }
    if use_search:
        payload["tools"] = [{"google_search": {}}]

    async with httpx.AsyncClient(timeout=60.0) as client:
        for attempt in range(3):
            try:
                res = await client.post(TEXT_API, json=payload)
                if res.status_code in (429, 500, 502, 503) and attempt < 2:
                    continue
                data = res.json()
                candidate = data.get("candidates", [{}])[0]
                text = (
                    candidate.get("content", {})
                    .get("parts", [{}])[0]
                    .get("text")
                )
                if text:
                    chunks = (
                        candidate.get("groundingMetadata", {})
                        .get("groundingChunks", [])
                    )
                    sources = []
                    for ch in chunks:
                        web = ch.get("web", {})
                        if web.get("uri") and web.get("title"):
                            sources.append(f"• {web['title']}: {web['uri']}")
                    if sources:
                        text += "\n\n🔎 Manbalar:\n" + "\n".join(sources[:4])
                    return text
                err = data.get("error", {}).get("message")
                return f"⚠️ Xatolik: {err or 'Javob olib bo‘lmadi.'}"
            except Exception as exc:
                if attempt == 2:
                    return f"⚠️ Tarmoq xatoligi: {exc}"
    return "Javob olib bo‘lmadi."


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = (
        "👑 *NOX AI v2 — Professional Agent Bot* ishga tushdi!\n\n"
        "Buyruqlar:\n"
        "• `/qidir <savol>` — Jonli internetdan qidirish (Google Search)\n"
        "• `/agent <vazifa>` — Avtonom Agent rejimi (reja → tahlil → yechim)\n"
        "• `/manga <g‘oya>` — 4 panelli manga sahifasi\n"
        "• `/100manga <g‘oya>` — 100 sahifalik manga rejasi (Character Lock ID)\n"
        "• `/tahlil <savol>` — 2 bosqichli chuqur tahlil\n"
        "• `/rasm <tavsif>` — Rasm yaratish\n"
        "• `/status` — Akkaunt va tarif holati\n"
        "• `/clear` — Suhbat tarixini tozalash\n\n"
        "Oddiy matn yoki rasm yuborsangiz ham tahlil qilib javob beraman!"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = load_db()
    user = get_user(db, update.effective_user.id)
    plan_txt = "PRO ∞ (Bir umrlik)" if user["lifetime_pro"] else user["plan"].upper()
    role_txt = "👑 Admin (Abduxamid)" if user["is_admin"] else "Foydalanuvchi"
    await update.message.reply_text(
        f"👤 Rol: {role_txt}\n"
        f"💎 Tarif: {plan_txt}\n"
        f"💬 Xotiradagi xabarlar: {len(user['history'])}"
    )


async def clear_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = load_db()
    user = get_user(db, update.effective_user.id)
    user["history"] = []
    save_db(db)
    await update.message.reply_text("🧹 Suhbat tarixi tozalandi.")


async def rasm_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    prompt = " ".join(context.args).strip()
    if not prompt:
        await update.message.reply_text("Misol: `/rasm kiberpank Toshkent kechasi`", parse_mode="Markdown")
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_PHOTO)
    payload = {
        "contents": [{"parts": [{"text": f"{prompt}, high quality digital art, crisp details"}]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            res = await client.post(IMAGE_API, json=payload)
            data = res.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            for p in parts:
                inline = p.get("inlineData")
                if inline and inline.get("data"):
                    img_bytes = base64.b64decode(inline["data"])
                    await update.message.reply_photo(photo=img_bytes, caption=f"🎨 {prompt}")
                    return
            err = data.get("error", {}).get("message")
            await update.message.reply_text(f"⚠️ Rasm yaratib bo‘lmadi: {err or 'API javob bermadi.'}")
    except Exception as exc:
        await update.message.reply_text(f"⚠️ Rasm yaratishda xatolik: {exc}")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.photo:
        return
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    try:
        photo = update.message.photo[-1]
        tg_file = await context.bot.get_file(photo.file_id)
        img_bytes = await tg_file.download_as_bytearray()
        b64 = base64.b64encode(bytes(img_bytes)).decode("utf-8")
        caption = (update.message.caption or "Ushbu rasmni batafsil tahlil qilib bering.").strip()

        db = load_db()
        user = get_user(db, update.effective_user.id)
        system_text = (
            f"Siz NOX AI v2 Telegram Agent botisiz. {PARENT_RESPECT_RULE} "
            f"Tarif: {user['plan'].upper()}."
        )
        contents = [
            {
                "role": "user",
                "parts": [
                    {"text": caption},
                    {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                ],
            }
        ]
        reply = await call_gemini(system_text, contents, use_search=False)
        for i in range(0, len(reply), 4000):
            await update.message.reply_text(reply[i : i + 4000])
    except Exception as exc:
        await update.message.reply_text(f"⚠️ Rasmni tahlil qilishda xatolik: {exc}")


async def handle_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    forced_mode: str = "",
) -> None:
    raw = (update.message.text or "").strip()
    if not raw:
        return

    db = load_db()
    user = get_user(db, update.effective_user.id)
    low = raw.lower()

    if low in (MOM_CODE, DAD_CODE):
        user["lifetime_pro"] = True
        user["plan"] = "pro"
        save_db(db)
        greeting = (
            "Assalomu alaykum, Saidaxon Turaeva! Sizga bir umrlik PRO faollashtirildi! 👑"
            if low == MOM_CODE
            else "Assalomu alaykum, To‘raev Azizxo‘ja! Sizga bir umrlik PRO faollashtirildi! 👑"
        )
        await update.message.reply_text(greeting)
        return

    if raw == ADMIN_CODE:
        user["is_admin"] = True
        user["plan"] = "pro"
        save_db(db)
        await update.message.reply_text("👑 Xush kelibsiz, Abduxamid! Admin + Pro rejimi faollashtirildi.")
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

    use_search = forced_mode == "search" or low.startswith("/qidir ")
    mode_prompt = ""
    if use_search:
        mode_prompt = " JONLI QIDIRUV REJIMI: Internetdagi eng so‘nggi va ishonchli ma’lumotlarga tayanib qisqa, aniq va manbali javob ber."
    elif forced_mode == "agent" or low.startswith("/agent "):
        mode_prompt = (
            " AVTONOM AGENT REJIMI: Vazifani 1) Maqsad va reja, 2) Qadam-baqadam bajarish, "
            "3) Xatolarni tekshirish (self-audit), 4) Yakuniy tayyor natija shaklida bajar."
        )
    elif forced_mode == "manga" or low.startswith("/manga "):
        mode_prompt = (
            " /manga REJIMI: 1) Qahramonlar (Character Lock ID), 2) 4 ta aniq panel "
            "(kamera burchagi, harakat, SFX, dialog), 3) Har bir panel uchun tayyor `/rasm ...` inglizcha prompt."
        )
    elif forced_mode == "100manga" or low.startswith("/100manga "):
        mode_prompt = (
            " /100manga REJIMI: 1) Character Lock Sheet, 2) 10 ta bob rejasi, "
            "3) 1-bobning batafsil kadr va `/rasm` promptlari."
        )
    elif forced_mode == "tahlil" or low.startswith("/tahlil "):
        mode_prompt = (
            " /tahlil REJIMI: 1) Ildiz sabab va cheklovlar, 2) 2 ta muqobil yechim, "
            "3) Xato/edge-case tekshiruvi, 4) Yakuniy eng yaxshi javob."
        )

    system_text = (
        f"Siz NOX AI v2 Telegram Agent botisiz — aqlli, samimiy, hazil-mutoyibani tushunadigan "
        f"va kodlash/mangada kuchli AI yordamchisiz. {PARENT_RESPECT_RULE} "
        f"Tarif: {user['plan'].upper()}.{mode_prompt}"
    )

    history = user["history"][-20:]
    contents = history + [{"role": "user", "parts": [{"text": raw}]}]
    reply = await call_gemini(system_text, contents, use_search=use_search)

    user["history"].append({"role": "user", "parts": [{"text": raw}]})
    user["history"].append({"role": "model", "parts": [{"text": reply}]})
    user["history"] = user["history"][-40:]
    save_db(db)

    for i in range(0, len(reply), 4000):
        await update.message.reply_text(reply[i : i + 4000])


def main() -> None:
    if not TELEGRAM_BOT_TOKEN or not GEMINI_API_KEY:
        raise RuntimeError("TELEGRAM_BOT_TOKEN va GEMINI_API_KEY .env faylda bo‘lishi shart!")

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("clear", clear_cmd))
    app.add_handler(CommandHandler("rasm", rasm_cmd))
    app.add_handler(CommandHandler("qidir", lambda u, c: handle_text(u, c, "search")))
    app.add_handler(CommandHandler("agent", lambda u, c: handle_text(u, c, "agent")))
    app.add_handler(CommandHandler("manga", lambda u, c: handle_text(u, c, "manga")))
    app.add_handler(CommandHandler("100manga", lambda u, c: handle_text(u, c, "100manga")))
    app.add_handler(CommandHandler("tahlil", lambda u, c: handle_text(u, c, "tahlil")))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("NOX AI v2 Professional Agent Bot ishga tushdi...")
    app.run_polling()


if __name__ == "__main__":
    main()