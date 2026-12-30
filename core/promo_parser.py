from __future__ import annotations

import re
from dataclasses import dataclass

from core.normalizer import normalize_text

CN_NUM_MAP = {
    "一": "1",
    "二": "2",
    "兩": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
}


def _normalize_cn_qty(text: str) -> str:
    s = normalize_text(text)
    s = re.sub(r"買([一二兩三四五六])送([一二兩三四五六])", lambda m: f"買{CN_NUM_MAP[m.group(1)]}送{CN_NUM_MAP[m.group(2)]}", s)
    s = re.sub(r"買([一二兩三四五六])(件|包)", lambda m: f"買{CN_NUM_MAP[m.group(1)]}{m.group(2)}", s)
    s = re.sub(r"第([二])(件|包)", lambda m: f"第{CN_NUM_MAP[m.group(1)]}{m.group(2)}", s)
    return s


@dataclass
class PromoParseResult:
    buy_qty: int
    free_qty: int
    effective_total_price: float
    effective_pack_price: float
    promo_applied: bool
    promo_note: str
    raw_promo_text: str


class PromoParser:
    """Parse Hong Kong supermarket & e-commerce promotion text into effective prices."""

    def parse(self, raw_price: float, raw_promo_text: str = "") -> PromoParseResult:
        raw_price = float(raw_price)
        orig = (raw_promo_text or "").strip()
        if not orig or raw_price <= 0:
            return PromoParseResult(
                buy_qty=1,
                free_qty=0,
                effective_total_price=round(raw_price, 2),
                effective_pack_price=round(raw_price, 2),
                promo_applied=False,
                promo_note="",
                raw_promo_text=orig,
            )

        s = _normalize_cn_qty(orig)

        # Cross-check average price hint if present
        avg_match = re.search(r"(?:平均每件|每件平均|每包平均|平均每包)\s*\$?\s*(\d+(?:\.\d+)?)", s)
        avg_hint = float(avg_match.group(1)) if avg_match else None

        def _with_crosscheck(note: str, eff_pack: float) -> str:
            if avg_hint is not None and abs(eff_pack - avg_hint) > 1.0:
                return f"{note} (標示均價${avg_hint:.2f})"
            return note

        # 1. Bundle fixed total: "買4件$464", "4件$464", "買2件$178.00", "$630 / 6包"
        m = re.search(r"(?:買\s*)?(\d+)\s*(?:件|包)\s*\$\s*(\d+(?:\.\d+)?)", s)
        if m:
            qty = int(m.group(1))
            total = float(m.group(2))
            if qty >= 2 and total > 0:
                eff_pack = total / qty
                note = _with_crosscheck(f"折實{qty}件${total:.2f}（均${eff_pack:.2f}/件）", eff_pack)
                return PromoParseResult(qty, 0, round(total, 2), round(eff_pack, 2), True, note, orig)

        m = re.search(r"\$\s*(\d+(?:\.\d+)?)\s*/\s*(\d+)\s*(?:件|包)", s)
        if m:
            total = float(m.group(1))
            qty = int(m.group(2))
            if qty >= 2 and total > 0:
                eff_pack = total / qty
                note = _with_crosscheck(f"套裝{qty}包${total:.2f}（均${eff_pack:.2f}/包）", eff_pack)
                return PromoParseResult(qty, 0, round(total, 2), round(eff_pack, 2), True, note, orig)

        # 2. Buy N save $X (Consumer Council CSV common pattern: "買2件慳$60.00")
        m = re.search(r"買\s*(\d+)\s*(?:件|包)\s*(?:慳|減|省|平)\s*\$?\s*(\d+(?:\.\d+)?)", s)
        if m:
            qty = int(m.group(1))
            save_amt = float(m.group(2))
            if qty >= 1 and save_amt > 0:
                total = max(0.01, qty * raw_price - save_amt)
                eff_pack = total / qty
                note = _with_crosscheck(f"買{qty}件慳${save_amt:.2f}（均${eff_pack:.2f}/件）", eff_pack)
                return PromoParseResult(qty, 0, round(total, 2), round(eff_pack, 2), True, note, orig)

        # 3. Buy A get B free: "買2送1", "買1件送1件"
        m = re.search(r"買\s*(\d+)\s*(?:件|包)?\s*送\s*(\d+)\s*(?:件|包)?", s)
        if m:
            buy_qty = int(m.group(1))
            free_qty = int(m.group(2))
            if buy_qty >= 1 and free_qty >= 1:
                total = buy_qty * raw_price
                eff_pack = total / (buy_qty + free_qty)
                note = _with_crosscheck(f"買{buy_qty}送{free_qty}（共{buy_qty+free_qty}件，均${eff_pack:.2f}/件）", eff_pack)
                return PromoParseResult(buy_qty, free_qty, round(total, 2), round(eff_pack, 2), True, note, orig)

        # 4. Multi-buy % discount: "買2件85折", "2件88折", "2件9折"
        # Skip mixed-item promos ("任選2件7折") so single-SKU unit price is not artificially deflated.
        if "任選" not in s:
            m = re.search(r"(?:買\s*)?(\d+)\s*(?:件|包)\s*(\d{1,2})\s*折", s)
            if m:
                qty = int(m.group(1))
                d_raw = int(m.group(2))
                factor = (d_raw / 100.0) if d_raw >= 10 else (d_raw / 10.0)
                if qty >= 1 and 0.1 <= factor <= 0.99:
                    total = qty * raw_price * factor
                    eff_pack = total / qty
                    note = _with_crosscheck(f"買{qty}件{d_raw}折（均${eff_pack:.2f}/件）", eff_pack)
                    return PromoParseResult(qty, 0, round(total, 2), round(eff_pack, 2), True, note, orig)

        # 5. 2nd item half price: "第2件半價"
        if re.search(r"第\s*2\s*(?:件|包)\s*半價", s):
            total = raw_price * 1.5
            eff_pack = total / 2.0
            note = _with_crosscheck(f"第2件半價（均${eff_pack:.2f}/件）", eff_pack)
            return PromoParseResult(2, 0, round(total, 2), round(eff_pack, 2), True, note, orig)

        # 6. Average unit price fallback
        if avg_hint is not None and avg_hint > 0:
            return PromoParseResult(
                buy_qty=1,
                free_qty=0,
                effective_total_price=round(avg_hint, 2),
                effective_pack_price=round(avg_hint, 2),
                promo_applied=True,
                promo_note=f"標示均價${avg_hint:.2f}",
                raw_promo_text=orig,
            )

        # Unrecognized promo text (preserve raw note without altering price)
        return PromoParseResult(
            buy_qty=1,
            free_qty=0,
            effective_total_price=round(raw_price, 2),
            effective_pack_price=round(raw_price, 2),
            promo_applied=False,
            promo_note=orig,
            raw_promo_text=orig,
        )
