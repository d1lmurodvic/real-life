"""Real life zam-zam: buyurtma qabul qiluvchi Telegram bot (aiogram 3).

Tuzilishi:
  * mijoz qismi (faqat shaxsiy chatda): til, menyu, savatcha, buyurtma berish, buyurtmalarim
  * admin panel (ADMIN_IDS dagi foydalanuvchilar uchun): yangi va faol buyurtmalar, qidirish,
    statistika, xabar yuborish (broadcast), mijoz rejimi
  * buyurtma kartochkalari admin guruhida (ADMIN_CHAT_ID), holatni tugmalar bilan o'zgartirish

Ishonchlilik:
  * bot holati (FSM) SQLite da saqlanadi: bot qayta ishga tushsa ham mijozning savatchasi yo'qolmaydi
  * bitta foydalanuvchining xabarlari navbat bilan ishlanadi: ikki marta bosish ikki buyurtma yaratmaydi
  * holat o'zgarishi atomik: ikki admin bir vaqtda bossa ham faqat bittasi o'tadi
  * eski tugmalar va noto'g'ri kiritilgan ma'lumotlar xavfsiz ishlanadi
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import logging.handlers
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import BaseFilter, Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.base import BaseStorage, StorageKey
from aiogram.types import (
    BotCommand, BotCommandScopeChat, CallbackQuery, ErrorEvent, FSInputFile, LabeledPrice, PreCheckoutQuery,
    InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
    Message, ReplyKeyboardMarkup, ReplyParameters, TelegramObject,
)
from dotenv import load_dotenv

import db
from texts import all_variants, t

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")
db.DB_PATH = os.getenv("DB_PATH") or db.DB_PATH  # .env dagi DB_PATH ham hisobga olinsin


def _int_env(name: str) -> int:
    v = (os.getenv(name) or "").strip()
    try:
        return int(v) if v else 0
    except ValueError:
        raise SystemExit(f".env dagi {name} noto'g'ri: son bo'lishi kerak")


BOT_TOKEN = (os.getenv("BOT_TOKEN") or "").strip()
ADMIN_CHAT_ID = _int_env("ADMIN_CHAT_ID")
ADMIN_IDS = {int(x) for x in re.split(r"[,\s]+", os.getenv("ADMIN_IDS", "")) if x.strip().lstrip("-").isdigit()}

CATALOG = json.loads((BASE_DIR / "products.json").read_text(encoding="utf-8"))
PRODUCTS: Dict[str, dict] = {p["id"]: p for p in CATALOG["products"]}

# Click / Payme: BotFather → Payments dan olingan provider token. Bo'sh bo'lsa faqat naqd to'lov.
PAYMENT_TOKEN = (os.getenv("PAYMENT_PROVIDER_TOKEN") or "").strip()
if PAYMENT_TOKEN in ("0", "-", "none", "None", "false"):
    PAYMENT_TOKEN = ""
PAYMENT_CURRENCY = "UZS"
REMINDER_DAYS = int(CATALOG.get("reminder_days", 7) or 0)
REMINDER_HOURS = CATALOG.get("reminder_hours", [10, 20])


def bonus_cfg() -> Optional[dict]:
    b = CATALOG.get("bonus") or {}
    if b.get("enabled") and b.get("product_id") in PRODUCTS and int(b.get("every", 0)) >= 2:
        return {"pid": b["product_id"], "every": int(b["every"]), "once": bool(b.get("once", False))}
    return None

TASHKENT = timezone(timedelta(hours=5))
STATUSES = ["new", "accepted", "delivering", "done", "cancelled"]
FINAL = {"done", "cancelled"}
# qaysi holatga qaysi holatlardan o'tish mumkin
ALLOWED_FROM = {
    "accepted": ["new"],
    "delivering": ["new", "accepted"],
    "done": ["new", "accepted", "delivering"],
    "cancelled": ["new", "accepted", "delivering"],
}
LIST_LIMIT = 10

log = logging.getLogger("zamzam")


class Order(StatesGroup):
    product = State()
    qty = State()
    more = State()
    edit_qty = State()
    name = State()
    phone = State()
    address = State()
    comment = State()
    confirm = State()


class Admin(StatesGroup):
    find = State()
    broadcast = State()
    broadcast_confirm = State()


# =====================================================================
#  Infratuzilma: SQLite FSM, navbat (lock) middleware, filtrlar
# =====================================================================

class SQLiteStorage(BaseStorage):
    """FSM holatini SQLite da saqlaydi (bot qayta ishga tushganda savatcha yo'qolmaydi)."""

    @staticmethod
    def _key(k: StorageKey) -> str:
        return f"{k.bot_id}:{k.chat_id}:{k.user_id}:{k.thread_id}:{getattr(k, 'business_connection_id', None)}:{k.destiny}"

    async def set_state(self, key: StorageKey, state=None) -> None:
        if isinstance(state, State):
            state = state.state
        await db.fsm_set_state(self._key(key), state)

    async def get_state(self, key: StorageKey) -> Optional[str]:
        return (await db.fsm_get(self._key(key)))[0]

    async def set_data(self, key: StorageKey, data) -> None:
        await db.fsm_set_data(self._key(key), dict(data))

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        return dict((await db.fsm_get(self._key(key)))[1])

    async def close(self) -> None:
        pass


class UserLock(BaseMiddleware):
    """Bitta foydalanuvchining yangilanishlarini navbat bilan ishlaydi (ikki marta bosishdan himoya)."""

    def __init__(self):
        self.locks: Dict[int, asyncio.Lock] = {}

    async def __call__(self, handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: Dict[str, Any]) -> Any:
        user = getattr(event, "from_user", None)
        if not user:
            return await handler(event, data)
        lock = self.locks.setdefault(user.id, asyncio.Lock())
        async with lock:
            # holat navbat kutilgandan keyin qayta o'qiladi (oldingi bosish uni o'zgartirgan bo'lishi mumkin)
            state = data.get("state")
            if state is not None:
                data["raw_state"] = await state.get_state()
            return await handler(event, data)


class IsAdmin(BaseFilter):
    async def __call__(self, event: TelegramObject) -> bool:
        user = getattr(event, "from_user", None)
        return bool(user and user.id in ADMIN_IDS)


def can_manage(cb: CallbackQuery) -> bool:
    """Buyurtma holatini o'zgartirish huquqi."""
    if cb.from_user.id in ADMIN_IDS:
        return True
    # ADMIN_IDS bo'sh bo'lsa, admin guruhidagi har kim boshqara oladi
    return not ADMIN_IDS and bool(cb.message) and cb.message.chat.id == ADMIN_CHAT_ID


# =====================================================================
#  Yordamchi funksiyalar
# =====================================================================

def esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def fmt_price(n: int, lang: str = "uz") -> str:
    return f"{int(n):,}".replace(",", " ") + " " + t(lang, "sum")


def pname(p: dict, lang: str) -> str:
    return p.get(f"name_{lang}") or p["name_uz"]


def short(p: dict, lang: str) -> str:
    return p.get(f"short_{lang}") or p.get("short") or pname(p, lang)


def qmin(p: dict) -> int:
    return max(1, int(p.get("min_qty", 1)))


def qmax(p: dict) -> int:
    return max(qmin(p), int(p.get("max_qty", 500)))


def in_work_hours() -> bool:
    start, end = CATALOG.get("work_hours", [0, 24])
    return start <= datetime.now(TASHKENT).hour < end


def clean_cart(cart: List[dict]) -> Tuple[List[dict], bool]:
    """Savatchani tekshiradi: o'chirilgan mahsulotlar va noto'g'ri sonlarni tuzatadi."""
    out, changed, seen = [], False, set()
    for it in cart or []:
        p = PRODUCTS.get(it.get("id"))
        if not p or it["id"] in seen:
            changed = True
            continue
        seen.add(it["id"])
        try:
            q = int(it.get("qty", 0))
        except (TypeError, ValueError):
            q = 0
        fixed = min(max(q, qmin(p)), qmax(p))
        if fixed != q:
            changed = True
        out.append({"id": it["id"], "qty": fixed})
    return out, changed


def cart_text(cart: List[dict], lang: str, bonus: Optional[dict] = None) -> Tuple[str, int]:
    """Savatcha matni va yakuniy summa (bonus chegirmasi ayirilgan)."""
    lines, total, unknown = [], 0, False
    for it in cart:
        p = PRODUCTS[it["id"]]
        if p.get("price"):
            sub = p["price"] * it["qty"]
            total += sub
            lines.append(f"• {esc(pname(p, lang))} × {it['qty']} = {fmt_price(sub, lang)}")
        else:
            unknown = True
            lines.append(f"• {esc(pname(p, lang))} × {it['qty']}")
    if bonus and bonus.get("free"):
        p = PRODUCTS[bonus["pid"]]
        lines.append(t(lang, "bonus_line", n=bonus["free"], product=esc(short(p, lang)),
                       sum=fmt_price(bonus["discount"], lang)))
        total = max(0, total - bonus["discount"])
    if not unknown and cart:
        lines.append(f"\n<b>{t(lang, 'total')}: {fmt_price(total, lang)}</b>")
    return "\n".join(lines), total


async def compute_bonus(user_id: int, cart: List[dict]) -> Optional[dict]:
    """Har N-chi idish bepul (once=True bo'lsa faqat 1 marta, yangi mijoz 10 taga yetganda)."""
    cfg = bonus_cfg()
    if not cfg:
        return None
    q = sum(i["qty"] for i in cart if i["id"] == cfg["pid"])
    prev = await db.bonus_counted(user_id, cfg["pid"])
    n = cfg["every"]
    once = cfg.get("once", False)
    if once:
        if prev >= n or await db.bonus_used(user_id):
            return None
        free = 1 if (q > 0 and prev + q >= n) else 0
        left = 0 if (prev + q >= n) else (n - (prev + q))
    else:
        free = min(q, (prev + q) // n - prev // n)
        left = n - ((prev + q) % n)
    return {"pid": cfg["pid"], "every": n, "once": once, "free": free, "left": left,
            "discount": free * int(PRODUCTS[cfg["pid"]].get("price") or 0)}


def bonus_progress(bonus: Optional[dict], lang: str) -> str:
    if not bonus or bonus.get("left", 0) <= 0:
        return ""
    key = "bonus_progress_once" if bonus.get("once") else "bonus_progress"
    return t(lang, key, every=bonus["every"], product=esc(short(PRODUCTS[bonus["pid"]], lang)),
             left=bonus["left"])


def bottles_in_cart(cart: List[dict]) -> int:
    return sum(i["qty"] for i in cart if PRODUCTS.get(i["id"], {}).get("returnable"))


def parse_qty(text: str, p: dict, lang: str, already: int = 0) -> Tuple[Optional[int], Optional[str]]:
    """Qo'lda kiritilgan sonni tekshiradi. (son, None) yoki (None, xato matni) qaytaradi."""
    s = (text or "").strip().replace(" ", "")
    if not s.isdigit():
        return None, t(lang, "bad_qty", min=qmin(p))
    n = int(s)
    if n < 1:
        return None, t(lang, "bad_qty", min=qmin(p))
    if already + n < qmin(p):
        return None, t(lang, "min_qty", n=qmin(p))
    if already and already + n > qmax(p):
        return None, t(lang, "max_qty_cart", have=already, n=qmax(p))
    if n > qmax(p):
        return None, t(lang, "max_qty", n=qmax(p))
    return n, None


async def lang_of(user_id: int) -> str:
    return await db.get_lang(user_id) or "uz"


async def ctx(state: FSMContext, user_id: int) -> Tuple[dict, str]:
    data = await state.get_data()
    return data, data.get("lang") or await lang_of(user_id)


async def safe_edit(msg, text: str, kb: Optional[InlineKeyboardMarkup] = None, bot: Optional[Bot] = None,
                    chat_id: Optional[int] = None):
    """Xabarni tahrirlaydi. Tahrirlab bo'lmasa (eski xabar va h.k.) yangi xabar yuboradi."""
    if isinstance(msg, Message):
        try:
            return await msg.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
        except TelegramBadRequest as e:
            if "not modified" in str(e):
                return msg
            log.info("edit failed, sending new: %s", e)
        bot = bot or msg.bot
        chat_id = chat_id or msg.chat.id
    if bot and chat_id:
        return await bot.send_message(chat_id, text, reply_markup=kb, disable_web_page_preview=True)


async def drop_kb(msg):
    if isinstance(msg, Message):
        try:
            await msg.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass


async def drop_kb_by_id(bot: Optional[Bot], chat_id: Optional[int], message_id: Optional[int]):
    if not bot or not chat_id or not message_id:
        return
    try:
        await bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None)
    except TelegramBadRequest:
        pass


async def drop_ui(state: FSMContext, msg):
    """Oldingi faol buyurtma xabarining tugmalarini olib tashlaydi."""
    data = await state.get_data()
    old = data.get("ui_msg")
    if old and isinstance(msg, Message):
        await drop_kb_by_id(msg.bot, msg.chat.id, old)
        await state.update_data(ui_msg=None)


async def show_ui(state: FSMContext, msg, text: str, kb: Optional[InlineKeyboardMarkup], edit: bool = False):
    """Buyurtma jarayonida faqat bitta faol tugmali xabar saqlaydi."""
    data = await state.get_data()
    old = data.get("ui_msg")
    if edit:
        sent = await safe_edit(msg, text, kb)
    else:
        sent = await msg.answer(text, reply_markup=kb, disable_web_page_preview=True)
    new_id = sent.message_id if isinstance(sent, Message) else None
    if old and old != new_id and isinstance(msg, Message):
        await drop_kb_by_id(msg.bot, msg.chat.id, old)
    if new_id is not None:
        await state.update_data(ui_msg=new_id)
    return sent


# =====================================================================
#  Klaviaturalar
# =====================================================================

A_NEW = "🆕 Yangi buyurtmalar"
A_ACTIVE = "🚚 Faol buyurtmalar"
A_FIND = "🔎 Buyurtmani topish"
A_STATS = "📊 Statistika"
A_BROADCAST = "📢 Xabar yuborish"
A_CUSTOMER = "👤 Mijoz rejimi"
A_PANEL = "🛠 Admin panel"
A_BACKUP = "🗄 Baza nusxasi"
A_CANCEL = "❌ Bekor qilish"
PANEL_BTNS = {A_NEW, A_ACTIVE, A_FIND, A_STATS, A_BROADCAST, A_CUSTOMER, A_PANEL, A_BACKUP}


def admin_panel_kb() -> ReplyKeyboardMarkup:
    b = KeyboardButton
    return ReplyKeyboardMarkup(keyboard=[
        [b(text=A_NEW), b(text=A_ACTIVE)],
        [b(text=A_FIND), b(text=A_STATS)],
        [b(text=A_BROADCAST), b(text=A_BACKUP)],
        [b(text=A_CUSTOMER)],
    ], resize_keyboard=True)


def admin_cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=A_CANCEL)]], resize_keyboard=True)


