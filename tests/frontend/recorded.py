#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.62.0"]
# ///
"""Render the built UI against a recorded payload file, locally.

    python3 tests/frontend/recorded.py --recorded FILE --screens DIR

FILE is one JSON object keyed by request path (with its query, as recorded),
e.g. "/api/v1/overview", "/api/v1/system/history?range=24h". GETs are
answered from it (a path recorded without a query also answers any query);
anything not recorded answers 404 and every mutation 405, so nothing can
change and nothing leaves this machine. The observation stream is refused,
so the page polls the recorded overview. With --as-of-now (the default) every
recorded timestamp is moved forward by the same amount, so the recording
reads as current instead of hours old.

This file holds no data. A recording of a real host is private: keep it
outside the repository and never commit it or screenshots of it.
"""

import argparse
import copy
import json
import mimetypes
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_checks import fits_viewport, forbid_page_eval  # noqa: E402
from household_fixture import CSP, DIST  # noqa: E402

HOST = "limeos-recorded.invalid"
BASE = f"https://{HOST}"
PAGES = [("overview", "/", "Overview"), ("containers", "/containers", "Containers"), ("stacks", "/stacks", "Stacks"),
         ("storage", "/storage", "Storage"), ("alerts", "/alerts", "Alerts")]
TIME_KEYS = {"generated_at", "sampled_at", "observed_at", "from", "to", "at", "created_at", "expires_at"}


def shifted(value, delta):
    """Every recorded epoch-seconds field moved by `delta` (keys that hold times)."""
    if isinstance(value, dict):
        return {k: (v + delta if k in TIME_KEYS and isinstance(v, (int, float)) and v > 1_000_000_000 else shifted(v, delta)) for k, v in value.items()}
    if isinstance(value, list):
        return [shifted(v, delta) for v in value]
    return value


class Recorded:
    def __init__(self, recording, as_of_now=True, role="administrator"):
        overview = recording.get("/api/v1/overview", {})
        delta = int(time.time()) - int(overview.get("generated_at", time.time())) if as_of_now else 0
        self.answers = {path: shifted(copy.deepcopy(body), delta) for path, body in recording.items()}
        self.session = {"principal": {"id": "owner", "role": role, "grant_revision": 1}, "csrf_token": "0" * 64, "expires_at": int(time.time()) + 3600}
        self.missing = set()

    def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path
        if path.startswith("/api/"):
            if request.method != "GET":
                return route.fulfill(status=405, content_type="application/json",
                                     body=json.dumps({"code": "forbidden", "message": "A recording cannot change anything", "retry": False, "audit_id": "recorded"}))
            if path == "/api/v1/auth/session":
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(self.session))
            key = f"{path}?{url.query}" if url.query else path
            body = self.answers.get(key, self.answers.get(path))
            if body is None:
                self.missing.add(key)
                return route.fulfill(status=404 if path != "/api/v1/observations/stream" else 503, content_type="application/json",
                                     body=json.dumps({"code": "not_found", "message": "Not in the recording", "retry": False, "audit_id": "recorded"}))
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
        asset = (DIST / path.lstrip("/")).resolve()
        if not asset.is_relative_to(DIST.resolve()) or not asset.is_file():
            asset = DIST / "index.html"
        route.fulfill(status=200, content_type=mimetypes.guess_type(str(asset))[0] or "application/octet-stream",
                      headers={"Content-Security-Policy": CSP}, body=asset.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--recorded", type=Path, required=True, help="the recorded payload file (kept outside the repository)")
    parser.add_argument("--screens", type=Path, required=True, help="where to write the screenshots (outside the repository)")
    parser.add_argument("--keep-times", action="store_true", help="show the recorded timestamps as they are (the page will read as stale)")
    parser.add_argument("--role", default="administrator")
    args = parser.parse_args()
    recording = json.loads(args.recorded.read_text())
    args.screens.mkdir(parents=True, exist_ok=True)
    problems = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True, args=["--disable-dev-shm-usage"])
        try:
            for label, (width, height) in (("1440", (1440, 900)), ("390", (390, 844))):
                fixture = Recorded(recording, as_of_now=not args.keep_times, role=args.role)
                page = browser.new_page(viewport={"width": width, "height": height}, has_touch=width < 600)
                forbid_page_eval(page)
                page.on("pageerror", lambda error: problems.append(f"pageerror: {error}"))
                page.route(f"{BASE}/**", fixture.respond)
                for name, path, title in PAGES:
                    page.goto(f"{BASE}{path}")
                    page.get_by_role("heading", name=title, level=1).wait_for()
                    page.wait_for_load_state("networkidle")
                    page.wait_for_timeout(800)
                    if not fits_viewport(page):
                        problems.append(f"{name} at {label}: horizontal overflow")
                    page.screenshot(path=str(args.screens / f"{name}-{label}.png"), full_page=True)
                if label == "1440":
                    page.goto(f"{BASE}/containers")
                    page.locator("a.container-name").first.wait_for()
                    page.locator("a.container-name").first.click()
                    page.locator("dialog[open]").first.wait_for()
                    page.wait_for_timeout(800)
                    page.screenshot(path=str(args.screens / "dialog-container-detail-1440.png"))
                page.close()
                print(f"{label}: not in the recording: {sorted(fixture.missing)}")
        finally:
            browser.close()
    print("problems:", problems or "none")


if __name__ == "__main__":
    main()
