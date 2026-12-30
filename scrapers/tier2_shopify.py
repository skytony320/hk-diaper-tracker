from __future__ import annotations

import json
import random
import re
import time
import urllib.parse
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup

from scrapers.base import BaseScraper, RawListing, ScraperResult, launch_playwright_browser

DIAPER_COL_KEYWORDS = ["尿片", "學習褲", "學行褲", "diaper", "pampers", "merries", "moony", "huggies", "goon", "goo.n", "幫寶適", "花王", "好奇", "大王"]


class ShopifyDiaperScraper(BaseScraper):
    """Tier 2 Shopify scraper serving Saving Store and Eugene Baby with polite delays & Playwright fallback."""

    tier = 2

    def __init__(
        self,
        source: str,
        display_name: str,
        base_url: str,
        merchant_key: str,
        merchant_name: str,
        fallback_handles: Optional[list[str]] = None,
        origin_hint: Optional[str] = None,
        use_playwright_fallback: bool = True,
    ):
        self.source = source
        self.display_name = display_name
        self.base_url = base_url.rstrip("/")
        self.merchant_key = merchant_key
        self.merchant_name = merchant_name
        self.fallback_handles = fallback_handles or []
        self.origin_hint = origin_hint
        self.use_playwright_fallback = use_playwright_fallback

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-HK,zh-TW;q=0.9,zh;q=0.8,en;q=0.7",
            "Referer": f"{self.base_url}/",
        }

    def _discover_handles(self, client: httpx.Client) -> list[str]:
        handles: list[str] = []
        try:
            resp = client.get(f"{self.base_url}/collections.json?limit=250")
            if resp.status_code == 200:
                cols = resp.json().get("collections", [])
                for c in cols:
                    haystack = f"{c.get('title', '')} {c.get('handle', '')}".lower()
                    if any(k in haystack for k in DIAPER_COL_KEYWORDS) and (c.get("products_count") or 0) > 0:
                        handles.append(c["handle"])
        except Exception:
            pass
        for fh in self.fallback_handles:
            if fh not in handles:
                handles.append(fh)
        return handles[:8]

    def _extract_bundle_hint(self, title: str) -> str:
        m = re.search(r"\[\s*\$\s*\d+(?:\.\d+)?\s*/\s*\d+\s*(?:包|件)\s*\]|\$\s*\d+(?:\.\d+)?\s*/\s*\d+\s*(?:包|件)", title)
        return m.group(0) if m else ""

    def _parse_products_json(self, products: list[dict[str, Any]], col_title: str = "") -> list[RawListing]:
        listings: list[RawListing] = []
        for p in products:
            title = str(p.get("title") or "").strip()
            vendor = str(p.get("vendor") or "").strip()
            handle = str(p.get("handle") or "").strip()
            url = f"{self.base_url}/products/{urllib.parse.quote(handle)}" if handle else self.base_url
            bundle_hint = self._extract_bundle_hint(f"{col_title} {title}")

            for v in p.get("variants", []) or [{}]:
                try:
                    price = float(v.get("price") or 0)
                except (ValueError, TypeError):
                    continue
                if price <= 0:
                    continue
                compare_raw = v.get("compare_at_price")
                try:
                    regular_price = float(compare_raw) if compare_raw else None
                except (ValueError, TypeError):
                    regular_price = None

                vtitle = str(v.get("title") or "").strip()
                in_stock = bool(v.get("available", True))
                promo = ""
                if regular_price and regular_price > price:
                    promo = f"網店特價（原價${regular_price:.0f}）"

                listings.append(
                    RawListing(
                        source=self.source,
                        tier=self.tier,
                        merchant_key=self.merchant_key,
                        merchant_name=self.merchant_name,
                        raw_title=title,
                        raw_brand=vendor,
                        raw_price=price,
                        raw_regular_price=regular_price,
                        raw_promo_text=promo,
                        in_stock=in_stock,
                        url=url,
                        origin_hint=self.origin_hint,
                        variant_title="" if vtitle == "Default Title" else vtitle,
                        extra={"bundle_hint": bundle_hint, "shopify_product_id": p.get("id")},
                    )
                )
        return listings

    def _scrape_via_playwright(self, handles: list[str]) -> tuple[list[RawListing], list[str]]:
        listings: list[RawListing] = []
        notes: list[str] = []
        seen_ids: set[tuple[Any, str]] = set()
        try:
            from playwright.sync_api import sync_playwright
        except Exception as e:
            return listings, [f"playwright_unavailable: {e}"]

        with sync_playwright() as p:
            browser = launch_playwright_browser(p)
            try:
                ctx = browser.new_context(
                    locale="zh-HK",
                    viewport={"width": 1366, "height": 768},
                    user_agent=self._headers()["User-Agent"],
                )
                page = ctx.new_page()
                page.set_default_timeout(20000)

                for h in handles[:4]:
                    col_url = f"{self.base_url}/collections/{urllib.parse.quote(h)}"
                    try:
                        resp = page.goto(col_url, wait_until="domcontentloaded", timeout=25000)
                        time.sleep(random.uniform(1.5, 2.5))
                        if resp and resp.status in (403, 429):
                            notes.append(f"{h}: HTTP {resp.status}")
                            continue
                        # Try in-page fetch to JSON endpoint
                        data = page.evaluate(
                            """async (url) => {
                                try {
                                    const r = await fetch(url, {headers: {'Accept': 'application/json'}});
                                    if (!r.ok) return {status: r.status, products: []};
                                    const j = await r.json();
                                    return {status: r.status, products: j.products || []};
                                } catch (e) { return {status: -1, products: [], err: String(e)}; }
                            }""",
                            f"{col_url}/products.json?limit=250",
                        )
                        if data and data.get("products"):
                            for item in self._parse_products_json(data["products"], col_title=h):
                                key = (item.extra.get("shopify_product_id"), item.variant_title)
                                if key not in seen_ids:
                                    seen_ids.add(key)
                                    listings.append(item)
                        else:
                            # Fallback HTML card parsing
                            html_text = page.content()
                            soup = BeautifulSoup(html_text, "lxml")
                            cards = soup.select("div.product-card, div.card, li.grid__item, div.grid-product, article")
                            parsed_any = 0
                            for card in cards:
                                link = card.select_one("a[href*='/products/']")
                                if not link:
                                    continue
                                title = link.get_text(" ", strip=True)
                                if not title or len(title) < 4:
                                    img = card.select_one("img[alt]")
                                    title = img["alt"].strip() if img and img.get("alt") else ""
                                text = card.get_text(" ", strip=True)
                                pm = re.search(r"(?:HK)?\$\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", text)
                                if not title or not pm:
                                    continue
                                price = float(pm.group(1).replace(",", ""))
                                href = link.get("href", "")
                                full_url = href if href.startswith("http") else f"{self.base_url}{href}"
                                key = (full_url, title)
                                if key in seen_ids:
                                    continue
                                seen_ids.add(key)
                                listings.append(
                                    RawListing(
                                        source=self.source,
                                        tier=self.tier,
                                        merchant_key=self.merchant_key,
                                        merchant_name=self.merchant_name,
                                        raw_title=title,
                                        raw_brand="",
                                        raw_price=price,
                                        in_stock=("缺貨" not in text and "售罄" not in text and "sold out" not in text.lower()),
                                        url=full_url,
                                        origin_hint=self.origin_hint,
                                        extra={"bundle_hint": self._extract_bundle_hint(title)},
                                    )
                                )
                                parsed_any += 1
                            if parsed_any == 0:
                                notes.append(f"{h}: JSON status={data.get('status') if data else 'none'}, HTML parsed=0")
                    except Exception as e:
                        notes.append(f"{h}: {type(e).__name__}: {e}")
            finally:
                browser.close()
        return listings, notes

    def scrape(self) -> ScraperResult:
        listings: list[RawListing] = []
        seen_keys: set[tuple[Any, str]] = set()
        last_status: Optional[int] = None
        errors: list[str] = []

        with httpx.Client(http2=True, timeout=20.0, follow_redirects=True, headers=self._headers()) as client:
            handles = self._discover_handles(client)

            # Strategy 1: /collections/{handle}/products.json?limit=250
            rate_limited = False
            for h in handles:
                url = f"{self.base_url}/collections/{urllib.parse.quote(h)}/products.json?limit=250"
                try:
                    resp = client.get(url)
                    last_status = resp.status_code
                    if resp.status_code == 200:
                        prods = resp.json().get("products", [])
                        for item in self._parse_products_json(prods, col_title=h):
                            k = (item.extra.get("shopify_product_id"), item.variant_title)
                            if k not in seen_keys:
                                seen_keys.add(k)
                                listings.append(item)
                    elif resp.status_code in (403, 429):
                        rate_limited = True
                        errors.append(f"HTTP {resp.status_code} on {h}")
                        break
                    else:
                        errors.append(f"HTTP {resp.status_code} on {h}")
                except Exception as e:
                    errors.append(f"{h}: {type(e).__name__}: {e}")
                time.sleep(random.uniform(1.0, 2.0))

            # Strategy 2: fallback /products.json?limit=250 if nothing found and not rate limited
            if not listings and not rate_limited:
                try:
                    resp = client.get(f"{self.base_url}/products.json?limit=250")
                    last_status = resp.status_code
                    if resp.status_code == 200:
                        prods = resp.json().get("products", [])
                        for item in self._parse_products_json(prods):
                            k = (item.extra.get("shopify_product_id"), item.variant_title)
                            if k not in seen_keys:
                                seen_keys.add(k)
                                listings.append(item)
                    elif resp.status_code in (403, 429):
                        rate_limited = True
                        errors.append(f"HTTP {resp.status_code} on /products.json")
                except Exception as e:
                    errors.append(f"/products.json: {type(e).__name__}: {e}")

        # Strategy 3: Playwright headless fallback if Shopify rate-limited/blocked HTTP client
        if not listings and self.use_playwright_fallback and handles:
            pw_listings, pw_notes = self._scrape_via_playwright(handles)
            listings.extend(pw_listings)
            errors.extend(pw_notes)

        if listings:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="success",
                listings=listings,
                http_status=last_status,
                error_message="",
                raw_count=len(listings),
            )

        return ScraperResult(
            source=self.source,
            display_name=self.display_name,
            tier=self.tier,
            status="degraded",
            listings=[],
            http_status=last_status,
            error_message="; ".join(errors[:4]) or "Shopify endpoints rate-limited or returned no diaper items",
            raw_count=0,
        )
