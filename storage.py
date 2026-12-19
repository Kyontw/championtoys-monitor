"""
SQLite storage, diff detection, settings management, and CSV export.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Iterator

from scraper import ProductItem

TZ_TAIPEI = timezone(timedelta(hours=8))

DEFAULT_CONFIG: dict[str, Any] = {
    "category_url": "https://championtoys142000.bvshop.tw/category/%E6%B4%BB%E5%8B%95%E7%89%B9%E5%83%B9%E5%95%86%E5%93%81",
    "page1_interval_minutes": 7,
    "full_scan_interval_minutes": 60,
    "page_delay_seconds_min": 2.0,
    "page_delay_seconds_max": 4.0,
    "request_timeout_seconds": 20,
    "notify_on_restock": True,
    "notify_on_new_item": False,
    "notify_on_price_change": False,
    "notify_on_sold_out": False,
    "keyword_filters": [],
    "enable_windows_toast": True,
    "discord_webhook_url": "",
    "line_channel_access_token": "",
    "line_user_id": "",
    "web_host": "127.0.0.1",
    "web_port": 8765,
}


def _env_bool(name: str) -> bool | None:
    val = os.environ.get(name)
    if val is None or val == "":
        return None
    return val.strip().lower() in ("1", "true", "yes", "on")


def now_str() -> str:
    return datetime.now(TZ_TAIPEI).strftime("%Y-%m-%d %H:%M:%S")


class MonitorStore:
    def __init__(self, db_path: Path, config_path: Path):
        self.db_path = db_path
        self.config_path = config_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS products (
                    route TEXT PRIMARY KEY,
                    prod_id INTEGER,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    page INTEGER NOT NULL,
                    page_order INTEGER NOT NULL,
                    in_stock INTEGER NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 0,
                    status_text TEXT NOT NULL,
                    price INTEGER,
                    orig_price INTEGER,
                    hide_price INTEGER NOT NULL DEFAULT 0,
                    limit_max INTEGER,
                    photo_url TEXT,
                    created_at TEXT,
                    img_uploaded_at TEXT,
                    listing_at TEXT,
                    tags TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    last_changed_at TEXT,
                    is_active INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    detected_at TEXT NOT NULL,
                    route TEXT NOT NULL,
                    title TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    old_value TEXT,
                    new_value TEXT,
                    price INTEGER,
                    url TEXT NOT NULL,
                    notified INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    pages_scanned INTEGER NOT NULL DEFAULT 0,
                    items_seen INTEGER NOT NULL DEFAULT 0,
                    total_reported INTEGER NOT NULL DEFAULT 0,
                    new_count INTEGER NOT NULL DEFAULT 0,
                    restock_count INTEGER NOT NULL DEFAULT 0,
                    soldout_count INTEGER NOT NULL DEFAULT 0,
                    price_change_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    message TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_events_detected ON events(detected_at DESC);
                CREATE INDEX IF NOT EXISTS idx_products_stock ON products(in_stock, page, page_order);
                """
            )

    def load_config(self) -> dict[str, Any]:
        cfg = dict(DEFAULT_CONFIG)
        if self.config_path.exists():
            try:
                user_cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(user_cfg, dict):
                    cfg.update(user_cfg)
            except Exception:
                pass

        # Environment variable overrides (for GitHub Actions / Docker / PaaS secrets)
        str_envs = {
            "CATEGORY_URL": "category_url",
            "DISCORD_WEBHOOK_URL": "discord_webhook_url",
            "LINE_CHANNEL_ACCESS_TOKEN": "line_channel_access_token",
            "LINE_USER_ID": "line_user_id",
            "WEB_HOST": "web_host",
        }
        for env_key, cfg_key in str_envs.items():
            val = os.environ.get(env_key)
            if val is not None and val.strip() != "":
                cfg[cfg_key] = val.strip()

        for env_key, cfg_key in (
            ("PAGE1_INTERVAL_MINUTES", "page1_interval_minutes"),
            ("FULL_SCAN_INTERVAL_MINUTES", "full_scan_interval_minutes"),
            ("WEB_PORT", "web_port"),
            ("PORT", "web_port"),
        ):
            val = os.environ.get(env_key)
            if val is not None and val.strip().isdigit():
                cfg[cfg_key] = int(val.strip())

        for env_key, cfg_key in (
            ("NOTIFY_ON_RESTOCK", "notify_on_restock"),
            ("NOTIFY_ON_NEW_ITEM", "notify_on_new_item"),
            ("NOTIFY_ON_PRICE_CHANGE", "notify_on_price_change"),
            ("NOTIFY_ON_SOLD_OUT", "notify_on_sold_out"),
            ("ENABLE_WINDOWS_TOAST", "enable_windows_toast"),
        ):
            bval = _env_bool(env_key)
            if bval is not None:
                cfg[cfg_key] = bval

        kw_env = os.environ.get("KEYWORD_FILTERS")
        if kw_env is not None and kw_env.strip() != "":
            cfg["keyword_filters"] = [k.strip() for k in kw_env.replace("\n", ",").split(",") if k.strip()]

        return cfg

    def save_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = self.load_config()
        for k, v in updates.items():
            if k in DEFAULT_CONFIG:
                cfg[k] = v
        # Enforce sane minimum intervals to protect against 429
        cfg["page1_interval_minutes"] = max(3, int(cfg.get("page1_interval_minutes", 7)))
        cfg["full_scan_interval_minutes"] = max(15, int(cfg.get("full_scan_interval_minutes", 60)))
        cfg["page_delay_seconds_min"] = max(1.5, float(cfg.get("page_delay_seconds_min", 2.0)))
        cfg["page_delay_seconds_max"] = max(cfg["page_delay_seconds_min"], float(cfg.get("page_delay_seconds_max", 4.0)))
        self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cfg

    def has_any_products(self) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM products").fetchone()
            return bool(row and row["c"] > 0)

    def upsert_scan_results(
        self,
        items: list[ProductItem],
        full_scan: bool,
        is_bootstrap: bool = False,
    ) -> dict[str, Any]:
        """
        Save scraped items, detect state changes, and insert events.
        If is_bootstrap=True (first run on empty DB), suppresses flood of NEW_ITEM events.
        """
        ts = now_str()
        events_created: list[dict[str, Any]] = []
        counts = {"new": 0, "restock": 0, "sold_out": 0, "price_change": 0}

        with self._connect() as conn:
            existing_rows = {
                row["route"]: dict(row)
                for row in conn.execute("SELECT * FROM products").fetchall()
            }

            seen_routes: set[str] = set()
            for it in items:
                seen_routes.add(it.route)
                old = existing_rows.get(it.route)
                in_stock_int = 1 if it.in_stock else 0

                if old is None:
                    counts["new"] += 1
                    conn.execute(
                        """
                        INSERT INTO products (
                            route, prod_id, title, url, page, page_order,
                            in_stock, quantity, status_text, price, orig_price,
                            hide_price, limit_max, photo_url, created_at,
                            img_uploaded_at, listing_at, tags,
                            first_seen_at, last_seen_at, last_changed_at, is_active
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                        """,
                        (
                            it.route, it.prod_id, it.title, it.url, it.page, it.page_order,
                            in_stock_int, it.quantity, it.status_text, it.price, it.orig_price,
                            1 if it.hide_price else 0, it.limit_max, it.photo_url, it.created_at,
                            it.img_uploaded_at, it.listing_at, it.tags,
                            ts, ts, ts if not is_bootstrap else None,
                        ),
                    )
                    if not is_bootstrap:
                        ev = {
                            "detected_at": ts,
                            "route": it.route,
                            "title": it.title,
                            "event_type": "NEW_ITEM",
                            "old_value": None,
                            "new_value": it.status_text,
                            "price": it.price,
                            "orig_price": it.orig_price,
                            "photo_url": it.photo_url,
                            "created_at": it.created_at,
                            "url": it.url,
                        }
                        cur = conn.execute(
                            """
                            INSERT INTO events (detected_at, route, title, event_type, old_value, new_value, price, url, notified)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                            """,
                            (ev["detected_at"], ev["route"], ev["title"], ev["event_type"], ev["old_value"], ev["new_value"], ev["price"], ev["url"]),
                        )
                        ev["id"] = cur.lastrowid
                        events_created.append(ev)
                else:
                    changed = False
                    old_stock = bool(old["in_stock"])
                    if not old_stock and it.in_stock:
                        counts["restock"] += 1
                        changed = True
                        ev = {
                            "detected_at": ts,
                            "route": it.route,
                            "title": it.title,
                            "event_type": "RESTOCK",
                            "old_value": old["status_text"],
                            "new_value": it.status_text,
                            "price": it.price,
                            "orig_price": it.orig_price,
                            "photo_url": it.photo_url,
                            "created_at": it.created_at,
                            "url": it.url,
                        }
                        cur = conn.execute(
                            """
                            INSERT INTO events (detected_at, route, title, event_type, old_value, new_value, price, url, notified)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                            """,
                            (ev["detected_at"], ev["route"], ev["title"], ev["event_type"], ev["old_value"], ev["new_value"], ev["price"], ev["url"]),
                        )
                        ev["id"] = cur.lastrowid
                        events_created.append(ev)
                    elif old_stock and not it.in_stock:
                        counts["sold_out"] += 1
                        changed = True
                        ev = {
                            "detected_at": ts,
                            "route": it.route,
                            "title": it.title,
                            "event_type": "SOLD_OUT",
                            "old_value": old["status_text"],
                            "new_value": it.status_text,
                            "price": it.price,
                            "orig_price": it.orig_price,
                            "photo_url": it.photo_url,
                            "created_at": it.created_at,
                            "url": it.url,
                        }
                        cur = conn.execute(
                            """
                            INSERT INTO events (detected_at, route, title, event_type, old_value, new_value, price, url, notified)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                            """,
                            (ev["detected_at"], ev["route"], ev["title"], ev["event_type"], ev["old_value"], ev["new_value"], ev["price"], ev["url"]),
                        )
                        ev["id"] = cur.lastrowid
                        events_created.append(ev)

                    old_price = old["price"]
                    if old_price is not None and it.price is not None and old_price != it.price:
                        counts["price_change"] += 1
                        changed = True
                        ev = {
                            "detected_at": ts,
                            "route": it.route,
                            "title": it.title,
                            "event_type": "PRICE_CHANGE",
                            "old_value": str(old_price),
                            "new_value": str(it.price),
                            "price": it.price,
                            "orig_price": it.orig_price,
                            "photo_url": it.photo_url,
                            "created_at": it.created_at,
                            "url": it.url,
                        }
                        cur = conn.execute(
                            """
                            INSERT INTO events (detected_at, route, title, event_type, old_value, new_value, price, url, notified)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                            """,
                            (ev["detected_at"], ev["route"], ev["title"], ev["event_type"], ev["old_value"], ev["new_value"], ev["price"], ev["url"]),
                        )
                        ev["id"] = cur.lastrowid
                        events_created.append(ev)

                    conn.execute(
                        """
                        UPDATE products SET
                            prod_id = ?, title = ?, url = ?, page = ?, page_order = ?,
                            in_stock = ?, quantity = ?, status_text = ?,
                            price = ?, orig_price = ?, hide_price = ?, limit_max = ?,
                            photo_url = ?, created_at = ?, img_uploaded_at = ?,
                            listing_at = ?, tags = ?, last_seen_at = ?,
                            last_changed_at = COALESCE(?, last_changed_at),
                            is_active = 1
                        WHERE route = ?
                        """,
                        (
                            it.prod_id, it.title, it.url, it.page, it.page_order,
                            in_stock_int, it.quantity, it.status_text,
                            it.price, it.orig_price, 1 if it.hide_price else 0, it.limit_max,
                            it.photo_url, it.created_at, it.img_uploaded_at,
                            it.listing_at, it.tags, ts,
                            ts if changed else None,
                            it.route,
                        ),
                    )

            # On a full scan, mark items no longer in the category as inactive
            if full_scan and seen_routes:
                placeholders = ",".join("?" for _ in seen_routes)
                conn.execute(
                    f"UPDATE products SET is_active = 0 WHERE is_active = 1 AND route NOT IN ({placeholders})",
                    tuple(seen_routes),
                )

        return {"counts": counts, "events": events_created}

    def mark_events_notified(self, event_ids: list[int]) -> None:
        if not event_ids:
            return
        with self._connect() as conn:
            placeholders = ",".join("?" for _ in event_ids)
            conn.execute(f"UPDATE events SET notified = 1 WHERE id IN ({placeholders})", tuple(event_ids))

    def log_run(
        self,
        started_at: str,
        finished_at: str,
        mode: str,
        pages_scanned: int,
        items_seen: int,
        total_reported: int,
        counts: dict[str, int],
        status: str,
        message: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    started_at, finished_at, mode, pages_scanned, items_seen,
                    total_reported, new_count, restock_count, soldout_count,
                    price_change_count, status, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    started_at, finished_at, mode, pages_scanned, items_seen,
                    total_reported,
                    counts.get("new", 0), counts.get("restock", 0),
                    counts.get("sold_out", 0), counts.get("price_change", 0),
                    status, message,
                ),
            )

    def get_products(
        self,
        q: str = "",
        stock: str = "all",
        wave: str = "all",
        sort: str = "page",
        active_only: bool = True,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if active_only:
            clauses.append("is_active = 1")
        if stock == "in":
            clauses.append("in_stock = 1")
        elif stock == "out":
            clauses.append("in_stock = 0")
        if wave and wave != "all":
            if wave == "legacy":
                clauses.append("created_at IS NULL")
            else:
                clauses.append("substr(created_at, 1, 10) = ?")
                params.append(wave)
        if q:
            clauses.append("(title LIKE ? OR route LIKE ? OR tags LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        order_map = {
            "page": "page ASC, page_order ASC",
            "created_desc": "CASE WHEN created_at IS NULL THEN 1 ELSE 0 END, created_at DESC, page ASC, page_order ASC",
            "img_desc": "CASE WHEN img_uploaded_at IS NULL THEN 1 ELSE 0 END, img_uploaded_at DESC, page ASC, page_order ASC",
            "price_asc": "CASE WHEN price IS NULL THEN 1 ELSE 0 END, price ASC, page ASC",
            "price_desc": "CASE WHEN price IS NULL THEN 1 ELSE 0 END, price DESC, page ASC",
        }
        order_sql = order_map.get(sort, order_map["page"])

        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM products {where_sql} ORDER BY {order_sql}", tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def get_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def get_runs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def get_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            prod_stats = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN in_stock = 1 THEN 1 ELSE 0 END) AS in_stock,
                    SUM(CASE WHEN in_stock = 0 THEN 1 ELSE 0 END) AS out_of_stock,
                    SUM(CASE WHEN price IS NOT NULL THEN 1 ELSE 0 END) AS priced
                FROM products WHERE is_active = 1
                """
            ).fetchone()
            waves = conn.execute(
                """
                SELECT
                    COALESCE(substr(created_at, 1, 10), 'legacy') AS wave,
                    COUNT(*) AS total,
                    SUM(CASE WHEN in_stock = 1 THEN 1 ELSE 0 END) AS in_stock,
                    SUM(CASE WHEN in_stock = 0 THEN 1 ELSE 0 END) AS out_of_stock
                FROM products WHERE is_active = 1
                GROUP BY wave
                ORDER BY CASE WHEN wave = 'legacy' THEN '0000-00-00' ELSE wave END DESC
                """
            ).fetchall()
            today_prefix = now_str()[:10]
            today_events = conn.execute(
                "SELECT COUNT(*) AS c FROM events WHERE substr(detected_at, 1, 10) = ?",
                (today_prefix,),
            ).fetchone()
            last_run = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            return {
                "total": (prod_stats["total"] or 0) if prod_stats else 0,
                "in_stock": (prod_stats["in_stock"] or 0) if prod_stats else 0,
                "out_of_stock": (prod_stats["out_of_stock"] or 0) if prod_stats else 0,
                "priced": (prod_stats["priced"] or 0) if prod_stats else 0,
                "today_events": (today_events["c"] or 0) if today_events else 0,
                "waves": [dict(w) for w in waves],
                "last_run": dict(last_run) if last_run else None,
            }

    def export_csv(self, output_path: Path) -> Path:
        rows = self.get_products(active_only=True)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "頁碼", "序號", "狀態", "庫存量", "特價(TWD)", "原價(TWD)",
                "前端隱藏價", "限購", "建檔時間(UTC+8)", "傳圖時間(UTC+8)",
                "標籤", "商品名稱", "商品網址", "最後檢查時間",
            ])
            for r in rows:
                writer.writerow([
                    r["page"], r["page_order"], r["status_text"], r["quantity"],
                    r["price"] if r["price"] is not None else "",
                    r["orig_price"] if r["orig_price"] is not None else "",
                    "是" if r["hide_price"] else "否",
                    r["limit_max"] if r["limit_max"] is not None else "",
                    r["created_at"] or "",
                    r["img_uploaded_at"] or "",
                    r["tags"] or "",
                    r["title"],
                    r["url"],
                    r["last_seen_at"],
                ])
        return output_path

    def import_state_json(self, state_path: Path) -> int:
        """Load compact JSON product state (used by stateless cloud runners like GitHub Actions)."""
        if not state_path.exists():
            return 0
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            return 0
        products = data.get("products") if isinstance(data, dict) else None
        if not isinstance(products, dict):
            return 0
        count = 0
        with self._connect() as conn:
            for route, p in products.items():
                if not isinstance(p, dict):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO products (
                        route, prod_id, title, url, page, page_order,
                        in_stock, quantity, status_text, price, orig_price,
                        hide_price, limit_max, photo_url, created_at,
                        img_uploaded_at, listing_at, tags,
                        first_seen_at, last_seen_at, last_changed_at, is_active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        route,
                        p.get("prod_id"),
                        p.get("title", ""),
                        p.get("url", f"https://championtoys142000.bvshop.tw/item/{route}"),
                        int(p.get("page", 1)),
                        int(p.get("page_order", 0)),
                        1 if p.get("in_stock") else 0,
                        int(p.get("quantity", 0)),
                        p.get("status_text", "補貨中"),
                        p.get("price"),
                        p.get("orig_price"),
                        1 if p.get("hide_price") else 0,
                        p.get("limit_max"),
                        p.get("photo_url"),
                        p.get("created_at"),
                        p.get("img_uploaded_at"),
                        p.get("listing_at"),
                        p.get("tags", ""),
                        p.get("first_seen_at") or now_str(),
                        p.get("last_seen_at") or now_str(),
                        p.get("last_changed_at"),
                        1 if p.get("is_active", True) else 0,
                    ),
                )
                count += 1
        return count

    def export_state_json(self, state_path: Path) -> Path:
        """Export deterministic compact JSON state for git-tracked cloud workflows."""
        rows = self.get_products(active_only=False)
        products_map: dict[str, Any] = {}
        for r in sorted(rows, key=lambda x: x["route"]):
            products_map[r["route"]] = {
                "prod_id": r["prod_id"],
                "title": r["title"],
                "url": r["url"],
                "page": r["page"],
                "page_order": r["page_order"],
                "in_stock": bool(r["in_stock"]),
                "quantity": r["quantity"],
                "status_text": r["status_text"],
                "price": r["price"],
                "orig_price": r["orig_price"],
                "hide_price": bool(r["hide_price"]),
                "limit_max": r["limit_max"],
                "photo_url": r["photo_url"],
                "created_at": r["created_at"],
                "img_uploaded_at": r["img_uploaded_at"],
                "tags": r["tags"],
                "is_active": bool(r["is_active"]),
            }
        # Avoid noisy git commits when no product field actually changed
        if state_path.exists():
            try:
                old_payload = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(old_payload, dict) and old_payload.get("products") == products_map:
                    return state_path
            except Exception:
                pass

        payload = {
            "updated_at": now_str(),
            "count": len(products_map),
            "products": products_map,
        }
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return state_path
