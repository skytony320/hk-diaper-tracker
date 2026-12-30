from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional

HKT = timezone(timedelta(hours=8))


class DiaperStorage:
    """SQLite persistence layer for scrape runs, price snapshots, and deal alerts."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scrape_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_timestamp TEXT NOT NULL,
                    run_date TEXT NOT NULL,
                    total_items INTEGER NOT NULL DEFAULT 0,
                    valid_items INTEGER NOT NULL DEFAULT 0,
                    review_items INTEGER NOT NULL DEFAULT 0,
                    duration_sec REAL NOT NULL DEFAULT 0,
                    platform_statuses_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS price_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    run_date TEXT NOT NULL,
                    source TEXT NOT NULL,
                    merchant_key TEXT NOT NULL,
                    merchant_name TEXT NOT NULL,
                    canonical_id TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    brand_display TEXT NOT NULL,
                    series TEXT NOT NULL,
                    series_display TEXT NOT NULL,
                    diaper_type TEXT NOT NULL,
                    size TEXT NOT NULL,
                    pack_type TEXT NOT NULL,
                    origin_type TEXT NOT NULL,
                    raw_title TEXT NOT NULL,
                    raw_price REAL NOT NULL,
                    raw_regular_price REAL,
                    buy_qty INTEGER NOT NULL DEFAULT 1,
                    free_qty INTEGER NOT NULL DEFAULT 0,
                    effective_total_price REAL NOT NULL,
                    effective_pack_price REAL NOT NULL,
                    total_pieces INTEGER,
                    pieces_per_pack INTEGER,
                    piece_source TEXT,
                    unit_price_pure REAL,
                    shipping_fee_applied REAL,
                    unit_price_delivered REAL,
                    free_shipping_reached INTEGER,
                    free_shipping_gap REAL,
                    shipping_note TEXT,
                    delivery_mode TEXT,
                    promo_text TEXT,
                    promo_note TEXT,
                    in_stock INTEGER NOT NULL DEFAULT 1,
                    url TEXT,
                    needs_review INTEGER NOT NULL DEFAULT 0,
                    review_reason TEXT,
                    FOREIGN KEY (run_id) REFERENCES scrape_runs(id)
                );

                CREATE INDEX IF NOT EXISTS idx_snapshots_run_date
                    ON price_snapshots(run_date);
                CREATE INDEX IF NOT EXISTS idx_snapshots_canonical
                    ON price_snapshots(canonical_id, run_date);

                CREATE TABLE IF NOT EXISTS price_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    run_date TEXT NOT NULL,
                    canonical_id TEXT NOT NULL,
                    merchant_name TEXT NOT NULL,
                    raw_title TEXT NOT NULL,
                    unit_price_pure REAL NOT NULL,
                    target_price REAL NOT NULL,
                    atl_price REAL,
                    deal_rating TEXT NOT NULL,
                    url TEXT,
                    notified INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (run_id) REFERENCES scrape_runs(id)
                );
                """
            )

    def save_run(
        self,
        items: list[dict[str, Any]],
        platform_statuses: list[dict[str, Any]],
        duration_sec: float,
        run_timestamp: Optional[str] = None,
    ) -> tuple[int, str, str]:
        now = datetime.now(HKT)
        ts = run_timestamp or now.isoformat(timespec="seconds")
        run_date = ts[:10]
        valid_count = sum(1 for i in items if not i.get("needs_review"))
        review_count = sum(1 for i in items if i.get("needs_review"))

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scrape_runs
                    (run_timestamp, run_date, total_items, valid_items, review_items, duration_sec, platform_statuses_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    run_date,
                    len(items),
                    valid_count,
                    review_count,
                    round(duration_sec, 2),
                    json.dumps(platform_statuses, ensure_ascii=False),
                ),
            )
            run_id = int(cur.lastrowid)

            rows = [
                (
                    run_id,
                    run_date,
                    i["source"],
                    i["merchant_key"],
                    i["merchant_name"],
                    i["canonical_id"],
                    i["brand_key"],
                    i["brand_display"],
                    i["series_key"],
                    i["series_display"],
                    i["diaper_type"],
                    i["size"],
                    i["pack_type"],
                    i["origin_type"],
                    i["raw_title"],
                    i["raw_price"],
                    i.get("raw_regular_price"),
                    i.get("buy_qty", 1),
                    i.get("free_qty", 0),
                    i["effective_total_price"],
                    i["effective_pack_price"],
                    i.get("total_pieces"),
                    i.get("pieces_per_pack"),
                    i.get("piece_source", ""),
                    i.get("unit_price_pure"),
                    i.get("shipping_fee_applied"),
                    i.get("unit_price_delivered"),
                    None if i.get("free_shipping_reached") is None else int(bool(i["free_shipping_reached"])),
                    i.get("free_shipping_gap"),
                    i.get("shipping_note", ""),
                    i.get("delivery_mode", "standard"),
                    i.get("promo_text", ""),
                    i.get("promo_note", ""),
                    int(bool(i.get("in_stock", True))),
                    i.get("url", ""),
                    int(bool(i.get("needs_review", False))),
                    i.get("review_reason", ""),
                )
                for i in items
            ]
            conn.executemany(
                """
                INSERT INTO price_snapshots (
                    run_id, run_date, source, merchant_key, merchant_name,
                    canonical_id, brand, brand_display, series, series_display,
                    diaper_type, size, pack_type, origin_type, raw_title,
                    raw_price, raw_regular_price, buy_qty, free_qty,
                    effective_total_price, effective_pack_price, total_pieces,
                    pieces_per_pack, piece_source, unit_price_pure,
                    shipping_fee_applied, unit_price_delivered, free_shipping_reached,
                    free_shipping_gap, shipping_note, delivery_mode, promo_text,
                    promo_note, in_stock, url, needs_review, review_reason
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                rows,
            )
        return run_id, ts, run_date

    def save_alerts(self, run_id: int, run_date: str, alerts: list[dict[str, Any]], notified: bool = False) -> None:
        if not alerts:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO price_alerts (
                    run_id, run_date, canonical_id, merchant_name, raw_title,
                    unit_price_pure, target_price, atl_price, deal_rating, url, notified
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_id,
                        run_date,
                        a["canonical_id"],
                        a["merchant_name"],
                        a["raw_title"],
                        a["unit_price_pure"],
                        a["target_price"],
                        a.get("atl_price"),
                        a["deal_rating"],
                        a.get("url", ""),
                        int(bool(notified)),
                    )
                    for a in alerts
                ],
            )

    def get_latest_run(self) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM scrape_runs ORDER BY id DESC LIMIT 1").fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "run_timestamp": row["run_timestamp"],
                "run_date": row["run_date"],
                "total_items": row["total_items"],
                "valid_items": row["valid_items"],
                "review_items": row["review_items"],
                "duration_sec": row["duration_sec"],
                "platform_statuses": json.loads(row["platform_statuses_json"]),
            }

    def get_run_snapshots(self, run_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM price_snapshots WHERE run_id = ?", (run_id,)).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["brand_key"] = d.pop("brand")
                d["series_key"] = d.pop("series")
                d["in_stock"] = bool(d["in_stock"])
                d["needs_review"] = bool(d["needs_review"])
                d["free_shipping_reached"] = (
                    None if d["free_shipping_reached"] is None else bool(d["free_shipping_reached"])
                )
                result.append(d)
            return result

    def get_daily_min_history(self) -> dict[str, list[dict[str, Any]]]:
        """Return {canonical_id: [{date, min_unit_price, merchant_name, pack_type}, ...]}."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT run_date, canonical_id, merchant_name, pack_type, unit_price_pure
                FROM price_snapshots
                WHERE needs_review = 0 AND in_stock = 1 AND unit_price_pure IS NOT NULL
                ORDER BY canonical_id, run_date ASC, unit_price_pure ASC
                """
            ).fetchall()

        grouped: dict[str, dict[str, dict[str, Any]]] = {}
        for r in rows:
            cid = r["canonical_id"]
            dt = r["run_date"]
            grouped.setdefault(cid, {})
            if dt not in grouped[cid]:
                grouped[cid][dt] = {
                    "date": dt,
                    "min_unit_price": round(float(r["unit_price_pure"]), 4),
                    "merchant_name": r["merchant_name"],
                    "pack_type": r["pack_type"],
                }

        return {cid: list(by_date.values()) for cid, by_date in grouped.items()}

    def export_latest_csv(self, output_path: str | Path) -> Path:
        latest = self.get_latest_run()
        if not latest:
            raise RuntimeError("No scrape run found in database.")
        items = self.get_run_snapshots(latest["id"])
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "run_date", "source", "merchant_name", "canonical_id", "brand_display",
            "series_display", "diaper_type", "size", "pack_type", "origin_type",
            "raw_title", "raw_price", "effective_total_price", "total_pieces",
            "piece_source", "unit_price_pure", "unit_price_delivered",
            "free_shipping_reached", "free_shipping_gap", "promo_text", "promo_note",
            "in_stock", "needs_review", "review_reason", "url",
        ]
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(items)
        return out
