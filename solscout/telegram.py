"""Optional Telegram delivery for the brief (free tier, no dependency beyond
requests). Enable with TG_BOT_TOKEN + TG_CHAT_ID env vars."""

from __future__ import annotations

import os

import requests


TG_LIMIT = 4096  # hard Telegram message cap
CHUNK = 4000     # body chunk size (headroom for parse-mode entities)


def send_brief(text: str, markdown: bool = True, tail: str = "") -> None:
    token = os.environ.get("TG_BOT_TOKEN")
    chat_id = os.environ.get("TG_CHAT_ID")
    if not token or not chat_id:
        print("Telegram not configured (TG_BOT_TOKEN / TG_CHAT_ID missing) — skipping")
        return
    # Telegram messages cap at 4096 chars; send in chunks.
    chunks = [text[i : i + CHUNK] for i in range(0, len(text), CHUNK)] or [""]
    if tail:
        # The tail closes the message series for phone readers. Glue it to
        # the last chunk whole when it fits; otherwise send it as its own
        # final message. It must NEVER be split across two messages — a
        # half-delivered footer is worse than none.
        if chunks[-1] == "":
            chunks[-1] = tail
        elif len(chunks[-1]) + len(tail) + 2 <= TG_LIMIT:
            chunks[-1] = f"{chunks[-1]}\n\n{tail}"
        else:
            chunks.append(tail)
    for msg in chunks:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": msg,
                "parse_mode": "Markdown" if markdown else None,
                "disable_web_page_preview": True,
            },
            timeout=30,
        ).raise_for_status()
