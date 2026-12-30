from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from core.normalizer import normalize_text


@dataclass
class PieceParseResult:
    total_pieces: Optional[int]
    packs_in_listing: int
    pieces_per_pack: Optional[int]
    piece_source: str  # regex_multiplier_bonus | regex_multiplier | regex_bonus | regex_pack_and_single | regex_single | lookup_table | missing
    needs_review: bool
    review_reason: str = ""


class PieceParser:
    """Multi-stage diaper piece count parser with lookup-table fallback and anomaly guards."""

    def __init__(
        self,
        lookup_data: Optional[dict[str, Any]] = None,
        min_single_pack_pieces: int = 15,
        max_total_pieces: int = 400,
    ):
        lookup = lookup_data or {}
        self.by_canonical_id: dict[str, int] = lookup.get("by_canonical_id", {})
        self.by_brand_fallback: dict[str, int] = lookup.get("by_brand_fallback_L", {})
        self.min_single_pack_pieces = min_single_pack_pieces
        self.max_total_pieces = max_total_pieces

    @classmethod
    def from_json(
        cls,
        path: str | Path,
        min_single_pack_pieces: int = 15,
        max_total_pieces: int = 400,
    ) -> "PieceParser":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls(data, min_single_pack_pieces=min_single_pack_pieces, max_total_pieces=max_total_pieces)

    def _validate(
        self,
        total: Optional[int],
        packs: int,
        per_pack: Optional[int],
        source: str,
    ) -> PieceParseResult:
        if total is None or total <= 0:
            return PieceParseResult(None, packs, per_pack, source, True, "pieces_not_found")
        if packs == 1 and total < self.min_single_pack_pieces:
            return PieceParseResult(total, packs, per_pack, source, True, f"pieces_too_low:{total}")
        if total > self.max_total_pieces:
            return PieceParseResult(total, packs, per_pack, source, True, f"pieces_too_high:{total}")
        return PieceParseResult(total, packs, per_pack, source, False, "")

    def _extract_pack_count(self, text_norm: str) -> Optional[int]:
        patterns = [
            r"原箱\s*(\d+)\s*(?:包|袋|盒)",
            r"\[\s*\$\s*\d+(?:\.\d+)?\s*/\s*(\d+)\s*(?:包|袋|件)\s*\]",
            r"\$\s*\d+(?:\.\d+)?\s*/\s*(\d+)\s*(?:包|袋)",
            r"(\d+)\s*包裝",
            r"(\d+)\s*包\s*(?:裝|組|套裝|原箱)?",
            r"(\d+)\s*袋裝",
        ]
        for pat in patterns:
            m = re.search(pat, text_norm, re.IGNORECASE)
            if m:
                n = int(m.group(1))
                if 2 <= n <= 12:
                    return n
        return None

    def parse(
        self,
        raw_title: str,
        canonical_id: Optional[str] = None,
        brand_key: Optional[str] = None,
    ) -> PieceParseResult:
        s = normalize_text(raw_title)

        # Priority 1: Multiplier + Bonus, e.g. "3 x (44+2)片", "4包 x (48+4)'S", "(44+2)片 x 3"
        m = re.search(
            r"(\d+)\s*(?:包|袋|盒)?\s*[x\*]\s*\(\s*(\d+)\s*\+\s*(\d+)\s*\)\s*(?:片裝|片|枚|pcs?|'s)?",
            s,
            re.IGNORECASE,
        )
        if m:
            packs, a, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
            per_pack = a + b
            if 1 <= packs <= 12 and per_pack >= 10:
                return self._validate(packs * per_pack, packs, per_pack, "regex_multiplier_bonus")

        m = re.search(
            r"\(\s*(\d+)\s*\+\s*(\d+)\s*\)\s*(?:片裝|片|枚|pcs?|'s)?\s*[x\*]\s*(\d+)\s*(?:包|袋|盒)?",
            s,
            re.IGNORECASE,
        )
        if m:
            a, b, packs = int(m.group(1)), int(m.group(2)), int(m.group(3))
            per_pack = a + b
            if 1 <= packs <= 12 and per_pack >= 10:
                return self._validate(packs * per_pack, packs, per_pack, "regex_multiplier_bonus")

        # Priority 2: Multiplier case pack, e.g. "3 X 40PC", "4包x38片", "48片X4包", "4 x 46's", "48'S x 3"
        unit = r"(?:片裝|片|枚|pcs?|'s)"
        m = re.search(rf"(\d+)\s*(?:包|袋|盒)?\s*[x\*]\s*(\d+)\s*{unit}", s, re.IGNORECASE)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            packs, per_pack = (a, b) if a <= b else (b, a)
            return self._validate(packs * per_pack, packs, per_pack, "regex_multiplier")

        m = re.search(rf"(\d+)\s*{unit}\s*[x\*]\s*(\d+)\s*(?:包|袋|盒)?", s, re.IGNORECASE)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            packs, per_pack = (a, b) if a <= b else (b, a)
            return self._validate(packs * per_pack, packs, per_pack, "regex_multiplier")

        # Priority 3: Bonus single pack, e.g. "44+2片", "44+2'S", "48+4 pcs"
        m = re.search(rf"(\d+)\s*\+\s*(\d+)\s*{unit}", s, re.IGNORECASE)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            per_pack = a + b
            pack_count = self._extract_pack_count(s) or 1
            src = "regex_pack_and_single" if pack_count > 1 else "regex_bonus"
            return self._validate(pack_count * per_pack, pack_count, per_pack, src)

        # Priority 4: Standard single pack (possibly combined with separate pack count like "原箱4包 每包44片")
        m = re.search(rf"(\d+)\s*{unit}", s, re.IGNORECASE)
        if m:
            per_pack = int(m.group(1))
            pack_count = self._extract_pack_count(s) or 1
            src = "regex_pack_and_single" if pack_count > 1 else "regex_single"
            return self._validate(pack_count * per_pack, pack_count, per_pack, src)

        # Priority 5: Lookup-table compensation when title lacks pieces-per-pack
        pack_count = self._extract_pack_count(s)
        std_pieces = None
        if canonical_id and canonical_id in self.by_canonical_id:
            std_pieces = int(self.by_canonical_id[canonical_id])
        elif brand_key and brand_key in self.by_brand_fallback:
            std_pieces = int(self.by_brand_fallback[brand_key])

        if pack_count and std_pieces:
            return self._validate(pack_count * std_pieces, pack_count, std_pieces, "lookup_table")

        if re.search(r"原箱|箱裝|整箱|carton", s, re.IGNORECASE):
            return PieceParseResult(None, 1, None, "missing", True, "case_pack_count_unknown")

        return PieceParseResult(None, 1, None, "missing", True, "pieces_not_found")