def main_kb(lang: str, user_id: int = 0) -> ReplyKeyboardMarkup:
    b = lambda k: KeyboardButton(text=t(lang, k))
    rows = [
        [b("btn_order"), b("btn_repeat")],
        [b("btn_products"), b("btn_delivery")],
        [b("btn_my_orders"), b("btn_contacts")],
        [b("btn_lang")],
    ]
    if user_id in ADMIN_IDS:
        rows.append([KeyboardButton(text=A_PANEL)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def step_kb(lang: str, *extra: KeyboardButton, back: bool = True) -> ReplyKeyboardMarkup:
    rows = [[e] for e in extra]
    nav = [KeyboardButton(text=t(lang, "btn_back"))] if back else []
    nav.append(KeyboardButton(text=t(lang, "btn_cancel")))
    rows.append(nav)
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def lang_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="lang:uz"),
        InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru"),
    ]])


def products_kb(lang: str, cart: List[dict]) -> InlineKeyboardMarkup:
    rows = []
    for p in CATALOG["products"]:
        label = pname(p, lang) + (f" · {fmt_price(p['price'], lang)}" if p.get("price") else "")
        rows.append([InlineKeyboardButton(text=label, callback_data=f"prod:{p['id']}")])
    if cart:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_to_cart"), callback_data="cart:show")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def qty_kb(p: dict, lang: str) -> InlineKeyboardMarkup:
    m, mx = qmin(p), qmax(p)
    base = [1, 2, 3, 4, 5, 10] if m <= 1 else [m, m * 2, m * 3, m * 4, m * 5, m * 10]
    nums = [n for n in sorted(set(base)) if n <= mx][:6]
    rows = [[InlineKeyboardButton(text=str(n), callback_data=f"qty:{p['id']}:{n}") for n in nums[i:i + 3]]
            for i in range(0, len(nums), 3)]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="qtyback")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def cart_kb(cart: List[dict], lang: str) -> InlineKeyboardMarkup:
    rows = []
    for it in cart:
        p = PRODUCTS[it["id"]]
        rows.append([
            InlineKeyboardButton(text="➖", callback_data=f"cart:dec:{it['id']}"),
            InlineKeyboardButton(text=f"✏️ {short(p, lang)} × {it['qty']}", callback_data=f"cart:edit:{it['id']}"),
            InlineKeyboardButton(text="➕", callback_data=f"cart:inc:{it['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"cart:del:{it['id']}"),
        ])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_add_more"), callback_data="more:add")])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_checkout"), callback_data="more:checkout")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bottles_kb(order: dict) -> InlineKeyboardMarkup:
    given = int(order.get("bottles_given") or 0)
    top = min(max(given + 3, 5), 20)
    nums = list(range(0, top + 1))
    rows = [[InlineKeyboardButton(text=(f"✅ {n}" if n == given else str(n)), callback_data=f"btl:{order['id']}:{n}")
             for n in nums[i:i + 6]] for i in range(0, len(nums), 6)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def order_admin_kb(order: dict) -> Optional[InlineKeyboardMarkup]:
    oid, st = order["id"], order["status"]
    if st == "done" and int(order.get("bottles_given") or 0) > 0:
        if order.get("bottles_returned") is None:
            return bottles_kb(order)
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="♻️ Idishni tuzatish", callback_data=f"btlfix:{oid}")]])
    if st in FINAL:
        return None
    btn = lambda s, label: InlineKeyboardButton(text=label, callback_data=f"st:{oid}:{s}")
    rows = []
    if st == "new":
        rows.append([btn("accepted", "👍 Qabul qilish"), btn("delivering", "🚚 Yo'lga chiqdi")])
    elif st == "accepted":
        rows.append([btn("delivering", "🚚 Yo'lga chiqdi")])
    rows.append([btn("done", "✅ Yetkazildi"), btn("cancelled", "❌ Bekor qilish")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def cancel_confirm_kb(oid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Ha, bekor qilinsin", callback_data=f"stc:{oid}"),
        InlineKeyboardButton(text="↩️ Yo'q", callback_data=f"stv:{oid}"),
    ]])


# =====================================================================
#  Buyurtma kartochkasi (admin uchun)
# =====================================================================

