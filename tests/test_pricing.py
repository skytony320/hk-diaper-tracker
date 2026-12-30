from pathlib import Path
import pytest

from core.pricing import PricingEngine
from scrapers.base import RawListing

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


@pytest.fixture
def engine() -> PricingEngine:
    return PricingEngine.from_config_dir(CONFIG_DIR)


def test_hktvmall_shipping_tiers(engine: PricingEngine):
    # O2O always $0
    fee, reached, gap, _ = engine.calculate_shipping("hktvmall", 120.0, hktv_tier="o2o")
    assert fee == 0.0 and reached is True and gap == 0.0

    # Standard threshold $288
    fee, reached, gap, _ = engine.calculate_shipping("hktvmall", 200.0, hktv_tier="standard")
    assert fee == 40.0 and reached is False and gap == 88.0

    # VIP threshold $188
    fee, reached, gap, _ = engine.calculate_shipping("hktvmall", 200.0, hktv_tier="vip")
    assert fee == 0.0 and reached is True and gap == 0.0

    # Gold VIP threshold $88
    fee, reached, gap, _ = engine.calculate_shipping("hktvmall", 90.0, hktv_tier="gold_vip")
    assert fee == 0.0 and reached is True and gap == 0.0


def test_wellcome_and_parknshop_shipping_gap(engine: PricingEngine):
    fee, reached, gap, _ = engine.calculate_shipping("wellcome", 200.0)
    assert fee == 50.0 and reached is False and gap == 300.0

    fee, reached, gap, _ = engine.calculate_shipping("parknshop", 410.0)
    assert fee == 0.0 and reached is True and gap == 0.0


def test_multibuy_promo_unit_price_calculation(engine: PricingEngine):
    listing = RawListing(
        source="consumer_council",
        tier=1,
        merchant_key="wellcome",
        merchant_name="惠康 Wellcome",
        raw_title="紙尿片 (大碼) 48片",
        raw_brand="花王",
        raw_price=125.0,
        raw_promo_text="買2件$200.00",
        category_hint="紙尿片",
        in_stock=True,
    )
    item = engine.process_listing(listing)
    assert item is not None
    assert not item.needs_review
    assert item.effective_total_price == 200.0
    assert item.total_pieces == 96
    assert item.unit_price_pure == pytest.approx(200.0 / 96, rel=1e-3)
    assert item.free_shipping_reached is False
    assert item.free_shipping_gap == 300.0
    assert item.unit_price_delivered == pytest.approx(250.0 / 96, rel=1e-3)


def test_price_hk_has_no_delivered_price(engine: PricingEngine):
    listing = RawListing(
        source="price_hk",
        tier=2,
        merchant_key="price_hk",
        merchant_name="Price.com.hk",
        raw_title="Merries 花王紙尿片 L碼 54片 水貨",
        raw_brand="Merries",
        raw_price=95.0,
        raw_promo_text="",
        in_stock=True,
    )
    item = engine.process_listing(listing)
    assert item is not None
    assert item.origin_type == "parallel"
    assert item.unit_price_delivered is None
    assert "自取" in item.shipping_note
