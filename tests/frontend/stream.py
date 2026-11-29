#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.62.0"]
# ///
"""The real observation-stream path against the household fixture.

The stream comes from a real local SSE server (sse_server.py) framed as
the production core sends it: several `event: snapshot` / `id:` / `data:`
events per connection, one every few seconds, no `retry:` field, and the
server closes the connection after 25 s; the browser reconnects after its
own default delay and sends Last-Event-ID. One check runs that real framing
across a full rotation; the others use a time-compressed variant (short
lifetime, 1 s interval, a `retry:`) to stay quick. Checked: Live shown and
held across rotations,
fallback to polling when the stream is refused (429), recovery, a hidden
tab, 401 mid-session, 403 (no access, no more reads), a sign-out and
sign-in as another principal, and the Containers order holding still while
the pointer is over the list as snapshots re-sort it.

Headless Chrome cannot hide a tab, so a hidden tab is simulated over
DevTools (document.hidden and a visibilitychange event); no page eval.
"""

import argparse
import json
import socket
import ssl
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_checks import cdp_value, forbid_page_eval, texts  # noqa: E402
from containers_fixture import ContainersHousehold  # noqa: E402
from sse_server import StreamServer  # noqa: E402

HOST = "limeos-stream.invalid"
BASE = f"https://{HOST}"
HIDE = """(() => {
  Object.defineProperty(document, "hidden", { value: %s, configurable: true });
  Object.defineProperty(document, "visibilityState", { value: %s, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
  return document.hidden;
})()"""


def serve(fixture, real=False):
    """Attach a stream server: the real framing, or the time-compressed variant."""
    fixture.stream_mode = "serve"
    fixture.stream_server = StreamServer(fixture.current_overview, lifetime=25.0, interval=3.0) if real \
        else StreamServer(fixture.current_overview, lifetime=3.0, interval=1.0, retry=300)
    SERVERS.append(fixture.stream_server)
    return fixture.stream_server


SERVERS = []


