"""SQLite: foydalanuvchilar, buyurtmalar va bot holati (FSM)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiosqlite

# Baza bot.py yonida turadi (qaysi papkadan ishga tushirilishidan qat'i nazar)
# Railway/Docker: Volume ulangan bo'lsa .env yoki Variables da DB_PATH=/data/zamzam.db deb bering,
# aks holda har deploy'da baza (buyurtmalar, mijozlar, bonus) yo'qoladi.
DB_PATH = os.getenv("DB_PATH") or str(Path(__file__).parent / "zamzam.db")

# Vaqtlar Toshkent vaqtida (UTC+5) saqlanadi
NOW = "datetime('now', '+5 hours')"

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    lang TEXT DEFAULT 'uz',
    full_name TEXT,
    username TEXT,
    created_at TEXT DEFAULT ({NOW})
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    items TEXT NOT NULL,          -- JSON: [{{"id","name","qty","price"}}]
    total INTEGER NOT NULL,
    name TEXT, phone TEXT,
    address TEXT, lat REAL, lon REAL,
    comment TEXT,
    status TEXT DEFAULT 'new',
    created_at TEXT DEFAULT ({NOW})
);
CREATE TABLE IF NOT EXISTS fsm (
    key TEXT PRIMARY KEY,
    state TEXT,
    data TEXT
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
"""

# Eski bazaga qo'shiladigan ustunlar (avtomatik migratsiya)
MIGRATIONS = {
    "orders": {
        "updated_at": "TEXT",
        "status_by": "TEXT",
        "admin_chat_id": "INTEGER",
        "admin_msg_id": "INTEGER",
        "user_username": "TEXT",
        "user_full_name": "TEXT",
        "lang": "TEXT",
        # v4: bonus, to'lov, eslatma, idish hisobi
        "subtotal": "INTEGER",
        "discount": "INTEGER DEFAULT 0",
        "bonus_free": "INTEGER DEFAULT 0",
        "payment": "TEXT DEFAULT 'cash'",
        "paid": "INTEGER DEFAULT 0",
        "paid_at": "TEXT",
        "charge_id": "TEXT",
        "reminded_at": "TEXT",
        "bottles_given": "INTEGER DEFAULT 0",
        "bottles_returned": "INTEGER",
    },
    "users": {
        "blocked": "INTEGER DEFAULT 0",
        "remind_off": "INTEGER DEFAULT 0",
        "bottles": "INTEGER DEFAULT 0",
    },
}


def _connect():
    return aiosqlite.connect(DB_PATH, timeout=30)


async def init():
    async with _connect() as db:
        await db.execute("PRAGMA journal_mode=WAL")
        await db.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            cur = await db.execute(f"PRAGMA table_info({table})")
            have = {r[1] for r in await cur.fetchall()}
            for col, typ in cols.items():
                if col not in have:
                    await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        await db.commit()


# ---------- foydalanuvchilar ----------