def order_card(o: dict) -> str:
    lines = [f"<b>Buyurtma #{o['id']}</b> · {t('uz', 'status_' + o['status'])}",
             f"🕒 {esc((o.get('created_at') or '')[:16])}", ""]
    for it in o["items"]:
        price = it.get("price") or 0
        sub = f" = {fmt_price(price * it['qty'])}" if price else ""
        lines.append(f"• {esc(it['name'])} × {it['qty']}{sub}")
    if o.get("discount"):
        lines.append(f"🎁 Bonus: {o.get('bonus_free') or 0} ta bepul (−{fmt_price(o['discount'])})")
    if o.get("total") or o.get("discount"):
        lines.append(f"<b>Jami: {fmt_price(o['total'])}</b>")
    if (o.get("payment") or "cash") == "card":
        lines.append("💳 Karta (Click/Payme): " + ("<b>to'langan ✅</b>" if o.get("paid") else "kutilmoqda ⏳"))
        if o.get("paid") and o["status"] == "cancelled":
            lines.append("⚠️ <b>Bekor qilingan, lekin to'langan: pulni qaytarish kerak!</b>")
    else:
        lines.append("💵 Naqd")
    if int(o.get("bottles_given") or 0) > 0:
        ret = o.get("bottles_returned")
        lines.append(f"♻️ Idish: beriladi {o['bottles_given']}"
                     + (f", qaytarildi {ret}" if ret is not None else "")
                     + f" · mijozda hozir: {o.get('user_bottles', 0)}")
        if o["status"] == "done" and ret is None:
            lines.append("❓ <b>Mijozdan nechta bo'sh idish olindi?</b> (✅ = berilgan soni)")
    lines.append("")
    lines.append(f"👤 {esc(o.get('name'))}")
    lines.append(f"📱 {esc(o.get('phone'))}")
    if o.get("lat") is not None:
        url = f"https://maps.google.com/?q={o['lat']},{o['lon']}"
        lines.append(f'📍 <a href="{url}">Xaritada ochish</a>' + (f" ({esc(o['address'])})" if o.get("address") else ""))
    else:
        lines.append(f"📍 {esc(o.get('address'))}")
    if o.get("comment"):
        lines.append(f"💬 {esc(o['comment'])}")
    link = f'<a href="tg://user?id={o["user_id"]}">{esc(o.get("user_full_name") or o["user_id"])}</a>'
    if o.get("user_username"):
        link += f" (@{esc(o['user_username'])})"
    lines.append(f"🔗 {link} · 🌐 {esc(o.get('lang') or '')}")
    if o.get("status_by"):
        lines.append(f"\n✏️ {esc(o['status_by'])}, {esc((o.get('updated_at') or '')[:16])}")
    return "\n".join(lines)


async def refresh_group_card(bot: Bot, o: dict, skip: Optional[Tuple[int, int]] = None):
    """Admin guruhidagi asl kartochkani ham yangilaydi."""
    if not o.get("admin_chat_id") or not o.get("admin_msg_id"):
        return
    if skip and (o["admin_chat_id"], o["admin_msg_id"]) == skip:
        return
    try:
        await bot.edit_message_text(order_card(o), chat_id=o["admin_chat_id"], message_id=o["admin_msg_id"],
                                    reply_markup=order_admin_kb(o), disable_web_page_preview=True)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            log.info("group card not updated: %s", e)


async def notify_admins(bot: Bot, text: str, kb=None) -> Optional[Message]:
    """ADMIN_CHAT_ID ga yuboradi, bo'lmasa har bir adminga shaxsan."""
    if ADMIN_CHAT_ID:
        try:
            return await bot.send_message(ADMIN_CHAT_ID, text, reply_markup=kb, disable_web_page_preview=True)
        except Exception:
            log.exception("ADMIN_CHAT_ID ga yuborilmadi, adminlarga shaxsan yuboriladi")
    first = None
    for aid in ADMIN_IDS:
        try:
            m = await bot.send_message(aid, text, reply_markup=kb, disable_web_page_preview=True)
            first = first or m
        except Exception:
            log.warning("Adminga yuborilmadi: %s", aid)
    return first


async def notify_customer(bot: Bot, o: dict):
    ulang = o.get("lang") or await lang_of(o["user_id"])
    text = t(ulang, "status_changed", id=o["id"], status=t(ulang, "status_" + o["status"]))
    if o["status"] == "cancelled":
        text += "\n\n" + "\n".join(f"📱 {esc(p)}" for p in CATALOG["contacts"]["phones"])
    try:
        await bot.send_message(o["user_id"], text)
    except TelegramForbiddenError:
        await db.mark_blocked(o["user_id"])
    except Exception:
        log.warning("Mijozga xabar yuborilmadi: %s", o["user_id"])


# =====================================================================
#  Routerlar
# =====================================================================

common = Router(name="common")      # hamma joyda (guruhda ham)
admin = Router(name="admin")        # faqat adminlar, shaxsiy chat
user = Router(name="user")          # mijozlar, shaxsiy chat
tail = Router(name="tail")          # eski tugmalar

admin.message.filter(F.chat.type == "private", IsAdmin())
admin.callback_query.filter(IsAdmin())
user.message.filter(F.chat.type == "private")
user.callback_query.filter(F.message.chat.type == "private")


# ---------- umumiy ----------

@common.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"Chat ID: <code>{message.chat.id}</code>\nSizning ID: <code>{message.from_user.id}</code>")


@common.callback_query(F.data.regexp(r"^st:\d+:\w+$"))
async def cb_status(cb: CallbackQuery, bot: Bot):
    if not can_manage(cb):
        await cb.answer("Ruxsat yo'q", show_alert=True)
        return
    _, oid, status = cb.data.split(":")
    oid = int(oid)
    o = await db.get_order(oid)
    if not o or status not in ALLOWED_FROM:
        await cb.answer("Buyurtma topilmadi", show_alert=True)
        return
    if status == "cancelled" and o["status"] not in FINAL:
        # tasodifan bosilmasligi uchun tasdiq so'raymiz
        await safe_edit(cb.message, order_card(o) + "\n\n❓ <b>Rostdan bekor qilinsinmi?</b>", cancel_confirm_kb(oid))
        await cb.answer()
        return
    await apply_status(cb, bot, o, status)


@common.callback_query(F.data.regexp(r"^stc:\d+$"))
async def cb_status_cancel_yes(cb: CallbackQuery, bot: Bot):
    if not can_manage(cb):
        await cb.answer("Ruxsat yo'q", show_alert=True)
        return
    o = await db.get_order(int(cb.data.split(":")[1]))
    if not o:
        await cb.answer("Buyurtma topilmadi", show_alert=True)
        return
    await apply_status(cb, bot, o, "cancelled")


@common.callback_query(F.data.regexp(r"^stv:\d+$"))
async def cb_status_cancel_no(cb: CallbackQuery):
    o = await db.get_order(int(cb.data.split(":")[1]))
    if o:
        await safe_edit(cb.message, order_card(o), order_admin_kb(o))
    await cb.answer()


async def apply_status(cb: CallbackQuery, bot: Bot, o: dict, status: str):
    who = cb.from_user.full_name + (f" (@{cb.from_user.username})" if cb.from_user.username else "")
    ok = await db.transition(o["id"], ALLOWED_FROM[status], status, who)
    fresh = await db.get_order(o["id"])
    if not fresh:
        await cb.answer("Buyurtma topilmadi", show_alert=True)
        return
    here = (cb.message.chat.id, cb.message.message_id) if isinstance(cb.message, Message) else None
    await safe_edit(cb.message, order_card(fresh), order_admin_kb(fresh))
    await refresh_group_card(bot, fresh, skip=here)
    if not ok:
        await cb.answer(f"Holat allaqachon o'zgargan: {t('uz', 'status_' + fresh['status'])}", show_alert=True)
        return
    await notify_customer(bot, fresh)
    await cb.answer("✅ " + t("uz", "status_" + status))


@common.callback_query(F.data.regexp(r"^btlfix:\d+$"))
async def cb_bottles_fix(cb: CallbackQuery):
    if not can_manage(cb):
        await cb.answer("Ruxsat yo'q", show_alert=True)
        return
    o = await db.get_order(int(cb.data.split(":")[1]))
    if not o or o["status"] != "done":
        await cb.answer("Buyurtma topilmadi", show_alert=True)
        return
    await safe_edit(cb.message, order_card(o) + "\n\n✏️ <b>To'g'ri sonni tanlang:</b>", bottles_kb(o))
    await cb.answer()


@common.callback_query(F.data.regexp(r"^btl:\d+:\d+$"))
async def cb_bottles(cb: CallbackQuery, bot: Bot):
    if not can_manage(cb):
        await cb.answer("Ruxsat yo'q", show_alert=True)
        return
    _, oid, n = cb.data.split(":")
    oid, n = int(oid), int(n)
    before = await db.get_order(oid)
    if not before or before["status"] != "done":
        await cb.answer("Buyurtma yetkazilgan holatda emas", show_alert=True)
        return
    first_time = before.get("bottles_returned") is None
    balance = await db.set_bottles_returned(oid, n)
    if balance is None:
        await cb.answer("Saqlanmadi", show_alert=True)
        return
    fresh = await db.get_order(oid)
    here = (cb.message.chat.id, cb.message.message_id) if isinstance(cb.message, Message) else None
    await safe_edit(cb.message, order_card(fresh), order_admin_kb(fresh))
    await refresh_group_card(bot, fresh, skip=here)
    await cb.answer(f"♻️ Saqlandi. Mijozda: {balance} ta idish")
    if first_time and balance > 0:
        ulang = fresh.get("lang") or await lang_of(fresh["user_id"])
        try:
            await bot.send_message(fresh["user_id"], t(ulang, "bottles_balance", n=balance))
        except Exception:
            pass


# ---------- admin panel ----------

