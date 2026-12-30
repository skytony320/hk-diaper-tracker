from __future__ import annotations

import os
from typing import Any

import httpx


def format_alerts_markdown(alerts: list[dict[str, Any]], run_date: str) -> str:
    if not alerts:
        return f"【HK 紙尿片格價雷達】{run_date}\n今日暫無低於目標價嘅 L 碼貼身紙尿片。"

    lines = [
        f"🍼 *HK 嬰兒 L 碼紙尿片低價警報 ({run_date})*",
        f"今日共發現 *{len(alerts)}* 個抵買優惠：",
        "",
    ]
    for idx, a in enumerate(alerts[:10], start=1):
        lines.append(
            f"{idx}. {a['deal_rating']} *{a['display_name']}*\n"
            f"   商戶：{a['merchant_name']} | 每片 *HK${a['unit_price_pure']:.2f}* "
            f"(目標 ${a['target_price']:.2f})\n"
            f"   折實總價：${a['effective_total_price']:.2f} / {a['total_pieces']}片"
            + (f" | {a['promo_note']}" if a.get("promo_note") else "")
        )
    if len(alerts) > 10:
        lines.append(f"\n…另有 {len(alerts) - 10} 項，請開啟格價儀表板查看。")
    return "\n".join(lines)


def send_alerts(alerts: list[dict[str, Any]], run_date: str) -> bool:
    """Send Telegram / Webhook alert if env vars exist; otherwise print safely and return False."""
    if not alerts:
        print("[Notifier] 今日無觸發低價警報。")
        return False

    message = format_alerts_markdown(alerts, run_date)
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    webhook_url = os.getenv("NOTIFY_WEBHOOK_URL", "").strip()

    sent = False
    if tg_token and tg_chat:
        try:
            url = f"https://api.telegram.org/bot{tg_token}/sendMessage"
            resp = httpx.post(
                url,
                json={"chat_id": tg_chat, "text": message, "parse_mode": "Markdown"},
                timeout=15.0,
            )
            resp.raise_for_status()
            print("[Notifier] 已成功推送至 Telegram。")
            sent = True
        except Exception as e:
            print(f"[Notifier] Telegram 推送失敗：{e}")

    if webhook_url:
        try:
            resp = httpx.post(webhook_url, json={"text": message, "alerts": alerts[:10]}, timeout=15.0)
            resp.raise_for_status()
            print("[Notifier] 已成功推送至 Webhook。")
            sent = True
        except Exception as e:
            print(f"[Notifier] Webhook 推送失敗：{e}")

    if not tg_token and not webhook_url:
        print("[Notifier] 未設定 TELEGRAM_BOT_TOKEN / NOTIFY_WEBHOOK_URL，改為輸出至 Console：")
        print(message)

    return sent
