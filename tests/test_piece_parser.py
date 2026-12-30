from pathlib import Path
import pytest

from core.piece_parser import PieceParser

LOOKUP_PATH = Path(__file__).resolve().parent.parent / "config" / "sku_piece_lookup.json"


@pytest.fixture
def parser() -> PieceParser:
    return PieceParser.from_json(LOOKUP_PATH)


@pytest.mark.parametrize(
    "title,expected_total,expected_source",
    [
        ("Huggies 天然紙尿片 L 3 X 40PC", 120, "regex_multiplier"),
        ("Natural Moony L 4包x38片 原箱", 152, "regex_multiplier"),
        ("Merries 花王 L 48片X4包", 192, "regex_multiplier"),
        ("Pampers 清新幫 L 4 x 46's", 184, "regex_multiplier"),
        ("Merries 花王 L 48’S x 3", 144, "regex_multiplier"),
        ("GOO.N 大王 L 44+2'S", 46, "regex_bonus"),
        ("GOO.N 大王 L 48+4 pcs", 52, "regex_bonus"),
        ("Pampers 一級幫 L 3 x (44+2)片", 138, "regex_multiplier_bonus"),
        ("Moony 超透氣紙尿片(大碼) 54pcs", 54, "regex_single"),
        ("PAMPERS 幫寶適一級幫紙尿片 - 大碼 46’S", 46, "regex_single"),
        ("花王紙尿片 L 原箱4包 每包48片", 192, "regex_pack_and_single"),
    ],
)
def test_piece_parsing_formats(parser: PieceParser, title: str, expected_total: int, expected_source: str):
    res = parser.parse(title)
    assert res.total_pieces == expected_total
    assert res.piece_source == expected_source
    assert not res.needs_review


def test_lookup_table_compensation_for_case_without_piece_count(parser: PieceParser):
    res = parser.parse("原箱4包 Natural Moony 有機棉紙尿片 L碼", canonical_id="moony_natural_tape_L", brand_key="moony")
    assert res.total_pieces == 4 * 38
    assert res.piece_source == "lookup_table"
    assert not res.needs_review


def test_anomaly_guard_flags_invalid_counts(parser: PieceParser):
    low = parser.parse("Pampers 試用裝 L 5片")
    assert low.needs_review
    assert "pieces_too_low" in low.review_reason

    high = parser.parse("Pampers L 10 x 50片")
    assert high.needs_review
    assert "pieces_too_high" in high.review_reason

    missing = parser.parse("Pampers 一級幫 大碼 紙尿片")
    assert missing.needs_review
    assert missing.review_reason == "pieces_not_found"
