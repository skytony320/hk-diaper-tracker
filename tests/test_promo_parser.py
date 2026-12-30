import pytest
from core.promo_parser import PromoParser


@pytest.fixture
def parser() -> PromoParser:
    return PromoParser()


def test_bundle_fixed_total(parser: PromoParser):
    res = parser.parse(139.0, "買4件$464")
    assert res.promo_applied
    assert res.buy_qty == 4
    assert res.free_qty == 0
    assert res.effective_total_price == 464.0
    assert res.effective_pack_price == 116.0


def test_bundle_slash_format(parser: PromoParser):
    res = parser.parse(110.0, "[$630 / 6包]")
    assert res.promo_applied
    assert res.buy_qty == 6
    assert res.effective_total_price == 630.0
    assert res.effective_pack_price == 105.0


def test_buy_n_save_amount(parser: PromoParser):
    # Real Consumer Council format: 買2件慳$60.00
    res = parser.parse(169.0, "買2件慳$60.00")
    assert res.promo_applied
    assert res.buy_qty == 2
    assert res.effective_total_price == 278.0
    assert res.effective_pack_price == 139.0


def test_buy_a_get_b_free(parser: PromoParser):
    res = parser.parse(120.0, "買2送1")
    assert res.promo_applied
    assert res.buy_qty == 2
    assert res.free_qty == 1
    assert res.effective_total_price == 240.0
    assert res.effective_pack_price == 80.0

    res2 = parser.parse(150.0, "買1件送1件")
    assert res2.buy_qty == 1
    assert res2.free_qty == 1
    assert res2.effective_total_price == 150.0
    assert res2.effective_pack_price == 75.0


def test_multi_buy_percentage_discount(parser: PromoParser):
    res = parser.parse(100.0, "2件9折")
    assert res.promo_applied
    assert res.buy_qty == 2
    assert res.effective_total_price == 180.0
    assert res.effective_pack_price == 90.0

    res2 = parser.parse(100.0, "買2件85折")
    assert res2.effective_total_price == 170.0
    assert res2.effective_pack_price == 85.0


def test_second_item_half_price(parser: PromoParser):
    res = parser.parse(100.0, "第2件半價")
    assert res.promo_applied
    assert res.buy_qty == 2
    assert res.effective_total_price == 150.0
    assert res.effective_pack_price == 75.0


def test_average_price_fallback(parser: PromoParser):
    res = parser.parse(149.0, "每件平均$116")
    assert res.promo_applied
    assert res.effective_pack_price == 116.0