async def show_admin_panel(message: Message, state: FSMContext, text: str = "🛠 <b>Admin panel</b>"):
    await drop_ui(state, message)
    await state.clear()
    s = await db.stats()
    await message.answer(f"{text}\n\n🆕 Yangi: <b>{s['new']}</b>   🚚 Faol: <b>{s['active']}</b>\n"
                         f"📅 Bugun: {s['today']} ta, {fmt_price(s['today_sum'])}",
                         reply_markup=admin_panel_kb())


@admin.message(CommandStart())
@admin.message(Command("admin"))
@admin.message(F.text == A_PANEL)
@admin.message(F.text == A_CANCEL, StateFilter(Admin.find, Admin.broadcast, Admin.broadcast_confirm))
async def admin_start(message: Message, state: FSMContext):
    await show_admin_panel(message, state)


@admin.message(F.text == A_CUSTOMER)
async def admin_customer_mode(message: Message, state: FSMContext):
    await state.clear()
    lang = await db.get_lang(message.from_user.id)
    if not lang:
        await db.set_lang(message.from_user.id, "uz", message.from_user.full_name, message.from_user.username)
        lang = "uz"
    await message.answer("👤 Mijoz rejimi. Bot mijozlarga qanday ko'rinsa, sizga ham shunday ko'rinadi.\n"
                         f"Admin panelga qaytish: «{A_PANEL}» tugmasi yoki /admin",
                         reply_markup=main_kb(lang, message.from_user.id))


async def send_order_list(message: Message, statuses: List[str], title: str):
    total = await db.count_orders(statuses)
    if not total:
        await message.answer(f"{title}: hozircha yo'q ✅")
        return
    orders = await db.list_orders(statuses, LIST_LIMIT)
    extra = f" (oxirgi {LIST_LIMIT} tasi ko'rsatildi)" if total > LIST_LIMIT else ""
    await message.answer(f"{title}: <b>{total}</b> ta{extra}")
    for o in reversed(orders):  # eskisi tepada, yangisi pastda
        await message.answer(order_card(o), reply_markup=order_admin_kb(o), disable_web_page_preview=True)
        await asyncio.sleep(0.05)


@admin.message(F.text == A_NEW)
async def admin_new(message: Message, state: FSMContext):
    await state.clear()
    await send_order_list(message, ["new"], "🆕 Yangi buyurtmalar")


@admin.message(F.text == A_ACTIVE)
async def admin_active(message: Message, state: FSMContext):
    await state.clear()
    await send_order_list(message, ["accepted", "delivering"], "🚚 Faol buyurtmalar")


@admin.message(F.text == A_STATS)
async def admin_stats(message: Message, state: FSMContext):
    await state.clear()
    s = await db.stats()
    await message.answer(
        "📊 <b>Statistika</b>\n\n"
        f"📅 Bugun: {s['today']} ta buyurtma, {fmt_price(s['today_sum'])}\n"
        f"🗓 Shu oy: {fmt_price(s['month_sum'])}\n\n"
        f"🆕 Yangi: {s['new']}\n🚚 Faol: {s['active']}\n✅ Yetkazilgan: {s['done']}\n"
        f"❌ Bekor qilingan: {s['cancelled']}\n📦 Jami buyurtmalar: {s['orders']}\n\n"
        f"♻️ Mijozlardagi bo'sh idishlar: {s['bottles_out']}\n"
        f"💳 Karta orqali to'langan: {fmt_price(s['paid_card'])}\n\n"
        f"👥 Foydalanuvchilar: {s['users']} (botni bloklaganlar: {s['blocked']})\n"
        "<i>Summalarga bekor qilinganlar kirmaydi.</i>")


@admin.message(F.text == A_FIND)
async def admin_find(message: Message, state: FSMContext):
    await state.set_state(Admin.find)
    await message.answer("Buyurtma raqamini yozing (masalan: 12):", reply_markup=admin_cancel_kb())


@admin.message(Admin.find, ~F.text.in_(PANEL_BTNS))
async def admin_find_do(message: Message, state: FSMContext):
    s = (message.text or "").strip().lstrip("#")
    if not s.isdigit():
        await message.answer("❗️ Faqat raqam yozing, masalan: 12")
        return
    o = await db.get_order(int(s))
    if not o:
        await message.answer(f"#{s} raqamli buyurtma topilmadi. Boshqa raqam yozing yoki «{A_CANCEL}».")
        return
    await state.clear()
    await message.answer(order_card(o), reply_markup=order_admin_kb(o), disable_web_page_preview=True)
    await message.answer("👆", reply_markup=admin_panel_kb())


def make_backup() -> Path:
    """Bot ishlab turganda ham xavfsiz nusxa oladi. 7 kundan eskilarini o'chiradi (disk kichik hostinglar uchun)."""
    import sqlite3
    import time
    bk = BASE_DIR / "backups"
    bk.mkdir(exist_ok=True)
    path = bk / f"zamzam-{datetime.now(TASHKENT):%Y-%m-%d_%H%M}.db"
    src, dst = sqlite3.connect(db.DB_PATH), sqlite3.connect(str(path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for f in bk.glob("zamzam-*.db"):
        if time.time() - f.stat().st_mtime > 7 * 86400:
            f.unlink()
    return path


async def send_backup(bot: Bot, chat_id: int, caption: str):
    path = await asyncio.get_running_loop().run_in_executor(None, make_backup)
    await bot.send_document(chat_id, FSInputFile(str(path)), caption=caption, disable_notification=True)


async def daily_backup_loop(bot: Bot):
    """Har kuni 03:00 (Toshkent) da bazani birinchi adminga Telegram orqali yuboradi."""
    while True:
        now = datetime.now(TASHKENT)
        nxt = now.replace(hour=3, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        await asyncio.sleep((nxt - now).total_seconds())
        if not ADMIN_IDS:
            continue
        try:
            await send_backup(bot, sorted(ADMIN_IDS)[0], f"🗄 Kunlik zaxira nusxa {nxt:%Y-%m-%d}")
        except Exception:
            log.exception("Kunlik zaxira nusxa yuborilmadi")


@admin.message(F.text == A_BACKUP)
@admin.message(Command("backup"))
async def admin_backup(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    try:
        await send_backup(bot, message.chat.id, "🗄 Baza nusxasi. Shu faylni saqlab qo'ying.")
    except Exception:
        log.exception("backup failed")
        await message.answer("❌ Nusxa olinmadi, bot.log ni tekshiring.")


BROADCAST_RUNNING = False


@admin.message(F.text == A_BROADCAST)
async def admin_broadcast(message: Message, state: FSMContext):
    if BROADCAST_RUNNING:
        await message.answer("⏳ Oldingi xabar hali yuborilmoqda. Tugashini kuting.")
        return
    await state.set_state(Admin.broadcast)
    n = len(await db.active_user_ids())
    await message.answer(f"📢 Hamma foydalanuvchilarga ({n} ta) yuboriladigan xabarni yuboring.\n"
                         "Matn, rasm, video, ovozli xabar bo'lishi mumkin. Avval ko'rib chiqasiz, keyin tasdiqlaysiz.",
                         reply_markup=admin_cancel_kb())


@admin.message(Admin.broadcast, ~F.text.in_(PANEL_BTNS))
async def admin_broadcast_preview(message: Message, state: FSMContext):
    await state.update_data(bc_chat=message.chat.id, bc_msg=message.message_id)
    await state.set_state(Admin.broadcast_confirm)
    await message.answer("👆 Shu xabar hammaga yuborilsinmi?", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yuborish", callback_data="bc:yes"),
        InlineKeyboardButton(text="❌ Bekor", callback_data="bc:no"),
    ]]))


@admin.callback_query(Admin.broadcast_confirm, F.data.in_({"bc:yes", "bc:no"}))
async def admin_broadcast_go(cb: CallbackQuery, state: FSMContext, bot: Bot):
    global BROADCAST_RUNNING
    data = await state.get_data()
    await state.clear()
    await drop_kb(cb.message)
    if cb.data == "bc:no":
        await cb.message.answer("Bekor qilindi.", reply_markup=admin_panel_kb())
        await cb.answer()
        return
    if BROADCAST_RUNNING:
        await cb.answer("Oldingi xabar hali yuborilmoqda", show_alert=True)
        return
    BROADCAST_RUNNING = True
    await cb.message.answer("⏳ Yuborish boshlandi. Tugagach xabar beraman.", reply_markup=admin_panel_kb())
    await cb.answer()
    asyncio.create_task(run_broadcast(bot, cb.from_user.id, data["bc_chat"], data["bc_msg"]))


async def run_broadcast(bot: Bot, admin_id: int, src_chat: int, src_msg: int):
    global BROADCAST_RUNNING
    ok = blocked = failed = 0
    try:
        for uid in await db.active_user_ids():
            for attempt in range(2):
                try:
                    await bot.copy_message(uid, src_chat, src_msg)
                    ok += 1
                    break
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after + 1)
                except TelegramForbiddenError:
                    await db.mark_blocked(uid)
                    blocked += 1
                    break
                except Exception:
                    failed += 1
                    break
            await asyncio.sleep(0.05)  # ~20 xabar/soniya
    finally:
        BROADCAST_RUNNING = False
    try:
        await bot.send_message(admin_id, f"📢 Yuborish tugadi.\n✅ Yetkazildi: {ok}\n🚫 Botni bloklagan: {blocked}\n"
                                         f"⚠️ Xato: {failed}")
    except Exception:
        pass


@admin.message(Admin.broadcast_confirm, ~F.text.in_(PANEL_BTNS))
async def admin_broadcast_wait(message: Message):
    await message.answer("Yuqoridagi «✅ Yuborish» yoki «❌ Bekor» tugmasini bosing 👆")


# ---------- mijoz: start, til, menyu ----------

