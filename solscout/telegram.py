"""Optional Telegram delivery for the brief (free tier, no dependency beyond
requests). Enable with TG_BOT_TOKEN + TG_CHAT_ID env vars."""

from __future__ import annotations

import os

import requests


def send_brief(text: str, markdown: bool = True) -> None:
    token = os.environ.get("TG_BOT_TOKEN")
    chat_id = os.environ.get("TG_CHAT_ID")
    if not token or not chat_id:
        print("Telegram not configured (TG_BOT_TOKEN / TG_CHAT_ID missing) — skipping")
        return
    # Telegram messages cap at 4096 chars; send in chunks.
    for i in range(0, len(text), 4000):
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text[i : i + 4000],
                "parse_mode": "Markdown" if markdown else None,
                "disable_web_page_preview": True,
            },
            timeout=30,
        ).raise_for_status()
