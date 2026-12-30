from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Optional

from core.normalizer import DiaperNormalizer
from core.piece_parser import PieceParser
from core.promo_parser import PromoParser
from scrapers.base import RawListing


@dataclass
class PricedItem:
    source: str
    tier: int
    merchant_key: str
    merchant_name: str
    canonical_id: str
    brand_key: str
    brand_display: str
    series_key: str
    series_display: str
    diaper_type: str
    size: str
    pack_type: str
    origin_type: str
    raw_title: str
    raw_price: float
    raw_regular_price: Optional[float]
    buy_qty: int
    free_qty: int
    effective_total_price: float
    effective_pack_price: float
    total_pieces: Optional[int]
    pieces_per_pack: Optional[int]
    piece_source: str
    unit_price_pure: Optional[float]
    shipping_fee_applied: Optional[float]
    unit_price_delivered: Optional[float]
    free_shipping_reached: Optional[bool]
    free_shipping_gap: Optional[float]
    shipping_note: str
    delivery_mode: str
    promo_text: str
    promo_note: str
    in_stock: bool
    url: str
    needs_review: bool
    review_reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PricingEngine:
    """Combines normalization, piece parsing, promo折算, and HK shipping cost calculation."""

    def __init__(
        self,
        normalizer: DiaperNormalizer,
        piece_parser: PieceParser,
        promo_parser: PromoParser,
        shipping_rules: dict[str, Any],
        min_unit_price: float = 0.50,
        max_unit_price: float = 10.00,
    ):
        self.normalizer = normalizer
        self.piece_parser = piece_parser
        self.promo_parser = promo_parser
        self.shipping_rules = shipping_rules
        self.min_unit_price = min_unit_price
        self.max_unit_price = max_unit_price

    @classmethod
    def from_config_dir(cls, config_dir: str | Path) -> "PricingEngine":
        cdir = Path(config_dir)
        normalizer = DiaperNormalizer.from_yaml(cdir / "settings.yaml")
        bounds = normalizer.settings.get("anomaly_bounds", {})
        piece_parser = PieceParser.from_json(
            cdir / "sku_piece_lookup.json",
            min_single_pack_pieces=int(bounds.get("min_single_pack_pieces", 15)),
            max_total_pieces=int(bounds.get("max_total_pieces", 400)),
        )
        promo_parser = PromoParser()
        with open(cdir / "shipping_rules.json", "r", encoding="utf-8") as f:
            shipping_rules = json.load(f)
        return cls(
            normalizer=normalizer,
            piece_parser=piece_parser,
            promo_parser=promo_parser,
            shipping_rules=shipping_rules,
            min_unit_price=float(bounds.get("min_unit_price", 0.50)),
            max_unit_price=float(bounds.get("max_unit_price", 10.00)),
        )

    def calculate_shipping(
        self,
        merchant_key: str,
        order_total: float,
        hktv_tier: str = "standard",
        delivery_mode: str = "standard",
    ) -> tuple[Optional[float], Optional[bool], Optional[float], str]:
        """Return (shipping_fee, free_shipping_reached, gap, note)."""
        rule = self.shipping_rules.get(merchant_key)
        if not rule:
            return None, None, None, "運費未設定"

        note = str(rule.get("note", ""))
        if delivery_mode == "merchant_delivery" and merchant_key == "hktvmall":
            note = f"商戶派送（獨立計運費）；{note}"

        if merchant_key == "hktvmall" and "tiers" in rule:
            tiers = rule["tiers"]
            threshold = float(tiers.get(hktv_tier, rule.get("delivery_threshold", 288)))
            fee = 0.0 if hktv_tier == "o2o" else float(rule.get("delivery_fee", 40))
            if order_total >= threshold:
                return 0.0, True, 0.0, note
            return fee, False, round(threshold - order_total, 2), note

        threshold = rule.get("delivery_threshold")
        fee = rule.get("delivery_fee")
        if threshold is None or fee is None:
            return None, None, None, note

        threshold_f = float(threshold)
        fee_f = float(fee)
        if order_total >= threshold_f:
            return 0.0, True, 0.0, note
        return fee_f, False, round(threshold_f - order_total, 2), note

    def process_listing(self, listing: RawListing) -> Optional[PricedItem]:
        """Return PricedItem if listing passes brand/size/exclusion filters, else None."""
        if listing.raw_price is None or listing.raw_price <= 0:
            return None

        norm = self.normalizer.normalize(
            raw_title=listing.raw_title,
            raw_brand=listing.raw_brand,
            category_hint=listing.category_hint,
            merchant_key=listing.merchant_key,
            variant_title=listing.variant_title,
            origin_hint=listing.origin_hint,
        )
        if not norm.is_valid or not norm.canonical_id:
            return None

        # Parse pieces from raw_title + variant_title
        piece_title = f"{listing.raw_title} {listing.variant_title}".strip()
        piece_res = self.piece_parser.parse(
            piece_title,
            canonical_id=norm.canonical_id,
            brand_key=norm.brand_key,
        )

        # Parse promo text; also check bundle hints in title when promo_text is empty (e.g. Saving Store "[$630 / 6包]")
        promo_source_text = listing.raw_promo_text.strip()
        if not promo_source_text and listing.extra.get("bundle_hint"):
            promo_source_text = str(listing.extra["bundle_hint"])
        promo_res = self.promo_parser.parse(listing.raw_price, promo_source_text)

        # If promo specifies a multi-buy on a single listing (e.g. 買2件$200 on 48pc), multiply pieces accordingly
        promo_multiplier = promo_res.buy_qty + promo_res.free_qty
        effective_total_pieces: Optional[int] = None
        if piece_res.total_pieces is not None:
            effective_total_pieces = piece_res.total_pieces * promo_multiplier

        needs_review = piece_res.needs_review
        review_reason = piece_res.review_reason

        unit_price_pure: Optional[float] = None
        if effective_total_pieces and effective_total_pieces > 0:
            unit_price_pure = round(promo_res.effective_total_price / effective_total_pieces, 4)
            if unit_price_pure < self.min_unit_price or unit_price_pure > self.max_unit_price:
                needs_review = True
                review_reason = (
                    f"{review_reason};unit_price_out_of_bounds:{unit_price_pure:.2f}"
                    if review_reason
                    else f"unit_price_out_of_bounds:{unit_price_pure:.2f}"
                )
        else:
            needs_review = True
            if not review_reason:
                review_reason = "pieces_not_found"

        shipping_fee, free_reached, gap, ship_note = self.calculate_shipping(
            merchant_key=listing.merchant_key,
            order_total=promo_res.effective_total_price,
            hktv_tier="standard",
            delivery_mode=listing.delivery_mode,
        )

        unit_price_delivered: Optional[float] = None
        if (
            shipping_fee is not None
            and effective_total_pieces
            and effective_total_pieces > 0
        ):
            unit_price_delivered = round(
                (promo_res.effective_total_price + shipping_fee) / effective_total_pieces,
                4,
            )

        return PricedItem(
            source=listing.source,
            tier=listing.tier,
            merchant_key=listing.merchant_key,
            merchant_name=listing.merchant_name,
            canonical_id=norm.canonical_id,
            brand_key=norm.brand_key or "",
            brand_display=norm.brand_display,
            series_key=norm.series_key or "",
            series_display=norm.series_display,
            diaper_type=norm.diaper_type,
            size=norm.size or "L",
            pack_type=norm.pack_type,
            origin_type=norm.origin_type,
            raw_title=f"{listing.raw_title} {listing.variant_title}".strip() if listing.variant_title and listing.variant_title != "Default Title" else listing.raw_title,
            raw_price=round(float(listing.raw_price), 2),
            raw_regular_price=round(float(listing.raw_regular_price), 2) if listing.raw_regular_price else None,
            buy_qty=promo_res.buy_qty,
            free_qty=promo_res.free_qty,
            effective_total_price=round(promo_res.effective_total_price, 2),
            effective_pack_price=round(promo_res.effective_pack_price, 2),
            total_pieces=effective_total_pieces,
            pieces_per_pack=piece_res.pieces_per_pack,
            piece_source=piece_res.piece_source,
            unit_price_pure=unit_price_pure,
            shipping_fee_applied=shipping_fee,
            unit_price_delivered=unit_price_delivered,
            free_shipping_reached=free_reached,
            free_shipping_gap=gap,
            shipping_note=ship_note,
            delivery_mode=listing.delivery_mode,
            promo_text=listing.raw_promo_text,
            promo_note=promo_res.promo_note,
            in_stock=bool(listing.in_stock),
            url=listing.url,
            needs_review=needs_review,
            review_reason=review_reason,
        )