@user.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await drop_ui(state, message)
    await state.clear()
    lang = await db.get_lang(message.from_user.id)
    if not lang:
        await message.answer(t("uz", "choose_lang"), reply_markup=lang_kb())
        return
    await message.answer(t(lang, "welcome", name=esc(message.from_user.first_name)),
                         reply_markup=main_kb(lang, message.from_user.id))


@user.callback_query(F.data.in_({"lang:uz", "lang:ru"}))
async def cb_lang(cb: CallbackQuery, state: FSMContext):
    lang = cb.data.split(":")[1]
    u = cb.from_user
    await db.set_lang(u.id, lang, u.full_name, u.username)
    await drop_ui(state, cb.message)
    await state.clear()
    if isinstance(cb.message, Message):
        try:
            await cb.message.delete()
        except TelegramBadRequest:
            pass
    await cb.bot.send_message(u.id, t(lang, "welcome", name=esc(u.first_name)), reply_markup=main_kb(lang, u.id))
    await cb.answer()


@user.message(F.text.in_(all_variants("btn_lang")))
async def change_lang(message: Message, state: FSMContext):
    await drop_ui(state, message)
    await state.clear()
    await message.answer(t("uz", "choose_lang"), reply_markup=lang_kb())


@user.message(F.text.in_(all_variants("btn_cancel")))
async def cancel(message: Message, state: FSMContext):
    lang = await lang_of(message.from_user.id)
    had = await state.get_state()
    await drop_ui(state, message)
    await state.clear()
    await message.answer(t(lang, "cancelled" if had else "menu"), reply_markup=main_kb(lang, message.from_user.id))


@user.message(F.text.in_(all_variants("btn_products")))
async def products(message: Message, state: FSMContext):
    await drop_ui(state, message)
    await state.clear()
    lang = await lang_of(message.from_user.id)
    lines = [t(lang, "products_title")]
    for p in CATALOG["products"]:
        price = fmt_price(p["price"], lang) if p.get("price") else t(lang, "price_unknown")
        lines.append(f"• {esc(pname(p, lang))} — {price}\n   {t(lang, 'min_qty', n=qmin(p))}")
    await message.answer("\n".join(lines), reply_markup=main_kb(lang, message.from_user.id))


@user.message(F.text.in_(all_variants("btn_delivery")))
async def delivery(message: Message, state: FSMContext):
    await drop_ui(state, message)
    await state.clear()
    lang = await lang_of(message.from_user.id)
    await message.answer(CATALOG.get(f"delivery_{lang}") or CATALOG["delivery_uz"],
                         reply_markup=main_kb(lang, message.from_user.id))


@user.message(F.text.in_(all_variants("btn_contacts")))
async def contacts(message: Message, state: FSMContext):
    await drop_ui(state, message)
    await state.clear()
    lang = await lang_of(message.from_user.id)
    c = CATALOG["contacts"]
    phones = "\n".join(f"📱 {esc(p)}" for p in c["phones"])
    await message.answer(t(lang, "contacts", phones=phones, instagram=esc(c["instagram"])),
                         disable_web_page_preview=True, reply_markup=main_kb(lang, message.from_user.id))


def items_short(items: List[dict], lang: str) -> str:
    return ", ".join(
        f"{esc(short(PRODUCTS[i['id']], lang) if i.get('id') in PRODUCTS else i['name'])} × {i['qty']}"
        for i in items)


async def my_orders_view(user_id: int, lang: str) -> Tuple[str, Optional[InlineKeyboardMarkup]]:
    orders = await db.user_orders(user_id)
    u = await db.get_user(user_id) or {}
    out, rows = [t(lang, "my_orders_title")], []
    for o in orders:
        total = f" · {fmt_price(o['total'], lang)}" if o.get("total") else ""
        pay = ""
        if (o.get("payment") or "cash") == "card":
            pay = f" · {t(lang, 'pay_card')}: {t(lang, 'paid_yes' if o.get('paid') else 'paid_no')}"
        out.append(f"<b>#{o['id']}</b> · {(o.get('created_at') or '')[:16]} · {t(lang, 'status_' + o['status'])}\n"
                   f"{items_short(o['items'], lang)}{total}{pay}\n")
        if o["status"] not in FINAL and o.get("payment") == "card" and not o.get("paid") and PAYMENT_TOKEN:
            rows.append([InlineKeyboardButton(text=t(lang, "btn_pay_order", id=o["id"]), callback_data=f"upay:{o['id']}")])
        if o["status"] == "new" and not o.get("paid"):
            rows.append([InlineKeyboardButton(text=t(lang, "btn_user_cancel", id=o["id"]),
                                              callback_data=f"ucancel:{o['id']}")])
    if int(u.get("bottles") or 0) > 0:
        out.append(t(lang, "bottles_balance", n=u["bottles"]))
    prog = bonus_progress(await compute_bonus(user_id, []), lang)
    if prog:
        out.append(prog)
    if orders:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_repeat_order"), callback_data="repeat:last")])
    if REMINDER_DAYS > 0:
        if u.get("remind_off"):
            rows.append([InlineKeyboardButton(text=t(lang, "btn_remind_on"), callback_data="remind:on")])
        else:
            rows.append([InlineKeyboardButton(text=t(lang, "btn_remind_off"), callback_data="remind:off")])
    return "\n".join(out), (InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)


@user.message(F.text.in_(all_variants("btn_my_orders")))
async def my_orders(message: Message, state: FSMContext):
    await drop_ui(state, message)
    await state.clear()
    lang = await lang_of(message.from_user.id)
    if not await db.user_orders(message.from_user.id, 1):
        await message.answer(t(lang, "no_orders"), reply_markup=main_kb(lang, message.from_user.id))
        return
    text, kb = await my_orders_view(message.from_user.id, lang)
    await message.answer(text, reply_markup=kb)


@user.callback_query(F.data.regexp(r"^ucancel:\d+$"))
async def user_cancel_order(cb: CallbackQuery, bot: Bot):
    lang = await lang_of(cb.from_user.id)
    oid = int(cb.data.split(":")[1])
    o = await db.get_order(oid)
    if not o or o["user_id"] != cb.from_user.id:
        await cb.answer(t(lang, "stale"), show_alert=True)
        return
    if o.get("paid"):
        await cb.answer(t(lang, "user_cancel_paid", id=oid), show_alert=True)
        return
    ok = await db.transition(oid, ["new"], "cancelled", "mijozning o'zi")
    text, kb = await my_orders_view(cb.from_user.id, lang)
    await safe_edit(cb.message, text, kb)
    if not ok:
        key = "user_cancel_already" if o["status"] == "cancelled" else "user_cancel_late"
        await cb.answer(t(lang, key, id=oid), show_alert=True)
        return
    await cb.answer(t(lang, "user_cancel_ok", id=oid), show_alert=True)
    fresh = await db.get_order(oid)
    await refresh_group_card(bot, fresh)
    await notify_admins(bot, f"❌ Mijoz <b>#{oid}</b> buyurtmani o'zi bekor qildi.")


# ---------- mijoz: buyurtma jarayoni ----------

async def show_products(state: FSMContext, msg, lang: str, edit: bool = False):
    data = await state.get_data()
    cart, _ = clean_cart(data.get("cart", []))
    await state.update_data(cart=cart, lang=lang)
    await state.set_state(Order.product)
    kb = products_kb(lang, cart)
    await show_ui(state, msg, t(lang, "choose_product"), kb, edit=edit)


async def show_cart(state: FSMContext, msg, lang: str, edit: bool = False, note: str = "",
                    user_id: Optional[int] = None):
    data = await state.get_data()
    cart, _ = clean_cart(data.get("cart", []))
    if not cart:
        await show_products(state, msg, lang, edit=edit)
        return
    await state.update_data(cart=cart, lang=lang)
    await state.set_state(Order.more)
    uid = user_id or (msg.chat.id if isinstance(msg, Message) else 0)
    bonus = await compute_bonus(uid, cart)
    text, _ = cart_text(cart, lang, bonus)
    prog = bonus_progress(bonus, lang)
    body = ((note + "\n\n" if note else "") + t(lang, "add_more", cart=text) + (f"\n\n{prog}" if prog else "")
            + "\n\n<i>" + t(lang, "cart_hint") + "</i>")
    await show_ui(state, msg, body, cart_kb(cart, lang), edit=edit)


@user.message(F.text.in_(all_variants("btn_order")))
async def order_start(message: Message, state: FSMContext):
    lang = await lang_of(message.from_user.id)
    await drop_ui(state, message)
    await state.clear()
    await state.update_data(cart=[], lang=lang)
    await message.answer(t(lang, "order_step_header"), reply_markup=step_kb(lang, back=False))
    await show_products(state, message, lang)


@user.message(F.text.in_(all_variants("btn_repeat")))
async def repeat_msg(message: Message, state: FSMContext):
    await start_repeat(message, state, message.from_user.id, message.from_user.first_name or "")


@user.callback_query(F.data.startswith("prod:"))
async def order_product(cb: CallbackQuery, state: FSMContext):
    data, lang = await ctx(state, cb.from_user.id)
    pid = cb.data.split(":", 1)[1]
    p = PRODUCTS.get(pid)
    if not p:
        await cb.answer(t(lang, "stale"), show_alert=True)
        await show_products(state, cb.message, lang, edit=True)
        return
    cart, _ = clean_cart(data.get("cart", []))
    await state.update_data(cart=cart, lang=lang, current=pid)
    await state.set_state(Order.qty)
    await show_ui(state, cb.message,
                  t(lang, "ask_qty", product=esc(pname(p, lang)), min=qmin(p), max=qmax(p))
                  + "\n" + t(lang, "min_qty", n=qmin(p)),
                  qty_kb(p, lang), edit=True)
    await cb.answer()