async def get_lang(user_id: int) -> Optional[str]:
    async with _connect() as db:
        cur = await db.execute("SELECT lang FROM users WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return row[0] if row else None


async def set_lang(user_id: int, lang: str, full_name: str, username: Optional[str]):
    async with _connect() as db:
        await db.execute(
            f"INSERT INTO users(user_id, lang, full_name, username, created_at) VALUES(?,?,?,?,{NOW}) "
            "ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang, "
            "full_name=excluded.full_name, username=excluded.username, blocked=0",
            (user_id, lang, full_name, username),
        )
        await db.commit()


async def mark_blocked(user_id: int, blocked: bool = True):
    async with _connect() as db:
        await db.execute("UPDATE users SET blocked=? WHERE user_id=?", (1 if blocked else 0, user_id))
        await db.commit()


async def active_user_ids() -> List[int]:
    async with _connect() as db:
        cur = await db.execute("SELECT user_id FROM users WHERE COALESCE(blocked,0)=0")
        return [r[0] for r in await cur.fetchall()]


# ---------- buyurtmalar ----------

def _row_to_order(cur, row) -> Dict[str, Any]:
    d = {c[0]: row[i] for i, c in enumerate(cur.description)}
    d["items"] = json.loads(d["items"])
    return d


async def create_order(user_id, items, total, name, phone, address, lat, lon, comment,
                       lang, username, full_name, subtotal=None, discount=0, bonus_free=0,
                       payment="cash", bottles_given=0) -> int:
    async with _connect() as db:
        cur = await db.execute(
            "INSERT INTO orders(user_id, items, total, name, phone, address, lat, lon, comment, "
            "lang, user_username, user_full_name, subtotal, discount, bonus_free, payment, paid, "
            f"bottles_given, created_at, updated_at) "
            f"VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,{NOW},{NOW})",
            (user_id, json.dumps(items, ensure_ascii=False), total, name, phone, address, lat, lon,
             comment, lang, username, full_name, subtotal if subtotal is not None else total,
             discount, bonus_free, payment, bottles_given),
        )
        await db.commit()
        return cur.lastrowid


async def get_order(order_id: int) -> Optional[Dict[str, Any]]:
    async with _connect() as db:
        cur = await db.execute(
            "SELECT o.*, COALESCE(u.bottles,0) AS user_bottles FROM orders o "
            "LEFT JOIN users u ON u.user_id=o.user_id WHERE o.id=?", (order_id,))
        row = await cur.fetchone()
        return _row_to_order(cur, row) if row else None


async def set_admin_message(order_id: int, chat_id: int, msg_id: int):
    async with _connect() as db:
        await db.execute("UPDATE orders SET admin_chat_id=?, admin_msg_id=? WHERE id=?",
                         (chat_id, msg_id, order_id))
        await db.commit()


async def transition(order_id: int, allowed_from: List[str], new_status: str, by: str) -> bool:
    """Holatni faqat joriy holat allowed_from ichida bo'lsa o'zgartiradi (atomik).
    Ikki admin bir vaqtda bossa ham, faqat bittasi o'tadi."""
    marks = ",".join("?" * len(allowed_from))
    async with _connect() as db:
        cur = await db.execute(
            f"UPDATE orders SET status=?, status_by=?, updated_at={NOW} "
            f"WHERE id=? AND status IN ({marks})",
            (new_status, by, order_id, *allowed_from),
        )
        await db.commit()
        return cur.rowcount == 1


async def list_orders(statuses: List[str], limit: int = 10) -> List[Dict[str, Any]]:
    marks = ",".join("?" * len(statuses))
    async with _connect() as db:
        cur = await db.execute(
            "SELECT o.*, COALESCE(u.bottles,0) AS user_bottles FROM orders o "
            f"LEFT JOIN users u ON u.user_id=o.user_id WHERE o.status IN ({marks}) ORDER BY o.id DESC LIMIT ?",
            (*statuses, limit),
        )
        return [_row_to_order(cur, r) for r in await cur.fetchall()]


async def count_orders(statuses: List[str]) -> int:
    marks = ",".join("?" * len(statuses))
    async with _connect() as db:
        cur = await db.execute(f"SELECT COUNT(*) FROM orders WHERE status IN ({marks})", statuses)
        return (await cur.fetchone())[0]


async def user_orders(user_id: int, limit: int = 5) -> List[Dict[str, Any]]:
    async with _connect() as db:
        cur = await db.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))
        return [_row_to_order(cur, r) for r in await cur.fetchall()]


async def last_order(user_id: int) -> Optional[Dict[str, Any]]:
    async with _connect() as db:
        cur = await db.execute(
            "SELECT * FROM orders WHERE user_id=? AND status!='cancelled' ORDER BY id DESC LIMIT 1",
            (user_id,),
        )
        row = await cur.fetchone()
        if row:
            return _row_to_order(cur, row)
    rows = await user_orders(user_id, 1)
    return rows[0] if rows else None


async def set_payment_cash(order_id: int):
    async with _connect() as db:
        await db.execute(
            f"UPDATE orders SET payment='cash', updated_at={NOW} WHERE id=? AND COALESCE(paid,0)=0",
            (order_id,),
        )
        await db.commit()


async def stats() -> Dict[str, int]:
    q = {
        "users": "SELECT COUNT(*) FROM users",
        "blocked": "SELECT COUNT(*) FROM users WHERE COALESCE(blocked,0)=1",
        "orders": "SELECT COUNT(*) FROM orders",
        "today": f"SELECT COUNT(*) FROM orders WHERE date(created_at)=date({NOW})",
        "today_sum": f"SELECT COALESCE(SUM(total),0) FROM orders WHERE date(created_at)=date({NOW}) "
                     "AND status!='cancelled'",
        "month_sum": f"SELECT COALESCE(SUM(total),0) FROM orders WHERE strftime('%Y-%m',created_at)="
                     f"strftime('%Y-%m',{NOW}) AND status!='cancelled'",
        "new": "SELECT COUNT(*) FROM orders WHERE status='new'",
        "active": "SELECT COUNT(*) FROM orders WHERE status IN ('accepted','delivering')",
        "done": "SELECT COUNT(*) FROM orders WHERE status='done'",
        "cancelled": "SELECT COUNT(*) FROM orders WHERE status='cancelled'",
        "bottles_out": "SELECT COALESCE(SUM(bottles),0) FROM users WHERE bottles>0",
        "paid_card": "SELECT COALESCE(SUM(total),0) FROM orders WHERE paid=1",
    }
    out = {}
    async with _connect() as db:
        for k, sql in q.items():
            out[k] = (await (await db.execute(sql)).fetchone())[0]
    return out


# ---------- v4: foydalanuvchi sozlamalari, bonus, to'lov, idish, eslatma ----------

async def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    async with _connect() as db:
        cur = await db.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return {c[0]: row[i] for i, c in enumerate(cur.description)} if row else None


