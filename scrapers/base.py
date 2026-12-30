from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class RawListing:
    source: str
    tier: int
    merchant_key: str
    merchant_name: str
    raw_title: str
    raw_brand: str
    raw_price: float
    raw_regular_price: Optional[float] = None
    raw_promo_text: str = ""
    in_stock: bool = True
    url: str = ""
    category_hint: str = ""
    origin_hint: Optional[str] = None
    delivery_mode: str = "standard"
    variant_title: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScraperResult:
    source: str
    display_name: str
    tier: int
    status: str  # "success" | "degraded" | "failed"
    listings: list[RawListing] = field(default_factory=list)
    error_message: str = ""
    http_status: Optional[int] = None
    duration_sec: float = 0.0
    raw_count: int = 0

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "display_name": self.display_name,
            "tier": self.tier,
            "status": self.status,
            "raw_count": self.raw_count or len(self.listings),
            "http_status": self.http_status,
            "duration_sec": round(self.duration_sec, 2),
            "error_message": self.error_message,
        }


class BaseScraper(ABC):
    """Unified interface for all Tier 1 / Tier 2 / Tier 3 scrapers."""

    source: str = "unknown"
    display_name: str = "Unknown"
    tier: int = 0

    @abstractmethod
    def scrape(self) -> ScraperResult:
        raise NotImplementedError

    def safe_scrape(self) -> ScraperResult:
        """Execute scrape() with guaranteed graceful degradation."""
        t0 = time.perf_counter()
        try:
            res = self.scrape()
            res.duration_sec = time.perf_counter() - t0
            if not res.raw_count:
                res.raw_count = len(res.listings)
            return res
        except Exception as exc:
            return ScraperResult(
                source=self.source,
                display_name=self.display_name,
                tier=self.tier,
                status="failed",
                listings=[],
                error_message=f"{type(exc).__name__}: {exc}",
                duration_sec=time.perf_counter() - t0,
                raw_count=0,
            )


def launch_playwright_browser(playwright_obj: Any):
    """Launch headless Chromium using installed Chrome -> Edge -> bundled Chromium fallback."""
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
        "--disable-dev-shm-usage",
    ]
    errors: list[str] = []
    for channel in ("chrome", "msedge", None):
        try:
            kwargs: dict[str, Any] = {"headless": True, "args": launch_args}
            if channel:
                kwargs["channel"] = channel
            return playwright_obj.chromium.launch(**kwargs)
        except Exception as e:
            errors.append(f"channel={channel or 'chromium'}: {e}")
    raise RuntimeError("No Playwright browser available: " + " | ".join(errors))