@user.callback_query(F.data == "qtyback")
async def order_qty_back(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    await show_products(state, cb.message, lang, edit=True)
    await cb.answer()


@user.callback_query(F.data == "cart:show")
async def order_to_cart(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    await show_cart(state, cb.message, lang, edit=True, user_id=cb.from_user.id)
    await cb.answer()


async def add_to_cart(state: FSMContext, pid: str, qty: int, msg, lang: str, edit: bool,
                      user_id: Optional[int] = None):
    data = await state.get_data()
    cart, _ = clean_cart(data.get("cart", []))
    for it in cart:
        if it["id"] == pid:
            it["qty"] = min(it["qty"] + qty, qmax(PRODUCTS[pid]))
            break
    else:
        cart.append({"id": pid, "qty": qty})
    await state.update_data(cart=cart, current=None)
    await show_cart(state, msg, lang, edit=edit, user_id=user_id)


def in_cart(data: dict, pid: str) -> int:
    return next((i["qty"] for i in data.get("cart", []) if i.get("id") == pid), 0)


@user.callback_query(F.data.regexp(r"^qty:\w+:\d+$"))
async def order_qty_cb(cb: CallbackQuery, state: FSMContext):
    data, lang = await ctx(state, cb.from_user.id)
    _, pid, num = cb.data.split(":")  # mahsulot tugmaning o'zida: eski xabardan bosilsa ham to'g'ri
    if pid not in PRODUCTS:
        await cb.answer(t(lang, "stale"), show_alert=True)
        await show_products(state, cb.message, lang, edit=True)
        return
    p = PRODUCTS[pid]
    n, err = parse_qty(num, p, lang, already=in_cart(data, pid))
    if err:
        await cb.answer(re.sub(r"<[^>]+>", "", err), show_alert=True)
        return
    await add_to_cart(state, pid, n, cb.message, lang, edit=True, user_id=cb.from_user.id)
    await cb.answer()


@user.callback_query(F.data.regexp(r"^qty:\d+$"))
async def order_qty_legacy_cb(cb: CallbackQuery, state: FSMContext):
    """Eski xabarlardagi qty:<son> tugmalari uchun moslik."""
    data, lang = await ctx(state, cb.from_user.id)
    pid = data.get("current")
    if pid not in PRODUCTS:
        await show_products(state, cb.message, lang, edit=True)
        await cb.answer()
        return
    p = PRODUCTS[pid]
    n, err = parse_qty(cb.data.split(":")[1], p, lang, already=in_cart(data, pid))
    if err:
        await cb.answer(re.sub(r"<[^>]+>", "", err), show_alert=True)
        return
    await add_to_cart(state, pid, n, cb.message, lang, edit=True, user_id=cb.from_user.id)
    await cb.answer()


@user.message(Order.qty, F.text, ~F.text.in_(all_variants("btn_back")))
async def order_qty_text(message: Message, state: FSMContext):
    data, lang = await ctx(state, message.from_user.id)
    pid = data.get("current")
    if pid not in PRODUCTS:
        await show_products(state, message, lang)
        return
    n, err = parse_qty(message.text, PRODUCTS[pid], lang, already=in_cart(data, pid))
    if err:
        await message.answer(err)
        return
    await add_to_cart(state, pid, n, message, lang, edit=False, user_id=message.from_user.id)


@user.callback_query(F.data.regexp(r"^cart:(dec|inc|del|edit):\w+$"))
async def order_cart_edit(cb: CallbackQuery, state: FSMContext):
    data, lang = await ctx(state, cb.from_user.id)
    _, action, pid = cb.data.split(":")
    cart, _ = clean_cart(data.get("cart", []))
    item = next((i for i in cart if i["id"] == pid), None)
    if not item:
        await cb.answer()
        await show_cart(state, cb.message, lang, edit=True, user_id=cb.from_user.id)
        return
    p = PRODUCTS[pid]
    if action == "edit":
        await state.update_data(current=pid)
        await state.set_state(Order.edit_qty)
        await show_ui(state, cb.message,
                      t(lang, "ask_edit_qty", product=esc(pname(p, lang)), min=qmin(p), max=qmax(p), qty=item["qty"]),
                      InlineKeyboardMarkup(inline_keyboard=[[
                          InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="editback")]]),
                      edit=True)
        await cb.answer()
        return
    if action == "inc":
        if item["qty"] >= qmax(p):
            await cb.answer(t(lang, "max_qty_alert", n=qmax(p)), show_alert=True)
            return
        item["qty"] += 1
    elif action == "dec":
        if item["qty"] - 1 < qmin(p):
            await cb.answer(t(lang, "min_qty_alert", n=qmin(p)), show_alert=True)
            return
        item["qty"] -= 1
    elif action == "del":
        cart.remove(item)
    await state.update_data(cart=cart)
    await show_cart(state, cb.message, lang, edit=True, user_id=cb.from_user.id)
    await cb.answer()


@user.callback_query(F.data == "editback")
async def order_edit_back(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    await show_cart(state, cb.message, lang, edit=True, user_id=cb.from_user.id)
    await cb.answer()


@user.message(Order.edit_qty, F.text, ~F.text.in_(all_variants("btn_back")))
async def order_edit_qty_text(message: Message, state: FSMContext):
    data, lang = await ctx(state, message.from_user.id)
    pid = data.get("current")
    cart, _ = clean_cart(data.get("cart", []))
    item = next((i for i in cart if i["id"] == pid), None)
    if not item:
        await show_cart(state, message, lang, user_id=message.from_user.id)
        return
    n, err = parse_qty(message.text, PRODUCTS[pid], lang)  # bu yerda son almashtiriladi, qo'shilmaydi
    if err:
        await message.answer(err)
        return
    item["qty"] = n
    await state.update_data(cart=cart, current=None)
    await show_cart(state, message, lang, user_id=message.from_user.id)


@user.callback_query(F.data == "more:add")
async def order_more(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    await show_products(state, cb.message, lang, edit=True)
    await cb.answer()


# --- kontakt ma'lumotlari bosqichlari ---

async def ask_name(msg: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.set_state(Order.name)
    extra = [KeyboardButton(text=data["prev_name"])] if data.get("prev_name") else []
    await msg.answer(t(lang, "ask_name"), reply_markup=step_kb(lang, *extra))


async def ask_phone(msg: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.set_state(Order.phone)
    extra = [KeyboardButton(text=t(lang, "btn_send_phone"), request_contact=True)]
    if data.get("prev_phone"):
        extra.append(KeyboardButton(text=data["prev_phone"]))
    await msg.answer(t(lang, "ask_phone"), reply_markup=step_kb(lang, *extra))


async def ask_address(msg: Message, state: FSMContext, lang: str):
    data = await state.get_data()
    await state.set_state(Order.address)
    extra = [KeyboardButton(text=t(lang, "btn_send_location"), request_location=True)]
    if data.get("prev_address"):
        extra.append(KeyboardButton(text=data["prev_address"]))
    elif data.get("prev_lat") is not None and data.get("prev_lon") is not None:
        extra.append(KeyboardButton(text=t(lang, "btn_prev_location")))
    await msg.answer(t(lang, "ask_address"), reply_markup=step_kb(lang, *extra))


async def ask_comment(msg: Message, state: FSMContext, lang: str):
    await state.set_state(Order.comment)
    await msg.answer(t(lang, "ask_comment"), reply_markup=step_kb(lang, KeyboardButton(text=t(lang, "btn_skip"))))


async def show_confirm(msg: Message, state: FSMContext, lang: str, user_id: Optional[int] = None):
    data = await state.get_data()
    cart, changed = clean_cart(data.get("cart", []))
    uid = user_id or (msg.chat.id if isinstance(msg, Message) else 0)
    if not cart or changed:
        await state.update_data(cart=cart)
        await msg.answer(t(lang, "cart_changed"), reply_markup=step_kb(lang, back=False))
        await show_cart(state, msg, lang, user_id=uid)
        return
    await state.set_state(Order.confirm)
    bonus = await compute_bonus(uid, cart)
    text, total = cart_text(cart, lang, bonus)
    if PAYMENT_TOKEN and total > 0:
        pay_rows = [[InlineKeyboardButton(text=t(lang, "btn_pay_cash"), callback_data="confirm:yes")],
                    [InlineKeyboardButton(text=t(lang, "btn_pay_card"), callback_data="confirm:card")]]
    else:
        pay_rows = [[InlineKeyboardButton(text=t(lang, "btn_confirm"), callback_data="confirm:yes")]]
    kb = InlineKeyboardMarkup(inline_keyboard=pay_rows + [
        [InlineKeyboardButton(text=t(lang, "btn_edit_cart"), callback_data="confirm:cart")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="confirm:back"),
         InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data="confirm:no")],
    ])
    await drop_ui(state, msg)
    await msg.answer(t(lang, "confirm_step_header"), reply_markup=step_kb(lang))
    await show_ui(
        state, msg,
        t(lang, "confirm", cart=text, name=esc(data.get("name")), phone=esc(data.get("phone")),
          address=esc(data.get("address") or t(lang, "location_sent")),
          comment=esc(data.get("comment") or t(lang, "no_comment"))),
        kb, edit=False,
    )


@user.callback_query(F.data == "more:checkout")
async def order_checkout(cb: CallbackQuery, state: FSMContext):
    data, lang = await ctx(state, cb.from_user.id)
    cart, _ = clean_cart(data.get("cart", []))
    if not cart:
        await cb.answer(t(lang, "cart_empty"), show_alert=True)
        await show_products(state, cb.message, lang, edit=True)
        return
    if data.get("editing_from_confirm") and data.get("name") and data.get("phone") \
            and (data.get("address") or data.get("lat") is not None):
        await state.update_data(editing_from_confirm=False)
        await drop_kb(cb.message)
        await cb.answer()
        await show_confirm(cb.message, state, lang, user_id=cb.from_user.id)
        return
    # oldingi buyurtmadagi ma'lumotlarni tugma sifatida taklif qilamiz
    last = await db.last_order(cb.from_user.id)
    await state.update_data(
        editing_from_confirm=False,
        prev_name=(last or {}).get("name") or (cb.from_user.first_name or "")[:60] or None,
        prev_phone=(last or {}).get("phone"),
        prev_address=(last or {}).get("address") if last and last.get("lat") is None else None,
        prev_lat=(last or {}).get("lat"),
        prev_lon=(last or {}).get("lon"),
    )
    await drop_kb(cb.message)
    await state.update_data(ui_msg=None)
    await cb.answer()
    await ask_name(cb.message, state, lang)


STATE_PROMPTS = {
    Order.name.state: ask_name,
    Order.phone.state: ask_phone,
    Order.address.state: ask_address,
    Order.comment.state: ask_comment,
}
PREV_STEP = {
    Order.phone.state: ask_name,
    Order.address.state: ask_phone,
    Order.comment.state: ask_address,
    Order.confirm.state: ask_comment,
}


@user.message(F.text.in_(all_variants("btn_back")))
async def order_back(message: Message, state: FSMContext):
    data, lang = await ctx(state, message.from_user.id)
    st = await state.get_state()
    if st == Order.confirm.state:
        await drop_ui(state, message)
    if st in PREV_STEP:
        await PREV_STEP[st](message, state, lang)
    elif st == Order.name.state or (st in (Order.qty.state, Order.edit_qty.state, Order.more.state) and data.get("cart")):
        await message.answer(t(lang, "order_step_header"), reply_markup=step_kb(lang, back=False))
        await show_cart(state, message, lang, user_id=message.from_user.id)
    elif st in (Order.product.state, Order.qty.state):
        await show_products(state, message, lang)
    else:
        await drop_ui(state, message)
        await state.clear()
        await message.answer(t(lang, "menu"), reply_markup=main_kb(lang, message.from_user.id))


@user.message(Order.name, F.text)
async def order_name(message: Message, state: FSMContext):
    _, lang = await ctx(state, message.from_user.id)
    name = re.sub(r"\s+", " ", message.text).strip()
    if not (2 <= len(name) <= 60) or name.startswith("/") or not re.search(r"[^\d\W]", name):
        await message.answer(t(lang, "bad_name"))
        return
    await state.update_data(name=name)
    await ask_phone(message, state, lang)


def normalize_phone(raw: str) -> Optional[str]:
    s = re.sub(r"[\s\-().]", "", raw or "")
    if s.startswith("00"):
        s = s[2:]
    digits = s.lstrip("+")
    if not digits.isdigit():
        return None
    if len(digits) == 9:                       # 901234567 -> 998901234567
        digits = "998" + digits
    if digits.startswith("998") and len(digits) != 12:
        return None
    if not 10 <= len(digits) <= 15:
        return None
    return "+" + digits


@user.message(Order.phone, F.contact | F.text)
async def order_phone(message: Message, state: FSMContext):
    _, lang = await ctx(state, message.from_user.id)
    phone = normalize_phone(message.contact.phone_number if message.contact else message.text)
    if not phone:
        await message.answer(t(lang, "bad_phone"))
        return
    await state.update_data(phone=phone)
    await ask_address(message, state, lang)


@user.message(Order.address, F.location | F.text)
async def order_address(message: Message, state: FSMContext):
    data, lang = await ctx(state, message.from_user.id)
    if message.location:
        await state.update_data(address=None, lat=message.location.latitude, lon=message.location.longitude)
    elif message.text and message.text.strip() in all_variants("btn_prev_location") \
            and data.get("prev_lat") is not None and data.get("prev_lon") is not None:
        await state.update_data(address=None, lat=data["prev_lat"], lon=data["prev_lon"])
    else:
        addr = re.sub(r"\s+", " ", message.text).strip()
        if len(addr) < 5 or addr.startswith("/"):
            await message.answer(t(lang, "bad_address"))
            return
        await state.update_data(address=addr[:300], lat=None, lon=None)
    await ask_comment(message, state, lang)


@user.message(Order.comment, F.text)
async def order_comment(message: Message, state: FSMContext):
    _, lang = await ctx(state, message.from_user.id)
    skip = message.text in all_variants("btn_skip")
    await state.update_data(comment=None if skip else message.text.strip()[:300])
    await show_confirm(message, state, lang, user_id=message.from_user.id)


@user.callback_query(Order.confirm, F.data == "confirm:back")
async def order_confirm_back(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    await drop_kb(cb.message)
    await state.update_data(ui_msg=None)
    await cb.answer()
    await ask_comment(cb.message, state, lang)


@user.callback_query(Order.confirm, F.data == "confirm:cart")
async def order_confirm_cart(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    await drop_kb(cb.message)
    await state.update_data(ui_msg=None, editing_from_confirm=True)
    await cb.answer()
    await cb.message.answer(t(lang, "order_step_header"), reply_markup=step_kb(lang, back=False))
    await show_cart(state, cb.message, lang, user_id=cb.from_user.id)


@user.callback_query(F.data == "confirm:no")
async def order_confirm_no(cb: CallbackQuery, state: FSMContext):
    _, lang = await ctx(state, cb.from_user.id)
    had = await state.get_state()
    await state.clear()
    await drop_kb(cb.message)
    await cb.answer()
    await cb.bot.send_message(cb.from_user.id, t(lang, "cancelled" if had else "menu"),
                              reply_markup=main_kb(lang, cb.from_user.id))


@user.callback_query(Order.confirm, F.data.in_({"confirm:yes", "confirm:card"}))
async def order_confirm(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data, lang = await ctx(state, cb.from_user.id)
    cart, changed = clean_cart(data.get("cart", []))
    if not cart or changed or not data.get("name") or not data.get("phone") \
            or not (data.get("address") or data.get("lat") is not None):
        await drop_kb(cb.message)
        await state.update_data(ui_msg=None)
        await cb.answer(t(lang, "cart_changed"), show_alert=True)
        await state.update_data(cart=cart)
        await show_cart(state, cb.message, lang, user_id=cb.from_user.id)
        return
    # holatni darhol tozalaymiz: ikkinchi bosish endi hech narsa qilmaydi
    await state.clear()
    await drop_kb(cb.message)
    items = [{"id": i["id"], "name": PRODUCTS[i["id"]]["name_uz"], "qty": i["qty"],
              "price": PRODUCTS[i["id"]].get("price", 0)} for i in cart]
    u = cb.from_user
    bonus = await compute_bonus(u.id, cart)
    _, subtotal = cart_text(cart, "uz")
    _, total = cart_text(cart, "uz", bonus)
    payment = "card" if (cb.data == "confirm:card" and PAYMENT_TOKEN and total > 0) else "cash"
    order_id = await db.create_order(
        u.id, items, total, data["name"], data["phone"], data.get("address"), data.get("lat"),
        data.get("lon"), data.get("comment"), lang, u.username, u.full_name,
        subtotal=subtotal, discount=(bonus or {}).get("discount", 0), bonus_free=(bonus or {}).get("free", 0),
        payment=payment, bottles_given=bottles_in_cart(cart))
    done = t(lang, "order_done", id=order_id)
    if not in_work_hours():
        done += "\n\n" + t(lang, "after_hours")
    await bot.send_message(u.id, done, reply_markup=main_kb(lang, u.id))
    await cb.answer()
    if payment == "card":
        await send_order_invoice(bot, await db.get_order(order_id), lang)

    o = await db.get_order(order_id)
    m = await notify_admins(bot, "🔔 <b>YANGI</b> " + order_card(o), order_admin_kb(o))
    if m:
        await db.set_admin_message(order_id, m.chat.id, m.message_id)
        if o.get("lat") is not None:
            try:
                await bot.send_location(m.chat.id, o["lat"], o["lon"], reply_parameters=ReplyParameters(message_id=m.message_id))
            except Exception:
                log.warning("Lokatsiya yuborilmadi")
    else:
        log.error("Buyurtma #%s hech bir adminga yetkazilmadi! .env ni tekshiring", order_id)


@user.callback_query(F.data.in_({"confirm:yes", "confirm:card", "confirm:back", "confirm:cart"}))
async def order_confirm_stale(cb: CallbackQuery):
    lang = await lang_of(cb.from_user.id)
    await drop_kb(cb.message)
    await cb.answer(t(lang, "already_handled"))


# ---------- takroriy buyurtma ----------

async def start_repeat(msg: Message, state: FSMContext, user_id: int, first_name: str):
    lang = await lang_of(user_id)
    await drop_ui(state, msg)
    last = await db.last_order(user_id)
    if not last:
        await state.clear()
        await msg.answer(t(lang, "repeat_none"), reply_markup=main_kb(lang, user_id))
        return
    raw = [{"id": i.get("id"), "qty": i.get("qty")} for i in last["items"]]
    cart, changed = clean_cart(raw)
    await state.clear()
    await state.update_data(
        cart=cart, lang=lang, name=last.get("name"), phone=last.get("phone"),
        address=last.get("address"), lat=last.get("lat"), lon=last.get("lon"), comment=None,
        prev_name=last.get("name") or first_name, prev_phone=last.get("phone"),
        prev_address=last.get("address") if last.get("lat") is None else None,
        prev_lat=last.get("lat"), prev_lon=last.get("lon"),
    )
    if not cart:
        await msg.answer(t(lang, "cart_changed"), reply_markup=step_kb(lang, back=False))
        await show_products(state, msg, lang)
        return
    if not last.get("name") or not last.get("phone") or not (last.get("address") or last.get("lat") is not None):
        await msg.answer(t(lang, "order_step_header"), reply_markup=step_kb(lang, back=False))
        await show_cart(state, msg, lang, user_id=user_id)
        return
    await msg.answer(t(lang, "cart_changed") if changed else t(lang, "repeat_intro"))
    await show_confirm(msg, state, lang, user_id=user_id)


@user.callback_query(F.data == "repeat:last")
async def repeat_cb(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    if not isinstance(cb.message, Message):
        return
    await start_repeat(cb.message, state, cb.from_user.id, cb.from_user.first_name or "")


# ---------- eslatmalar ----------

@user.callback_query(F.data.in_({"remind:on", "remind:off"}))
async def remind_toggle(cb: CallbackQuery):
    lang = await lang_of(cb.from_user.id)
    on = cb.data == "remind:on"
    await db.set_remind(cb.from_user.id, on)
    await cb.answer(t(lang, "remind_on_ok" if on else "remind_off_ok"), show_alert=True)
    if isinstance(cb.message, Message) and cb.message.text and cb.message.text.startswith(("📦",)):
        text, kb = await my_orders_view(cb.from_user.id, lang)
        await safe_edit(cb.message, text, kb)
    else:
        await drop_kb(cb.message)


async def reminder_loop(bot: Bot):
    """Yetkazilganidan REMINDER_DAYS kun o'tgach bir marta eslatadi (faqat kunduzi)."""
    if REMINDER_DAYS <= 0:
        return
    await asyncio.sleep(60)
    while True:
        try:
            h0, h1 = REMINDER_HOURS
            if h0 <= datetime.now(TASHKENT).hour < h1:
                await send_due_reminders(bot)
        except Exception:
            log.exception("reminder_loop xatosi")
        await asyncio.sleep(30 * 60)


async def send_due_reminders(bot: Bot) -> int:
    sent = 0
    for o in await db.due_reminders(REMINDER_DAYS):
        if not await db.mark_reminded(o["id"]):  # boshqa jarayon allaqachon yuborgan
            continue
        lang = o.get("lang") or await lang_of(o["user_id"])
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=t(lang, "btn_repeat_order"), callback_data="repeat:last")],
            [InlineKeyboardButton(text=t(lang, "btn_remind_off"), callback_data="remind:off")]])
        for attempt in range(2):
            try:
                await bot.send_message(o["user_id"], t(lang, "reminder", items=items_short(o["items"], lang)),
                                       reply_markup=kb)
                sent += 1
                break
            except TelegramForbiddenError:
                await db.mark_blocked(o["user_id"])
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except Exception:
                log.warning("Eslatma yuborilmadi: %s", o["user_id"])
                break
        await asyncio.sleep(0.1)
    return sent


# ---------- to'lov (Click / Payme, Telegram Payments) ----------

async def send_order_invoice(bot: Bot, o: dict, lang: str):
    if not PAYMENT_TOKEN or not o or o.get("paid") or not o.get("total"):
        return
    try:
        await bot.send_invoice(
            chat_id=o["user_id"],
            title=t(lang, "pay_title", id=o["id"]),
            description=re.sub(r"<[^>]+>", "", t(lang, "pay_desc", items=items_short(o["items"], lang)))[:255],
            payload=f"order:{o['id']}",
            provider_token=PAYMENT_TOKEN,
            currency=PAYMENT_CURRENCY,
            prices=[LabeledPrice(label=t(lang, "pay_title", id=o["id"]), amount=int(o["total"]) * 100)],
        )
        await bot.send_message(o["user_id"], t(lang, "pay_hint"))
    except Exception:
        log.exception("Invoice yuborilmadi (#%s)", o["id"])
        await db.set_payment_cash(o["id"])
        try:
            await bot.send_message(o["user_id"], t(lang, "pay_unavailable"))
        except Exception:
            pass


@user.callback_query(F.data.regexp(r"^upay:\d+$"))
async def user_pay(cb: CallbackQuery, bot: Bot):
    lang = await lang_of(cb.from_user.id)
    o = await db.get_order(int(cb.data.split(":")[1]))
    if not o or o["user_id"] != cb.from_user.id or o.get("paid") or o["status"] in FINAL:
        await cb.answer(t(lang, "pay_fail"), show_alert=True)
        return
    await cb.answer()
    await send_order_invoice(bot, o, lang)


@common.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    """To'lovdan oldingi oxirgi tekshiruv (10 soniya ichida javob berish shart)."""
    lang = await lang_of(q.from_user.id)
    m = re.match(r"^order:(\d+)$", q.invoice_payload or "")
    o = await db.get_order(int(m.group(1))) if m else None
    ok = bool(o and o["user_id"] == q.from_user.id and not o.get("paid") and o["status"] not in FINAL
              and q.currency == PAYMENT_CURRENCY and q.total_amount == int(o["total"]) * 100)
    await q.answer(ok=ok, error_message=None if ok else t(lang, "pay_fail"))


@user.message(F.successful_payment)
async def payment_done(message: Message, bot: Bot):
    sp = message.successful_payment
    m = re.match(r"^order:(\d+)$", sp.invoice_payload or "")
    if not m:
        return
    oid = int(m.group(1))
    lang = await lang_of(message.from_user.id)
    o = await db.get_order(oid)
    if not o or o["user_id"] != message.from_user.id:
        log.error("To'lov noma'lum buyurtma uchun keldi: %s (user %s)", sp.invoice_payload, message.from_user.id)
        await notify_admins(bot, f"⚠️ Noma'lum to'lov: {esc(sp.invoice_payload)}, {sp.total_amount / 100:.0f} so'm, "
                                 f"user {message.from_user.id}. Tekshiring!")
        return
    if await db.set_paid(oid, sp.provider_payment_charge_id or sp.telegram_payment_charge_id):
        await message.answer(t(lang, "paid_ok", id=oid), reply_markup=main_kb(lang, message.from_user.id))
        o = await db.get_order(oid)
        await refresh_group_card(bot, o)
        await notify_admins(bot, f"💳 <b>#{oid}</b> uchun to'lov qabul qilindi: {fmt_price(o['total'])}")


# ---------- noto'g'ri kiritishlar va noma'lum xabarlar ----------

@user.message()
async def fallback(message: Message, state: FSMContext):
    lang = await db.get_lang(message.from_user.id)
    if not lang:
        await message.answer(t("uz", "choose_lang"), reply_markup=lang_kb())
        return
    st = await state.get_state()
    if st in STATE_PROMPTS:
        await STATE_PROMPTS[st](message, state, lang)       # shu bosqich savolini qayta beramiz
    elif st in (Order.product.state, Order.more.state, Order.confirm.state):
        await message.answer(t(lang, "use_buttons"))
    elif st in (Order.qty.state, Order.edit_qty.state):
        await message.answer(t(lang, "bad_qty", min=1))
    else:
        await state.clear()
        await message.answer(t(lang, "menu"), reply_markup=main_kb(lang, message.from_user.id))


@tail.callback_query()
async def stale_callback(cb: CallbackQuery):
    """Eski xabardagi tugma (buyurtma tugagan, bot qayta ishga tushgan va h.k.)."""
    lang = await lang_of(cb.from_user.id)
    await drop_kb(cb.message)
    await cb.answer(t(lang, "stale"), show_alert=True)


# =====================================================================
#  Ishga tushirish
# =====================================================================

def build_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=SQLiteStorage())
    lock = UserLock()
    dp.message.outer_middleware(lock)
    dp.callback_query.outer_middleware(lock)

    @dp.error()
    async def on_error(event: ErrorEvent):
        if isinstance(event.exception, TelegramForbiddenError):
            upd = event.update
            uid = None
            if upd.message and upd.message.from_user:
                uid = upd.message.from_user.id
            elif upd.callback_query and upd.callback_query.from_user:
                uid = upd.callback_query.from_user.id
            if uid:
                await db.mark_blocked(uid)
            log.info("Foydalanuvchi botni bloklagan (uid=%s)", uid)
            return True
        log.exception("Kutilmagan xato (update %s): %s", event.update.update_id, event.exception)
        return True

    dp.include_routers(common, admin, user, tail)
    return dp


async def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(),
                  # log fayli 1 MB dan oshmaydi (3 ta eski nusxa saqlanadi)
                  logging.handlers.RotatingFileHandler(BASE_DIR / "bot.log", maxBytes=1_000_000,
                                                       backupCount=3, encoding="utf-8")],
    )
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. .env faylini to'ldiring (README.md ga qarang).")
    if not ADMIN_IDS:
        log.warning("ADMIN_IDS bo'sh: admin panel ishlamaydi. .env ga o'z ID ingizni yozing (/id buyrug'i).")
    if not ADMIN_CHAT_ID:
        log.warning("ADMIN_CHAT_ID bo'sh: buyurtmalar adminlarga shaxsan yuboriladi.")
    await db.init()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher()
    tasks = []
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await bot.set_my_commands([BotCommand(command="start", description="Bosh menyu / Главное меню")])
        for aid in ADMIN_IDS:
            try:
                await bot.set_my_commands(
                    [
                        BotCommand(command="start", description="Admin panel"),
                        BotCommand(command="admin", description="Admin panel"),
                        BotCommand(command="backup", description="Baza nusxasi"),
                        BotCommand(command="id", description="ID ni ko'rish"),
                    ],
                    scope=BotCommandScopeChat(chat_id=aid),
                )
            except Exception:
                pass
        tasks = [
            asyncio.create_task(daily_backup_loop(bot)),
            asyncio.create_task(reminder_loop(bot)),
        ]
        log.info("Bot ishga tushdi")
        # drop_pending_updates=False: bot o'chiq paytda kelgan buyurtmalar ham ishlanadi
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for task in tasks:
            task.cancel()
        await bot.session.close()


def run():
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as e:
        if isinstance(e, SystemExit) and e.code:
            print(e.code)


if __name__ == "__main__":
    run()