async def set_remind(user_id: int, on: bool):
    async with _connect() as db:
        await db.execute("UPDATE users SET remind_off=? WHERE user_id=?", (0 if on else 1, user_id))
        await db.commit()


async def bonus_counted(user_id: int, product_id: str) -> int:
    """Mijozning bekor qilinmagan barcha buyurtmalaridagi shu mahsulot soni (bonus hisobi uchun)."""
    async with _connect() as db:
        cur = await db.execute("SELECT items FROM orders WHERE user_id=? AND status!='cancelled'", (user_id,))
        total = 0
        for (items,) in await cur.fetchall():
            for it in json.loads(items):
                if it.get("id") == product_id:
                    total += int(it.get("qty") or 0)
        return total


async def bonus_used(user_id: int) -> bool:
    """Mijoz bonusdan (bekor qilinmagan buyurtmada) avval foydalanganmi."""
    async with _connect() as db:
        cur = await db.execute(
            "SELECT 1 FROM orders WHERE user_id=? AND status!='cancelled' AND COALESCE(bonus_free,0)>0 LIMIT 1",
            (user_id,),
        )
        return (await cur.fetchone()) is not None


async def set_paid(order_id: int, charge_id: str) -> bool:
    async with _connect() as db:
        cur = await db.execute(
            f"UPDATE orders SET paid=1, paid_at={NOW}, charge_id=? WHERE id=? AND COALESCE(paid,0)=0",
            (charge_id, order_id))
        await db.commit()
        return cur.rowcount == 1


async def set_bottles_returned(order_id: int, n: int) -> Optional[int]:
    """Yetkazilgan buyurtmada qaytarilgan bo'sh idishlarni yozadi (tuzatish ham mumkin).
    Mijozdagi idishlar balansi: + berilgan - qaytarilgan. Yangi balansni qaytaradi."""
    async with _connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "SELECT user_id, COALESCE(bottles_given,0), bottles_returned, status FROM orders WHERE id=?", (order_id,))
        row = await cur.fetchone()
        if not row or row[3] != "done":
            await db.rollback()
            return None
        user_id, given, old = row[0], row[1], row[2]
        delta = (given - n) if old is None else (old - n)
        await db.execute("UPDATE orders SET bottles_returned=? WHERE id=?", (n, order_id))
        await db.execute("UPDATE users SET bottles=MAX(0, COALESCE(bottles,0)+?) WHERE user_id=?", (delta, user_id))
        await db.commit()
        cur = await db.execute("SELECT COALESCE(bottles,0) FROM users WHERE user_id=?", (user_id,))
        r = await cur.fetchone()
        return r[0] if r else 0


async def due_reminders(days: int, limit: int = 50) -> List[Dict[str, Any]]:
    """Oxirgi buyurtmasi yetkazilganiga `days` kun bo'lgan, eslatma olmagan, o'chirmagan mijozlar."""
    async with _connect() as db:
        cur = await db.execute(
            "SELECT o.* FROM orders o JOIN users u ON u.user_id=o.user_id "
            "WHERE o.status='done' AND o.reminded_at IS NULL AND o.updated_at IS NOT NULL "
            f"AND o.updated_at <= datetime({NOW}, ?) "
            "AND COALESCE(u.remind_off,0)=0 AND COALESCE(u.blocked,0)=0 "
            "AND o.id = (SELECT MAX(id) FROM orders x WHERE x.user_id=o.user_id AND x.status!='cancelled') "
            "ORDER BY o.id LIMIT ?",
            (f"-{int(days)} days", limit))
        return [_row_to_order(cur, r) for r in await cur.fetchall()]


async def mark_reminded(order_id: int) -> bool:
    async with _connect() as db:
        cur = await db.execute(f"UPDATE orders SET reminded_at={NOW} WHERE id=? AND reminded_at IS NULL", (order_id,))
        await db.commit()
        return cur.rowcount == 1


# ---------- FSM (bot qayta ishga tushsa ham buyurtma jarayoni yo'qolmasligi uchun) ----------

async def fsm_get(key: str):
    async with _connect() as db:
        cur = await db.execute("SELECT state, data FROM fsm WHERE key=?", (key,))
        row = await cur.fetchone()
        if not row:
            return None, {}
        return row[0], json.loads(row[1] or "{}")


async def fsm_set_state(key: str, state: Optional[str]):
    async with _connect() as db:
        await db.execute(
            "INSERT INTO fsm(key, state, data) VALUES(?,?,'{}') "
            "ON CONFLICT(key) DO UPDATE SET state=excluded.state", (key, state))
        await db.commit()


async def fsm_set_data(key: str, data: dict):
    async with _connect() as db:
        await db.execute(
            "INSERT INTO fsm(key, state, data) VALUES(?,NULL,?) "
            "ON CONFLICT(key) DO UPDATE SET data=excluded.data",
            (key, json.dumps(data, ensure_ascii=False)))
        await db.commit()
