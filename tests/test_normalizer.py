from pathlib import Path
import copy
import yaml
import pytest

from core.normalizer import DiaperNormalizer

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "settings.yaml"


@pytest.fixture
def normalizer() -> DiaperNormalizer:
    return DiaperNormalizer.from_yaml(CONFIG_PATH)


@pytest.mark.parametrize(
    "title,brand",
    [
        ("包大人 成人紙尿片 L碼 30片", "包大人"),
        ("安心寶 大碼紙尿褲 10片", "安心寶"),
        ("Topvalu 成人紙尿片 L-LL 22片", "Topvalu"),
        ("添寧 TENA 護墊 24片", "添寧"),
        ("一定妥 成人紙尿片 大碼", "一定妥"),
        ("Dr.P 幫您妥 成人紙尿片 L碼", "Dr.P"),
        ("白十字 失禁護墊 長者適用 L", "白十字"),
    ],
)
def test_adult_diapers_excluded(normalizer: DiaperNormalizer, title: str, brand: str):
    res = normalizer.normalize(title, raw_brand=brand)
    assert not res.is_valid
    assert res.rejected_reason.startswith("adult_excluded")


@pytest.mark.parametrize(
    "title,brand",
    [
        ("幫寶適 一級幫紙尿片 加大碼 XL 34片", "幫寶適"),
        ("好奇 天然紙尿片 (加加大碼) XXL 28片", "金佰利 好奇"),
        ("花王 紙尿片 (中碼) M 52片", "花王"),
        ("Moony 超透氣紙尿片(細碼) S 70片", "Moony"),
        ("Pampers 一級幫 紙尿片 L-LL 40片", "Pampers"),
        ("Merries 紙尿片 (初生) NB 76片", "Merries"),
    ],
)
def test_size_anti_misclassification(normalizer: DiaperNormalizer, title: str, brand: str):
    res = normalizer.normalize(title, raw_brand=brand)
    assert not res.is_valid
    assert "size_mismatch" in res.rejected_reason or "size_invalid_range" in res.rejected_reason


def test_ml_not_mistaken_for_size_l(normalizer: DiaperNormalizer):
    res = normalizer.normalize("Pampers 幫寶適一級幫 44片 500mL", raw_brand="Pampers")
    assert not res.is_valid
    assert res.rejected_reason == "size_unknown"


def test_valid_l_tape_diaper_accepted(normalizer: DiaperNormalizer):
    res = normalizer.normalize("PAMPERS 幫寶適一級幫紙尿片 - 大碼 46'S", raw_brand="Pampers", merchant_key="lungfung")
    assert res.is_valid
    assert res.canonical_id == "pampers_ichiban_tape_L"
    assert res.size == "L"
    assert res.diaper_type == "tape"


def test_consumer_council_real_titles(normalizer: DiaperNormalizer):
    r1 = normalizer.normalize("天然紙尿片 (大碼) 40片", raw_brand="金佰利 好奇", category_hint="紙尿片", merchant_key="wellcome")
    assert r1.is_valid and r1.canonical_id == "huggies_natural_tape_L"
    assert r1.origin_type == "hk_official"

    r2 = normalizer.normalize("紙尿片 (大碼) 48片", raw_brand="花王", category_hint="紙尿片", merchant_key="parknshop")
    assert r2.is_valid and r2.canonical_id == "merries_goodskin_tape_L"

    r3 = normalizer.normalize("超透氣紙尿片(大碼) 54片", raw_brand="Moony", category_hint="紙尿片", merchant_key="watsons")
    assert r3.is_valid and r3.canonical_id == "moony_airfit_tape_L"

    r4 = normalizer.normalize("極上守護一級幫紙尿片(大碼) 44片", raw_brand="幫寶適", category_hint="紙尿片", merchant_key="mannings")
    assert r4.is_valid and r4.canonical_id == "pampers_ichiban_tape_L"


def test_pants_excluded_by_default_and_tagged_when_enabled():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        settings = yaml.safe_load(f)

    n_default = DiaperNormalizer(settings)
    res_excl = n_default.normalize("幫寶適 一級幫拉拉褲 (大碼) 34片", raw_brand="幫寶適", category_hint="紙尿褲")
    assert not res_excl.is_valid
    assert res_excl.rejected_reason == "non_tape_pants"

    settings_pants = copy.deepcopy(settings)
    settings_pants["include_pants"] = True
    n_pants = DiaperNormalizer(settings_pants)
    res_inc = n_pants.normalize("幫寶適 一級幫拉拉褲 (大碼) 34片", raw_brand="幫寶適", category_hint="紙尿褲")
    assert res_inc.is_valid
    assert res_inc.diaper_type == "pants"
    assert res_inc.canonical_id == "pampers_ichiban_pants_L"


def test_swim_and_misc_always_excluded(normalizer: DiaperNormalizer):
    assert not normalizer.normalize("Huggies 好奇游泳紙尿褲 大碼 L 10片", raw_brand="Huggies").is_valid
    assert not normalizer.normalize("Merries 花王 嬰兒濕紙巾 54片 L", raw_brand="Merries").is_valid


def test_parallel_import_origin_detection(normalizer: DiaperNormalizer):
    res = normalizer.normalize("Natural Moony 有機棉紙尿片 L碼 38片 日本直送水貨", raw_brand="Moony", merchant_key="price_hk")
    assert res.is_valid
    assert res.canonical_id == "moony_natural_tape_L"
    assert res.origin_type == "parallel"


def test_lungfung_category_hint_does_not_reject_tape_diaper(normalizer: DiaperNormalizer):
    res = normalizer.normalize(
        "PAMPERS 幫寶適一級幫紙尿片 – 大碼 46'S",
        raw_brand="",
        category_hint="尿片／學習褲 母嬰專區 母嬰用品",
        merchant_key="lungfung",
    )
    assert res.is_valid
    assert res.canonical_id == "pampers_ichiban_tape_L"
    assert res.diaper_type == "tape"


@pytest.mark.parametrize(
    "title,brand",
    [
        ("Merries 輕鬆穿大碼 44+6片", "Merries"),
        ("HUGGIES - [原箱] 天然透氣好眠褲 大碼32片", "Huggies"),
        ("Moony - [原箱]安睡褲L(女) 大碼30片x4[平行進口]", "Moony"),
        ("GOO.N 大王 成长吸收纸尿裤拉拉裤 L 大碼 (9-14kg) 原箱3x56片", "GOO.N"),
    ],
)
def test_hk_variant_pants_keywords_excluded(normalizer: DiaperNormalizer, title: str, brand: str):
    res = normalizer.normalize(title, raw_brand=brand)
    assert not res.is_valid
    assert res.rejected_reason == "non_tape_pants"
