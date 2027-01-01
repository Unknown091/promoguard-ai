"""Database initialization and seeding for PromoGuard (SQLite)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "promoguard.db"


def get_db_path() -> Path:
    """Return the active SQLite database path."""
    env_path = os.environ.get("PROMOGUARD_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection configured with dict-like rows and always close it."""
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create required tables if they do not already exist."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS menus (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL CHECK (category IN ('Makanan', 'Minuman')),
                hpp INTEGER NOT NULL CHECK (hpp >= 0),
                base_price INTEGER NOT NULL CHECK (base_price > 0),
                active_discount_pct REAL NOT NULL DEFAULT 0 CHECK (active_discount_pct >= 0 AND active_discount_pct <= 100),
                weekly_sales INTEGER NOT NULL DEFAULT 0 CHECK (weekly_sales >= 0),
                status_promo TEXT NOT NULL DEFAULT 'Normal'
            );

            CREATE TABLE IF NOT EXISTS bundles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bundle_name TEXT NOT NULL,
                menu_ids_json TEXT NOT NULL,
                bundle_price INTEGER NOT NULL CHECK (bundle_price > 0),
                total_hpp INTEGER NOT NULL CHECK (total_hpp >= 0),
                platform_fee_pct REAL NOT NULL CHECK (platform_fee_pct >= 0 AND platform_fee_pct < 100),
                net_profit INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'AKTIF',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_type TEXT NOT NULL CHECK (action_type IN ('DISCOUNT', 'BUNDLE')),
                target_menu_id INTEGER,
                title TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                ai_reasoning TEXT NOT NULL,
                risk_status TEXT NOT NULL CHECK (risk_status IN ('AMAN', 'WASPADA', 'BONCOS')),
                status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
                created_at TEXT NOT NULL,
                FOREIGN KEY (target_menu_id) REFERENCES menus(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action_id INTEGER,
                decision TEXT NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED', 'EDITED_AND_APPROVED')),
                actor_name TEXT NOT NULL,
                summary TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (action_id) REFERENCES pending_actions(id) ON DELETE SET NULL
            );
            """
        )
        conn.commit()


SEED_MENUS: list[dict[str, Any]] = [
    {
        "name": "Ayam Geprek Original",
        "category": "Makanan",
        "hpp": 13000,
        "base_price": 26000,
        "active_discount_pct": 0.0,
        "weekly_sales": 115,
        "status_promo": "Normal",
    },
    {
        "name": "Ayam Geprek Keju Lumer",
        "category": "Makanan",
        "hpp": 17000,
        "base_price": 32000,
        "active_discount_pct": 0.0,
        "weekly_sales": 12,
        "status_promo": "Normal",
    },
    {
        "name": "Nasi Kulit Crispy Sambal Matah",
        "category": "Makanan",
        "hpp": 14500,
        "base_price": 28000,
        "active_discount_pct": 0.0,
        "weekly_sales": 9,
        "status_promo": "Normal",
    },
    {
        "name": "Es Kopi Susu Gula Aren",
        "category": "Minuman",
        "hpp": 8500,
        "base_price": 22000,
        "active_discount_pct": 0.0,
        "weekly_sales": 98,
        "status_promo": "Normal",
    },
    {
        "name": "Matcha Oat Latte",
        "category": "Minuman",
        "hpp": 13500,
        "base_price": 28000,
        "active_discount_pct": 0.0,
        "weekly_sales": 11,
        "status_promo": "Normal",
    },
    {
        "name": "Rice Bowl Ayam Teriyaki",
        "category": "Makanan",
        "hpp": 15000,
        "base_price": 30000,
        "active_discount_pct": 0.0,
        "weekly_sales": 44,
        "status_promo": "Normal",
    },
    {
        "name": "Es Teh Lemon Madu",
        "category": "Minuman",
        "hpp": 5000,
        "base_price": 15000,
        "active_discount_pct": 0.0,
        "weekly_sales": 62,
        "status_promo": "Normal",
    },
    {
        "name": "Pisang Goreng Cokelat Keju",
        "category": "Makanan",
        "hpp": 9000,
        "base_price": 20000,
        "active_discount_pct": 0.0,
        "weekly_sales": 14,
        "status_promo": "Normal",
    },
    {
        "name": "Ayam Geprek Sambal Ijo",
        "category": "Makanan",
        "hpp": 13500,
        "base_price": 27000,
        "active_discount_pct": 0.0,
        "weekly_sales": 87,
        "status_promo": "Normal",
    },
    {
        "name": "Mie Goreng Tek-Tek Spesial",
        "category": "Makanan",
        "hpp": 11500,
        "base_price": 24000,
        "active_discount_pct": 0.0,
        "weekly_sales": 49,
        "status_promo": "Normal",
    },
]


def seed_database(force_reset: bool = False) -> bool:
    """Seed synthetic demo data for 'Dapur Geprek & Kopi Nusantara'.

    Returns True if seeding/resetting occurred, False if data already existed
    and force_reset was False.
    """
    init_db()
    with get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM menus").fetchone()[0]
        if count > 0 and not force_reset:
            return False

        conn.execute("DELETE FROM audit_logs")
        conn.execute("DELETE FROM pending_actions")
        conn.execute("DELETE FROM bundles")
        conn.execute("DELETE FROM menus")
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name IN ('menus', 'bundles', 'pending_actions', 'audit_logs')"
        )

        for item in SEED_MENUS:
            conn.execute(
                """
                INSERT INTO menus (
                    name, category, hpp, base_price,
                    active_discount_pct, weekly_sales, status_promo
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["name"],
                    item["category"],
                    item["hpp"],
                    item["base_price"],
                    item["active_discount_pct"],
                    item["weekly_sales"],
                    item["status_promo"],
                ),
            )
        conn.commit()
    return True
