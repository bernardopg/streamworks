#!/usr/bin/env python3
"""Smoke-test the built Streamworks PWA through a real browser."""

from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


BASE_URL = os.environ.get("STREAMWORKS_PWA_URL", "http://127.0.0.1:8472/app/")
CHROMIUM = os.environ.get("CHROMIUM_PATH", "/home/bitter/.local/bin/chromium")
SCREENSHOT = Path(
    os.environ.get("STREAMWORKS_PWA_SCREENSHOT", "/tmp/streamworks-pwa.png")
)


def main() -> None:
    console_errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=CHROMIUM)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.on(
            "console",
            lambda message: (
                console_errors.append(message.text) if message.type == "error" else None
            ),
        )

        response = page.goto(BASE_URL, wait_until="domcontentloaded")
        assert response is not None and response.ok, "PWA index was not served"
        try:
            page.wait_for_load_state("networkidle", timeout=5_000)
        except PlaywrightTimeoutError:
            # The app keeps live catalogue polling active; let the initial
            # React render settle before inspecting its DOM instead.
            page.wait_for_timeout(1_000)
        assert page.title() == "StreamWorks Hub", "Unexpected PWA title"

        manifest_response = page.request.get(BASE_URL + "manifest.webmanifest")
        assert manifest_response.ok, "Manifest was not served"
        manifest = manifest_response.json()
        purposes = {icon.get("purpose") for icon in manifest["icons"]}
        assert purposes == {"any", "maskable"}, (
            "Manifest lacks separated any/maskable icons"
        )

        for asset in (
            "icons/icon-192.png",
            "icons/icon-512.png",
            "icons/icon-192-maskable.png",
            "icons/icon-512-maskable.png",
            "icons/apple-touch-icon.png",
            "icons/favicon.ico",
            "icons/streamworks-tray-32.png",
            "icons/streamworks-tray-32@2x.png",
            "icons/streamworks-tray-32@3x.png",
        ):
            assert page.request.get(BASE_URL + asset).ok, f"Missing PWA asset: {asset}"

        favicon = page.request.get("http://127.0.0.1:8472/favicon.ico")
        assert favicon.ok and favicon.headers.get("content-type", "").startswith(
            "image/x-icon"
        ), "Root favicon was not served"

        service_worker = page.evaluate(
            """async () => {
                if (!navigator.serviceWorker) return false;
                const registration = await navigator.serviceWorker.ready;
                return Boolean(registration.active || registration.waiting || registration.installing);
            }"""
        )
        assert service_worker, "Service worker did not activate on localhost"

        SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SCREENSHOT), full_page=True)
        browser.close()

    assert not console_errors, "Browser console errors: " + " | ".join(console_errors)
    print(json.dumps({"ok": True, "screenshot": str(SCREENSHOT)}))


if __name__ == "__main__":
    main()
