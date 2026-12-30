from core.analytics import classify_deal


def test_deal_classification():
    code, badge = classify_deal(unit_price=1.80, target_price=2.00, atl_price=1.80)
    assert code == "atl_deal" and "歷史新低" in badge

    code, badge = classify_deal(unit_price=1.95, target_price=2.00, atl_price=1.70)
    assert code == "great_deal" and "囤貨" in badge

    code, badge = classify_deal(unit_price=2.20, target_price=2.00, atl_price=1.70)
    assert code == "normal" and "正常市價" in badge

    code, badge = classify_deal(unit_price=2.80, target_price=2.00, atl_price=1.70)
    assert code == "expensive" and "偏貴" in badge
