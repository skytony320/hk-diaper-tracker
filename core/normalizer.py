from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml


def normalize_text(text: str) -> str:
    """Normalize full-width characters, smart quotes, and multiplication symbols."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text))
    s = s.replace("’", "'").replace("‘", "'").replace("′", "'").replace("`", "'")
    s = s.replace("×", "x").replace("✕", "x").replace("✖", "x").replace("＊", "*")
    s = re.sub(r"\s+", " ", s).strip()
    return s


@dataclass
class CanonicalProduct:
    canonical_id: Optional[str]
    brand_key: Optional[str]
    brand_display: str
    series_key: Optional[str]
    series_display: str
    diaper_type: str  # "tape" | "pants" | "unknown"
    size: Optional[str]
    pack_type: str  # "single" | "case"
    origin_type: str  # "hk_official" | "parallel" | "unknown"
    is_valid: bool
    rejected_reason: str = ""


class DiaperNormalizer:
    """Strict filter & canonical mapper for Hong Kong baby diapers."""

    def __init__(self, settings: dict[str, Any]):
        self.settings = settings
        self.target_sizes = [s.upper() for s in settings.get("target_sizes", ["L"])]
        self.include_pants = bool(settings.get("include_pants", False))
        self.brands: dict[str, Any] = settings.get("brands", {})
        exclusions = settings.get("exclusions", {})
        self.adult_keywords = [normalize_text(k).lower() for k in exclusions.get("adult", [])]
        self.pants_keywords = [normalize_text(k).lower() for k in exclusions.get("pants", [])]
        self.swim_keywords = [normalize_text(k).lower() for k in exclusions.get("swim", [])]
        self.misc_keywords = [normalize_text(k).lower() for k in exclusions.get("misc", [])]
        self.official_merchants = set(settings.get("official_hk_merchants", []))

    @classmethod
    def from_yaml(cls, path: str | Path) -> "DiaperNormalizer":
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return cls(data)

    def _reject(self, reason: str, diaper_type: str = "unknown", size: Optional[str] = None) -> CanonicalProduct:
        return CanonicalProduct(
            canonical_id=None,
            brand_key=None,
            brand_display="",
            series_key=None,
            series_display="",
            diaper_type=diaper_type,
            size=size,
            pack_type="single",
            origin_type="unknown",
            is_valid=False,
            rejected_reason=reason,
        )

    def _detect_size(self, text_norm: str) -> Optional[str]:
        """Strictly detect baby diaper size, avoiding XL/XXL/L-LL/mL false positives."""
        upper = text_norm.upper()

        # Adult / ambiguous range sizes MUST be rejected before single-letter matching
        if re.search(r"\b(?:L\s*[-~/]\s*LL|M\s*[-~/]\s*L|S\s*[-~/]\s*M|LL\s*[-~/]\s*3L|L\s*[-~/]\s*XL)\b", upper):
            return "INVALID_RANGE"
        if re.search(r"(?<![A-Z0-9])LL(?![A-Z0-9])", upper):
            return "INVALID_RANGE"

        # Largest sizes first so 大碼 never matches 加大碼 or 加加大碼
        if re.search(r"加加大碼|加加大|XXXL|3XL|XXL", upper):
            return "XXL"
        if re.search(r"加大碼|特大碼|超大碼|加大|\bXL\b|(?<![A-Z0-9])XL(?![A-Z0-9])", upper):
            return "XL"
        if re.search(r"初生\s*0\s*碼|初生|新生兒|新生|NEW\s*BORN|(?<![A-Z0-9])NB(?![A-Z0-9])", upper):
            return "NB"
        if re.search(r"中碼|(?<![A-Z0-9])M\s*碼|SIZE\s*M(?![A-Z0-9])|M\s*SIZE", upper):
            return "M"
        if re.search(r"細碼|小碼|(?<![A-Z0-9])S\s*碼|SIZE\s*S(?![A-Z0-9])|S\s*SIZE", upper):
            return "S"
        if re.search(r"大碼|(?<![A-Z0-9])L\s*碼|SIZE\s*L(?![A-Z0-9])|L\s*SIZE", upper):
            return "L"

        # Fallback isolated token matching (carefully excluding mL, 1L, cm, 46'S, PCS)
        cleaned = re.sub(r"\d+\s*(?:ML|L|CM|MM|KG|G|OZ|PCS|PC|'S)\b", " ", upper)
        cleaned = re.sub(r"\b\d+'\s*S\b", " ", cleaned)
        cleaned = re.sub(r"\b(?:PCS|PC|SLIM|PACK|PACKS|PLUS|SOFT|PULL)\b", " ", cleaned)

        if re.search(r"(?<![A-Z0-9\-])L(?![A-Z0-9\-])", cleaned):
            return "L"
        if re.search(r"(?<![A-Z0-9\-])M(?![A-Z0-9\-])", cleaned):
            return "M"
        if re.search(r"(?<![A-Z0-9\-])S(?![A-Z0-9\-])", cleaned):
            return "S"

        return None

    def _match_brand_and_series(self, title_norm: str, brand_norm: str) -> tuple[Optional[str], str, Optional[str], str]:
        combined_lower = f"{brand_norm} {title_norm}".lower()
        title_lower = title_norm.lower()

        matched_brand_key: Optional[str] = None
        for bkey, bcfg in self.brands.items():
            for alias in bcfg.get("aliases", []):
                al = normalize_text(alias).lower()
                if not al:
                    continue
                if re.isascii(al) if hasattr(re, "isascii") else all(ord(c) < 128 for c in al):
                    if re.search(rf"(?<![a-z0-9]){re.escape(al)}(?![a-z0-9])", combined_lower):
                        matched_brand_key = bkey
                        break
                else:
                    if al in combined_lower:
                        matched_brand_key = bkey
                        break
            if matched_brand_key:
                break

        if not matched_brand_key:
            return None, "", None, ""

        bcfg = self.brands[matched_brand_key]
        brand_display = bcfg.get("display_name", matched_brand_key)
        series_map: dict[str, Any] = bcfg.get("series", {})
        default_series = bcfg.get("default_series")

        matched_series_key: Optional[str] = None
        for skey, scfg in series_map.items():
            if skey == default_series:
                continue
            for kw in scfg.get("keywords", []):
                kl = normalize_text(kw).lower()
                if kl and kl in title_lower:
                    matched_series_key = skey
                    break
            if matched_series_key:
                break

        if not matched_series_key:
            matched_series_key = default_series or (next(iter(series_map.keys())) if series_map else "standard")

        series_display = series_map.get(matched_series_key, {}).get("display_name", matched_series_key)
        return matched_brand_key, brand_display, matched_series_key, series_display

    def _detect_pack_type(self, combined_norm: str) -> str:
        lower = combined_norm.lower()
        if re.search(r"原箱|箱裝|整箱|箱\s*裝|case\s*pack|carton|\bcase\b", lower):
            return "case"
        if re.search(r"\b\d+\s*x\s*\d+\b|\d+\s*(?:包|袋|盒)\s*x\s*\d+|\d+\s*(?:片|枚|pcs?|'s)\s*x\s*\d+", lower):
            return "case"
        # Multi-pack bundles like "4包", "6包", "3包裝" (excluding single "1包")
        m = re.search(r"(\d+)\s*包", lower)
        if m and int(m.group(1)) >= 2:
            return "case"
        return "single"

    def _detect_origin_type(
        self,
        combined_norm: str,
        merchant_key: str,
        origin_hint: Optional[str] = None,
    ) -> str:
        if origin_hint in ("hk_official", "parallel"):
            return origin_hint
        lower = combined_norm.lower()
        if re.search(r"水貨|平行進口|平行|日本直送|日版直送|日本內銷版直送|平行輸入", lower):
            return "parallel"
        if re.search(r"香港行貨|行貨|官方旗艦|香港官方|原廠行貨", lower):
            return "hk_official"
        if merchant_key in self.official_merchants:
            return "hk_official"
        return "unknown"

    def normalize(
        self,
        raw_title: str,
        raw_brand: str = "",
        category_hint: str = "",
        merchant_key: str = "",
        variant_title: str = "",
        origin_hint: Optional[str] = None,
    ) -> CanonicalProduct:
        title_norm = normalize_text(f"{raw_title} {variant_title}".strip())
        brand_norm = normalize_text(raw_brand)
        cat_norm = normalize_text(category_hint)
        combined = f"{brand_norm} {title_norm} {cat_norm}".strip()
        combined_lower = combined.lower()

        # 1. Adult exclusion blacklist
        for kw in self.adult_keywords:
            if kw and kw in combined_lower:
                return self._reject(f"adult_excluded:{kw}")

        # 2. Misc exclusion blacklist
        for kw in self.misc_keywords:
            if kw and kw in combined_lower:
                return self._reject(f"misc_excluded:{kw}")

        # 3. Swim diapers always excluded
        for kw in self.swim_keywords:
            if kw and kw in combined_lower:
                return self._reject(f"swim_excluded:{kw}")

        # 4. Tape vs Pants classification (check title_norm only + exact category column '紙尿褲' to avoid false positives like WooCommerce category '尿片／學習褲')
        title_lower = title_norm.lower()
        is_pants = cat_norm == "紙尿褲"
        if not is_pants:
            for kw in self.pants_keywords:
                if kw and kw in title_lower:
                    is_pants = True
                    break

        diaper_type = "pants" if is_pants else "tape"
        if is_pants and not self.include_pants:
            return self._reject("non_tape_pants", diaper_type="pants")

        # 5. Brand & series whitelist
        brand_key, brand_display, series_key, series_display = self._match_brand_and_series(title_norm, brand_norm)
        if not brand_key:
            return self._reject("non_whitelisted_brand", diaper_type=diaper_type)

        # 6. Strict size detection
        size = self._detect_size(title_norm)
        if not size:
            return self._reject("size_unknown", diaper_type=diaper_type)
        if size == "INVALID_RANGE":
            return self._reject("size_invalid_range", diaper_type=diaper_type, size=size)
        if size not in self.target_sizes:
            return self._reject(f"size_mismatch:{size}", diaper_type=diaper_type, size=size)

        # 7. Pack type & origin type
        pack_type = self._detect_pack_type(title_norm)
        origin_type = self._detect_origin_type(f"{title_norm} {brand_norm}", merchant_key, origin_hint=origin_hint)

        canonical_id = f"{brand_key}_{series_key}_{diaper_type}_{size}"
        return CanonicalProduct(
            canonical_id=canonical_id,
            brand_key=brand_key,
            brand_display=brand_display,
            series_key=series_key,
            series_display=series_display,
            diaper_type=diaper_type,
            size=size,
            pack_type=pack_type,
            origin_type=origin_type,
            is_valid=True,
            rejected_reason="",
        )
