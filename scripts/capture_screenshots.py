#!/usr/bin/env python3
"""Capture README screenshots of a running stack (dev tool, needs `pip install playwright`).

Uses the locally installed Microsoft Edge (or Chrome) so no browser download is needed.
Usage: python scripts/capture_screenshots.py <conversation_id> [--doc-conversation <id>]
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

FRONTEND = os.getenv("FRONTEND_URL", "http://localhost:8501").rstrip("/")
OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("conversation_id")
    parser.add_argument("--doc-conversation")
    parser.add_argument("--channel", default="msedge", help="msedge | chrome")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    shots = {
        "home": "/",
        "chat-dark": f"/?c={args.conversation_id}",
        "chat-light": f"/?c={args.conversation_id}&theme=light",
        "status": "/?page=status",
    }
    if args.doc_conversation:
        shots["documents"] = f"/?c={args.doc_conversation}"

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel, headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100}, device_scale_factor=1)
        for name, path in shots.items():
            page.goto(FRONTEND + path, wait_until="networkidle")
            page.wait_for_selector('[data-testid="stSidebar"]', timeout=30000)
            page.wait_for_function(
                "() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=30000
            )
            page.wait_for_selector('[data-testid="stMainBlockContainer"] .page-title, '
                                   '[data-testid="stMainBlockContainer"] .hero', timeout=30000)
            page.wait_for_timeout(3000)  # let fonts/animations settle
            # Streamlit sticks chat to the bottom; show the page from the top instead.
            for _ in range(3):
                page.evaluate(
                    "() => { const c = document.querySelector('[data-testid=stAppScrollToBottomContainer]');"
                    " if (c) c.scrollTop = 0; }"
                )
                page.wait_for_timeout(700)
            page.screenshot(path=str(OUT / f"{name}.png"), full_page=False)
            print("saved", OUT / f"{name}.png")
        browser.close()


if __name__ == "__main__":
    main()
