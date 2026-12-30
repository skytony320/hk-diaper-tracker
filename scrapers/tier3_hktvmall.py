from __future__ import annotations

import json
import random
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from bs4 import BeautifulSoup

from scrapers.base import BaseScraper, RawListing, ScraperResult, launch_playwright_browser


class HKTVmallScraper(BaseScraper):
    """Tier 3: Watchlist-driven HKTVmall scraper (Playwright Network Interception on keyword-search-server -> DOM .price fallback)."""

    source = "hktvmall"
    display_name = "HKTVmall"
    tier = 3
    base_url = "https://www.hktvmall.com"

    def __init__(self, watchlist_path: str | Path, max_keywords: int = 5):
        self.watchlist_path = Path(watchlist_path)
        self.max_keywords = max_keywords

    def _load_watchlist(self) -> dict[str, Any]:
        with open(self.watchlist_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("hktvmall", {})

    def _parse_price_list(self, price_list: list[dict[str, Any]]) -> tuple[Optional[float], Optional[float]]:
        """Extract (selling_price, original_buy_price) from HKTVmall priceList."""
        buy_price: Optional[float] = None
        discount_price: Optional[float] = None
        for p in price_list or []:
            if not isinstance(p, dict):
                continue
            level = str(p.get("membershipLevel") or "NORMAL").upper()
            if level not in ("NORMAL", ""):
                continue
            ptype = str(p.get("priceType") or "").upper()
            try:
                val = float(p.get("value") or 0)
            except (ValueError, TypeError):
                continue
            if val <= 0:
                continue
            if ptype == "DISCOUNT" and (discount_price is None or val < discount_price):
                discount_price = val
            elif ptype == "BUY" and buy_price is None:
                buy_price = val
        selling = discount_price if discount_price is not None else buy_price
        return selling, buy_price

    def _extract_from_json_payload(self, payload: Any) -> list[RawListing]:
        listings: list[RawListing] = []
        raw_hits: list[dict[str, Any]] = []

        if isinstance(payload, dict):
            if "results" in payload and isinstance(payload["results"], list):
                for r in payload["results"]:
                    if isinstance(r, dict) and isinstance(r.get("hits"), list):
                        raw_hits.extend([h for h in r["hits"] if isinstance(h, dict)])
            elif isinstance(payload.get("hits"), list):
                raw_hits.extend([h for h in payload["hits"] if isinstance(h, dict)])

        for h in raw_hits:
            # HKTVmall wraps product data inside hit["source"]
            src = h.get("source") if isinstance(h.get("source"), dict) else h
            title = str(src.get("nameZh") or src.get("name") or src.get("title") or "").strip()
            brand = str(src.get("brandZh") or src.get("brand") or "").strip()
            packing_spec = str(src.get("packingSpecZh") or "").strip()
            if packing_spec and packing_spec not in title:
                full_title = f"{title} ({packing_spec})"
            else:
                full_title = title

            price_val, reg_price_val = self._parse_price_list(src.get("priceList") or [])
            if not title or not price_val or price_val <= 0:
                continue

            code = str(src.get("code") or "").strip()
            url_zh = str(src.get("urlZh") or src.get("url") or "").strip()
            if url_zh:
                full_url = url_zh if url_zh.startswith("http") else f"{self.base_url}{url_zh}"
            elif code:
                full_url = f"{self.base_url}/hktv/zh/main/p/{code}"
            else:
                full_url = self.base_url

            store_name = str(src.get("storeNameZh") or "").strip()
            store_type = str(src.get("storeType") or "").lower()
            delivery_mode_code = str(src.get("deliveryModeCode") or "").lower()
            if "merchant" in store_type or "merchant" in delivery_mode_code:
                delivery_mode = "merchant_delivery"
            else:
                delivery_mode = "hktvmall_delivery"

            in_stock = True
            if src.get("hasStock") is False:
                in_stock = False
            elif isinstance(src.get("stock"), dict) and src["stock"].get("stockLevelStatus") == "outOfStock":
                in_stock = False

            origin_hint: Optional[str] = None
            if any(k in title for k in ("水貨", "平行進口", "平行輸入")):
                origin_hint = "parallel"
            elif any(k in f"{title} {store_name}" for k in ("香港官方旗艦店", "官方旗艦", "原裝正貨", "香港行貨")):
                origin_hint = "hk_official"

            promo_parts: list[str] = []
            if reg_price_val and reg_price_val > price_val:
                promo_parts.append(f"原價${reg_price_val:.0f}")
            for pk in ("promotionTextZh", "thresholdPromotionZh", "buyMoreSaveMoreZh"):
                raw_val = src.get(pk)
                if isinstance(raw_val, dict):
                    txt = str(raw_val.get("description") or raw_val.get("name") or raw_val.get("label") or "").strip()
                elif isinstance(raw_val, list):
                    txt = "；".join(
                        str(x.get("description") or x.get("name") or "").strip() if isinstance(x, dict) else str(x).strip()
                        for x in raw_val
                        if x
                    ).strip()
                else:
                    txt = str(raw_val or "").strip()
                if txt and txt not in promo_parts:
                    promo_parts.append(txt)
            if store_name:
                promo_parts.append(store_name)

            # Keep HKTVmall promo text intact for display; PromoParser skips cross-category "任選" discounts
            raw_promo = " · ".join(promo_parts)

            listings.append(
                RawListing(
                    source=self.source,
                    tier=self.tier,
                    merchant_key="hktvmall",
                    merchant_name="HKTVmall",
                    raw_title=full_title,
                    raw_brand=brand,
                    raw_price=price_val,
                    raw_regular_price=reg_price_val,
                    raw_promo_text=raw_promo,
                    in_stock=in_stock,
                    url=full_url,
                    origin_hint=origin_hint,
                    delivery_mode=delivery_mode,
                    extra={"hktv_code": code, "store_name": store_name, "via": "network_json"},
                )
            )
        return listings

    def _parse_dom(self, html_text: str) -> list[RawListing]:
        """Fallback DOM parser using exact .price selector (never min() over full card text!)."""
        soup = BeautifulSoup(html_text, "lxml")
        listings: list[RawListing] = []
        cards = soup.select("div.product-brief, span.product-brief-wrapper")
        for card in cards:
            link = card.select_one("a[href*='/p/']")
            href = str(link.get("href") or "") if link else ""
            title_el = card.select_one(".brand-product-name")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title:
                continue

            price_el = card.select_one(".price")
            if not price_el:
                continue
            pm = re.search(r"\$\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", price_el.get_text(" ", strip=True))
            if not pm:
                continue
            price = float(pm.group(1).replace(",", ""))
            if price <= 0:
                continue

            card_text = card.get_text(" ", strip=True)
            delivery_mode = "merchant_delivery" if "商戶派送" in card_text else "hktvmall_delivery"
            full_url = href if href.startswith("http") else (f"{self.base_url}{href}" if href else self.base_url)

            origin_hint: Optional[str] = None
            if any(k in title for k in ("水貨", "平行進口")):
                origin_hint = "parallel"
            elif any(k in card_text for k in ("香港官方旗艦店", "官方旗艦", "原裝正貨")):
                origin_hint = "hk_official"

            listings.append(
                RawListing(
                    source=self.source,
                    tier=self.tier,
                    merchant_key="hktvmall",
                    merchant_name="HKTVmall",
                    raw_title=title,
                    raw_brand="",
                    raw_price=price,
                    in_stock=("暫時缺貨" not in card_text and "售罄" not in card_text),
                    url=full_url,
                    origin_hint=origin_hint,
                    delivery_mode=delivery_mode,
                    extra={"via": "dom_price_selector"},
                )
            )
        return listings

    def scrape(self) -> ScraperResult:
        wl = self._load_watchlist()
        keywords: list[str] = wl.get("keywords", [])[: self.max_keywords]
        if not keywords and not wl.get("product_urls"):
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="degraded",
                error_message="watchlist.json 未設定 HKTVmall 追蹤項目",
            )

        try:
            from playwright.sync_api import sync_playwright
        except Exception as e:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="failed",
                error_message=f"Playwright 未安裝或無法載入: {e}",
            )

        intercepted: list[RawListing] = []
        dom_listings: list[RawListing] = []
        errors: list[str] = []

        with sync_playwright() as p:
            browser = launch_playwright_browser(p)
            try:
                ctx = browser.new_context(
                    locale="zh-HK",
                    viewport={"width": 1366, "height": 768},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                )
                page = ctx.new_page()
                page.set_default_timeout(20000)

                def on_response(response):
                    try:
                        if "keyword-search-server.hktvmall.com/api/search" not in response.url:
                            return
                        if response.status != 200:
                            return
                        data = response.json()
                        extracted = self._extract_from_json_payload(data)
                        if extracted:
                            intercepted.extend(extracted)
                    except Exception:
                        pass

                page.on("response", on_response)

                for kw in keywords:
                    url = f"{self.base_url}/hktv/zh/search_a?keyword={urllib.parse.quote(kw)}"
                    try:
                        resp = page.goto(url, wait_until="networkidle", timeout=25000)
                        if resp and resp.status in (403, 429):
                            errors.append(f"HTTP {resp.status} on keyword '{kw}'")
                            continue
                        time.sleep(random.uniform(1.5, 2.8))
                        if not intercepted:
                            dom_listings.extend(self._parse_dom(page.content()))
                    except Exception as e:
                        errors.append(f"kw '{kw}': {type(e).__name__}: {e}")
            finally:
                browser.close()

        source_items = intercepted if intercepted else dom_listings
        combined: list[RawListing] = []
        seen: set[str] = set()
        for item in source_items:
            code = str(item.extra.get("hktv_code") or "")
            key = f"code:{code}" if code else f"tp:{item.raw_title[:60]}|{item.raw_price:.2f}"
            if key not in seen:
                seen.add(key)
                combined.append(item)

        if combined:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="success" if not errors else "degraded",
                listings=combined,
                error_message="; ".join(errors[:2]),
                raw_count=len(combined),
            )
        return ScraperResult(
            source=self.source,
            display_name=self.display_name,
            tier=self.tier,
            status="degraded",
            listings=[],
            error_message="; ".join(errors[:3]) or "HKTVmall 未返回可解析結果（可能受 WAF / Cloudflare 攔截）",
        )