def open_page(browser, problems, fixture, width=1440):
    # The stream server's certificate is a throwaway self-signed one.
    page = browser.new_page(viewport={"width": width, "height": 900}, ignore_https_errors=True)
    forbid_page_eval(page)
    page.on("pageerror", lambda error: problems.append(f"pageerror: {error}"))
    page.on("console", lambda m: problems.append(f"console: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.route(f"{BASE}/**", fixture.respond)
    return page


def count(fixture, path):
    return Counter(p for p, _ in fixture.calls)[path]


def badge(page):
    return page.locator(".refresh-control .ui-badge").first


def hold_badge(page, label, seconds, until_done=None):
    """The badge says `label` throughout `seconds`; with `until_done`, for as
    long as it takes that to become true (at most `seconds`, then fail)."""
    seen = set()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        seen.add(badge(page).inner_text().strip())
        if until_done is not None and until_done():
            break
        page.wait_for_timeout(150)
    else:
        if until_done is not None:
            raise AssertionError(f"not within {seconds} s (badge said {seen})")
    assert seen == {label}, seen
    return seen


def until(page, predicate, seconds, what):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        page.wait_for_timeout(200)
    raise AssertionError(f"never: {what}")


def silent_connection(browser, checks, problems):
    """The stream server keeps serving while a connection that never speaks
    (as a browser preconnect can) is open: its handshake stalls only itself."""
    fixture = ContainersHousehold(HOST)
    server = serve(fixture)
    silent = socket.create_connection(("127.0.0.1", server.port), timeout=5)
    try:
        started = time.monotonic()
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # the throwaway self-signed certificate
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
        with opener.open(server.url, timeout=5) as response:
            assert response.headers["Content-Type"] == "text/event-stream", response.headers
            assert response.readline() == b"retry: 300\n"
            response.readline()
            assert response.readline() == b"event: snapshot\n"
        elapsed = time.monotonic() - started
        assert elapsed < 3, f"served after {elapsed:.1f} s"
    finally:
        silent.close()
    checks.append(f"stream server: a silent open connection doesn't hold up others (served in {elapsed:.2f} s)")


def live_path(browser, checks, problems):
    # The real framing: many snapshots per connection, no retry:, closed at 25 s;
    # the browser's own reconnect delay must fall inside the Live grace.
    fixture = ContainersHousehold(HOST)
    real = serve(fixture, real=True)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/")
    expect(badge(page)).to_have_text("Live", timeout=10_000)
    # Live throughout, for as long as it takes the browser to reopen the
    # server-closed connection and get a snapshot on it (25 s + its ~3 s
    # delay; 60 s allows a slow runner), then a little longer.
    reopened = lambda: len(real.connections) >= 2 and real.connections[1]["events"] >= 1  # noqa: E731
    hold_badge(page, "Live", 60, until_done=reopened)
    hold_badge(page, "Live", 2)
    first, second = real.connections[0], real.connections[1]
    assert first["events"] >= 6, first  # one every 3 s over 25 s
    assert second["last_event_id"] and second["last_event_id"].isdigit(), second  # harmless: the core accepts ≤ 20 digits
    gap = second["started"] - first["started"] - real.lifetime
    assert 0 <= gap < 15, f"reconnect took {gap:.1f} s"
    assert count(fixture, "/api/v1/overview") <= 2, count(fixture, "/api/v1/overview")
    checks.append(f"real stream framing: Live held across a server close at 25 s (browser reconnected after {gap:.1f} s, sending Last-Event-ID); no fallback GETs")
    page.close()

    # The time-compressed variant for the rest.
    fixture = ContainersHousehold(HOST)
    serve(fixture)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/")
    expect(badge(page)).to_have_text("Live", timeout=10_000)
    streams = count(fixture, "/api/v1/observations/stream")
    hold_badge(page, "Live", 8)
    rotations = count(fixture, "/api/v1/observations/stream") - streams
    assert rotations >= 2, rotations
    checks.append(f"stream (compressed): Live held across {rotations} more server-ended connections")

    # Refused with 429: after the grace period the badge falls back to polling.
    fixture.stream_mode = 429
    until(page, lambda: badge(page).inner_text().strip() in ("Updating every 30 s", "Offline"), 40, "fallback to polling")
    assert badge(page).inner_text().strip() == "Updating every 30 s", badge(page).inner_text()
    refused = count(fixture, "/api/v1/observations/stream")
    page.wait_for_timeout(3000)
    assert count(fixture, "/api/v1/observations/stream") == refused, "a refused stream is retried in a loop"
    checks.append("stream refused (429): polling shown after the grace period, no reconnect loop")

    # Recovery: the next poll finds the host and reopens the stream.
    fixture.stream_mode = "serve"
    until(page, lambda: badge(page).inner_text().strip() == "Live", 45, "recovery to Live")
    checks.append("stream recovers to Live after a refusal, through the 30 s poll")

    # A hidden tab closes the stream and reads nothing; visible again reads once and reconnects.
    assert cdp_value(page, HIDE % ("true", '"hidden"')) is True
    page.wait_for_timeout(1500)
    before = (count(fixture, "/api/v1/observations/stream"), count(fixture, "/api/v1/overview"))
    page.wait_for_timeout(3000)
    assert (count(fixture, "/api/v1/observations/stream"), count(fixture, "/api/v1/overview")) == before, "reads while hidden"
    assert cdp_value(page, HIDE % ("false", '"visible"')) is False
    until(page, lambda: count(fixture, "/api/v1/overview") > before[1] and count(fixture, "/api/v1/observations/stream") > before[0], 5, "a read and a stream on return")
    expect(badge(page)).to_have_text("Live", timeout=5000)
    checks.append("hidden tab: stream closed and no reads; visible: one read and the stream again")
    page.close()


def access(browser, checks, problems):
    # 403 mid-session: no access, said once; no more reads or streams.
    fixture = ContainersHousehold(HOST)
    serve(fixture)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/")
    expect(badge(page)).to_have_text("Live", timeout=10_000)
    fixture.overview_status = 403
    page.get_by_role("button", name="Refresh now").click()
    page.get_by_text("Host observations aren't available to your account").wait_for()
    calls = (count(fixture, "/api/v1/overview"), count(fixture, "/api/v1/observations/stream"))
    page.wait_for_timeout(4000)
    assert (count(fixture, "/api/v1/overview"), count(fixture, "/api/v1/observations/stream")) == calls, "reads continue after a 403"
    assert page.get_by_role("button", name="Sign out").is_visible()
    assert page.get_by_role("button", name="Refresh now").count() == 0
    checks.append("403 on the overview: 'not available to your account', no more overview or stream requests, navigation kept")
    page.close()

    # 401 mid-session: signed out to the sign-in page.
    fixture = ContainersHousehold(HOST)
    serve(fixture)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    fixture.signed_in = False
    fixture.overview_status = 401
    page.get_by_role("button", name="Refresh now").click()
    page.get_by_role("heading", name="Welcome home.").wait_for()
    checks.append("401 mid-session: back to the sign-in page")
    page.close()

    # A malformed overview (an older or broken core): said plainly, the shell stays usable.
    fixture = ContainersHousehold(HOST)
    fixture.overview_patch = lambda value: {**value, "resources": [{k: v for k, v in r.items() if k != "parent"} for r in value["resources"]]}
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/")
    alert = page.get_by_role("alert").filter(has_text="Host observations couldn't be read")
    alert.wait_for()
    alert.get_by_text("Details for support").click()
    assert "overview.resources[0].parent" in alert.inner_text()
    page.get_by_role("navigation", name="Primary").get_by_role("link", name="Containers").click()
    page.get_by_role("heading", name="Containers", level=1).wait_for()
    page.get_by_role("alert").filter(has_text="Host observations couldn't be read").wait_for()
    fixture.overview_patch = None
    page.get_by_role("button", name="Refresh now").click()
    page.locator("a.container-name").first.wait_for()
    checks.append("a malformed overview is decoded strictly: said with the field for support, navigation kept, recovers on the next good one")
    page.close()


def principals(browser, checks, problems):
    fixture = ContainersHousehold(HOST, role="operator")
    serve(fixture)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    old = fixture.session["csrf_token"]
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("heading", name="Welcome home.").wait_for()
    fixture.next_session = {"principal": {"id": "sam", "role": "operator", "grant_revision": 3}, "csrf_token": "f" * 64, "expires_at": fixture.session["expires_at"]}
    page.get_by_label("Username").fill("sam")
    page.get_by_label("Password").fill("synthetic-password")
    mark = len(fixture.calls)
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", name="Containers", level=1).wait_for()
    page.locator("a.container-name").first.wait_for()
    assert page.locator(".account-name").inner_text() == "sam"
    assert "alex" not in page.locator("body").inner_text()
    page.locator("tr", has=page.locator("a.container-name", has_text="sonarr")).get_by_role("button", name="Restart", exact=True).click()
    dialog = page.get_by_role("dialog", name="Restart sonarr")
    dialog.get_by_role("button", name="Approve and restart").click()
    dialog.wait_for(state="hidden")
    after = [m for m in fixture.mutations[1:]]  # [0] is the sign-out
    assert after and all(m["csrf"] == "f" * 64 for m in after if m["path"] != "/api/v1/auth/login"), after
    assert not any(m["csrf"] == old for m in after), "a request after sign-in carried the previous principal's CSRF token"
    assert fixture.calls[mark:], "nothing was read for the new principal"
    checks.append("sign-out and sign-in as another principal: nothing of the previous one shown; every later request carries the new CSRF token")
    page.close()


def stable_order(browser, checks, problems):
    fixture = ContainersHousehold(HOST)
    serve(fixture)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/containers?sort=cpu")
    page.locator("a.container-name").first.wait_for()
    expect(badge(page)).to_have_text("Live", timeout=10_000)
    first = texts(page.locator("a.container-name"))
    assert first[0] == "prowlarr", first
    # Pointer over the list: snapshots that re-sort must not move the rows.
    page.locator("a.container-name", has_text="jackett").hover()
    by = {c["name"]: c for c in fixture.containers}
    by["prowlarr"]["cpu_percent"], by["jackett"]["cpu_percent"] = 0.1, 95.0
    page.wait_for_timeout(2500)  # several snapshots
    assert texts(page.locator("a.container-name")) == first, "rows moved under the pointer"
    assert page.locator('[data-order="held"]').count() == 1
    # Pointer leaves: the list sorts again.
    page.mouse.move(5, 5)
    until(page, lambda: texts(page.locator("a.container-name"))[0] == "jackett", 5, "re-sort after the pointer leaves")
    # Focus inside the list (keyboard) holds it too.
    page.locator("a.container-name", has_text="jackett").focus()
    by["prowlarr"]["cpu_percent"], by["jackett"]["cpu_percent"] = 99.0, 0.1
    page.wait_for_timeout(2500)
    assert texts(page.locator("a.container-name"))[0] == "jackett"
    page.locator(".search-field input").focus()
    until(page, lambda: texts(page.locator("a.container-name"))[0] == "prowlarr", 5, "re-sort after focus leaves the list")
    checks.append("Containers sorted by CPU hold their order while the pointer or focus is in the list; they sort again when it leaves")
    page.close()


def hidden_jobs(browser, checks, problems):
    """Job polling (2 s while a job is in flight) pauses in a hidden tab and resumes with one read."""
    fixture = ContainersHousehold(HOST)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    fixture.hold_jobs = True  # the job stays queued: in flight
    page.locator("tr", has=page.locator("a.container-name", has_text="sonarr")).get_by_role("button", name="Restart", exact=True).click()
    dialog = page.get_by_role("dialog", name="Restart sonarr")
    dialog.get_by_role("button", name="Approve and restart").click()
    dialog.wait_for(state="hidden")
    reads = lambda: count(fixture, "/api/v1/container/jobs")
    page.wait_for_timeout(4500)
    polling = reads()
    assert polling >= 3, polling
    assert cdp_value(page, HIDE % ("true", '"hidden"')) is True
    page.wait_for_timeout(500)
    hidden_at = reads()
    page.wait_for_timeout(5000)
    assert reads() == hidden_at, f"job polling continued in a hidden tab ({reads() - hidden_at} reads)"
    assert cdp_value(page, HIDE % ("false", '"visible"')) is False
    until(page, lambda: reads() > hidden_at, 3, "one read on return")
    fixture.hold_jobs = False
    checks.append("container job polling pauses while the tab is hidden and reads once on return")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only", action="append", help="run only these parts (for local iteration)")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    checks, problems = [], []
    with sync_playwright() as playwright:
        # The stream server listens on 127.0.0.1; Chrome's local-network-access
        # checks would block a page's request rewritten to loopback, so they are
        # off for this browser only (it serves nothing but the closed fixture).
        browser = playwright.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True, args=[
            "--disable-dev-shm-usage",
            "--disable-features=LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults",
        ])
        try:
            for name, run in [("silent_connection", silent_connection), ("live_path", live_path), ("access", access), ("principals", principals), ("stable_order", stable_order), ("hidden_jobs", hidden_jobs)]:
                if not args.only or name in args.only:
                    run(browser, checks, problems)
            assert not problems, problems
        finally:
            browser.close()
            for server in SERVERS:
                server.close()
    (args.output / "result.json").write_text(json.dumps({"checks": checks, "live_host_operations": 0}, indent=2) + "\n")
    print(f"Stream browser checks passed ({len(checks)}).")


if __name__ == "__main__":
    main()
