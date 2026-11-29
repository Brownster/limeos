#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.62.0"]
# ///
"""The integrated UI: cross-page links, shared observation load and roles.

Against the closed household fixtures (production CSP, no page eval):
- every cross-page link lands where it says (a stack member opens that
  container's drawer, a stack link focuses that stack's card, the
  Overview's rows and banner issues go to the container or stack);
- one stream and bounded reads across a walk through every page, and no
  polling while nothing is in flight;
- a viewer and an operator on every page: no controls they cannot use, no
  reads for them, no error banners for what the role may not see.
With --screens DIR, also writes every page at 1440x900 and 390x844 and the
main dialogs and drawers.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_checks import fits_viewport, forbid_page_eval, small_targets  # noqa: E402
from containers_fixture import ContainersHousehold  # noqa: E402
from household_fixture import history  # noqa: E402

HOST = "limeos-integration.invalid"
BASE = f"https://{HOST}"
PAGES = [("overview", "/", "Overview"), ("containers", "/containers", "Containers"), ("stacks", "/stacks", "Stacks"),
         ("storage", "/storage", "Storage"), ("alerts", "/alerts", "Alerts")]
LIFECYCLE = ["Restart", "Start", "Stop", "Restart stack", "Start stack", "Stop stack", "Review mount"]


def open_page(browser, problems, fixture, width=1440, height=900):
    page = browser.new_page(viewport={"width": width, "height": height}, has_touch=width < 600)
    forbid_page_eval(page)
    page.on("pageerror", lambda error: problems.append(f"pageerror: {error}"))
    page.on("console", lambda m: problems.append(f"console: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.route(f"{BASE}/**", fixture.respond)
    return page


def settle(page, ms=300):
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def nav(page, label):
    page.get_by_role("navigation", name="Primary").get_by_role("link", name=label, exact=True).click()
    page.get_by_role("heading", name=label, level=1).wait_for()


def location(page):
    url = urlsplit(page.url)
    return url.path + (f"?{unquote(url.query)}" if url.query else "") + (f"#{url.fragment}" if url.fragment else "")


def links(browser, checks, problems):
    fixture = ContainersHousehold(HOST)
    page = open_page(browser, problems, fixture)

    # Stack member -> that container's detail drawer.
    page.goto(f"{BASE}/stacks")
    media = page.locator('article[aria-label="Stack media"]')
    media.get_by_role("link", name="jellyfin").click()
    page.get_by_role("heading", name="Containers", level=1).wait_for()
    assert location(page) == "/containers?container=jellyfin", location(page)
    drawer = page.get_by_role("dialog", name="jellyfin")
    drawer.wait_for()

    # Drawer's stack -> that stack's card, focused.
    drawer.get_by_role("link", name="media", exact=True).click()
    page.get_by_role("heading", name="Stacks", level=1).wait_for()
    assert location(page) == "/stacks#stack-media", location(page)
    expect(page.locator('article[aria-label="Stack media"]')).to_be_focused()
    checks.append("stack member opens the container's drawer; the drawer's stack focuses the stack card")

    # Containers grouped by stack: the group heading links to the stack card.
    page.goto(f"{BASE}/containers?group=stack")
    page.locator(".group-heading").get_by_role("link", name="downloads").click()
    page.wait_for_url(f"{BASE}/stacks#stack-downloads")
    expect(page.locator('article[aria-label="Stack downloads"]')).to_be_focused()

    # A link to /containers?container=… while the page is open updates the view.
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    page.get_by_role("link", name="sonarr", exact=True).first.click()
    page.get_by_role("dialog", name="sonarr").wait_for()
    page.go_back()
    page.get_by_role("dialog", name="sonarr").wait_for(state="hidden")
    checks.append("group headings link to their stack; Back closes a drawer opened by a link")

    # Overview rows and banner issues.
    page.goto(f"{BASE}/")
    attention = page.locator(".attention-list")
    attention.get_by_role("link", name="transmission").click()
    page.get_by_role("dialog", name="transmission").wait_for()
    assert location(page) == "/containers?container=transmission", location(page)
    page.goto(f"{BASE}/")
    banner = page.locator(".health-banner")
    banner.get_by_role("link").filter(has_text="media stack is only partly running").click()
    page.wait_for_url(f"{BASE}/stacks#stack-media")
    expect(page.locator('article[aria-label="Stack media"]')).to_be_focused()
    page.goto(f"{BASE}/")
    banner.get_by_role("link").filter(has_text="transmission is unhealthy").click()
    page.get_by_role("dialog", name="transmission").wait_for()
    checks.append("Overview: 'not running as expected' rows and banner issues open the container or stack")
    page.close()

    # Standalone containers named on the Stacks page: the stack inventory names
    # them only when its count matches the overview's (two here).
    fixture = ContainersHousehold(HOST)
    fixture.containers = [c for c in fixture.containers if c["name"] not in ("watchtower", "photo-import")]
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/stacks")
    page.locator(".stack-footnotes").get_by_role("link", name="navidrome").click()
    page.get_by_role("heading", name="Containers", level=1).wait_for()
    assert location(page) == "/containers?container=navidrome", location(page)
    page.get_by_role("dialog", name="navidrome").wait_for()
    # The earlier member-link spelling still filters.
    page.goto(f"{BASE}/containers?search=sonarr")
    page.locator("a.container-name").first.wait_for()
    assert page.locator("a.container-name").count() == 1
    checks.append("standalone containers on Stacks open their drawer; ?search= still filters")

    # Aliases and trailing slashes keep the query and the #part.
    page.goto(f"{BASE}/containers/?filter=stopped")
    page.wait_for_url(f"{BASE}/containers?filter=stopped")
    expect(page.get_by_role("group", name="Show").get_by_role("button", name="Stopped")).to_have_attribute("aria-pressed", "true")
    page.goto(f"{BASE}/stacks/#stack-media")
    page.wait_for_url(f"{BASE}/stacks#stack-media")
    expect(page.locator('article[aria-label="Stack media"]')).to_be_focused()
    # A new #part while the page is open (hashchange), and back again.
    # At once (hashchange), not on the page's 5 s clock tick.
    page.goto(f"{BASE}/stacks#stack-downloads")
    expect(page.locator('article[aria-label="Stack downloads"]')).to_be_focused(timeout=1500)
    page.goto(f"{BASE}/stacks#stack-media")
    expect(page.locator('article[aria-label="Stack media"]')).to_be_focused(timeout=1500)
    checks.append("redirects keep the query and #part; a #stack link while on Stacks focuses that card")

    # Typing in search updates the list at once and the URL after a pause.
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    page.get_by_role("searchbox").press_sequentially("son", delay=40)
    assert page.locator("a.container-name").count() == 1
    assert "q=" not in page.url, page.url
    page.wait_for_url(f"{BASE}/containers?q=son")
    checks.append("search: the list follows each key, the URL is written once typing pauses")
    page.close()


def row_of(page, name):
    return page.locator("tr, li.container-card", has=page.locator("a.container-name", has_text=name)).first


def honesty(browser, checks, problems):
    fixture = ContainersHousehold(HOST)
    page = open_page(browser, problems, fixture)

    # One attention rule: a stack member that exited beside running siblings is
    # a quiet note on its row and card, never attention or a banner issue.
    page.goto(f"{BASE}/")
    banner = page.locator(".health-banner")
    banner.wait_for()
    assert "lidarr" not in banner.inner_text(), banner.inner_text()
    assert "lidarr" not in page.locator(".attention-list").inner_text()
    page.goto(f"{BASE}/containers")
    lidarr = row_of(page, "lidarr")
    lidarr.locator(".row-note").filter(has_text="Stopped while the rest of its stack runs").wait_for()
    assert "attention-row" not in (lidarr.get_attribute("class") or "")
    assert page.get_by_role("button", name=re.compile(r"^Needs attention")).inner_text().strip().endswith("1")  # transmission only
    page.goto(f"{BASE}/stacks")
    media = page.locator('article[aria-label="Stack media"]')
    media.locator(".member-note").filter(has_text="Stopped while the rest of its stack runs").wait_for()
    assert "needs attention" not in media.inner_text().lower()
    checks.append("a stopped stack member is a quiet note on Containers and Stacks and no Overview issue")

    # Stale host readings: last known, neutral, with their age (Overview and Storage).
    fixture.stale_host = True
    page.goto(f"{BASE}/")
    disk = page.locator(".metric-card").filter(has_text="Root disk")
    disk.locator(".metric-note").filter(has_text="last known").wait_for()
    assert "tone-text-neutral" in disk.locator(".metric-value").get_attribute("class")
    assert disk.get_by_role("progressbar").locator(".fill.tone-bg-neutral").count() == 1
    assert not page.locator(".health-banner").get_by_text("Root disk is high").count()
    page.goto(f"{BASE}/storage")
    band = page.get_by_role("group", name="Storage summary")
    band.get_by_text("last known", exact=False).wait_for()
    assert band.locator(".summary-value.tone-text-neutral").filter(has_text="78.9%").count() == 1
    fixture.stale_host = False
    checks.append("stale host readings show as last known, neutral, with their age, and raise no threshold issue")

    # Stale Docker readings: counts and states are last known, not live colours.
    fixture.stale_docker = True
    page.goto(f"{BASE}/containers")
    page.locator(".page-description").filter(has_text="Last known").wait_for()
    pill = row_of(page, "sonarr").locator(".ui-badge").first
    assert "(last known)" in pill.inner_text() and "tone-neutral" in pill.get_attribute("class"), pill.inner_text()
    page.goto(f"{BASE}/")
    workloads = page.locator('section[aria-labelledby="workloads-title"]')
    workloads.get_by_text("last known counts", exact=False).wait_for()
    assert workloads.locator(".ui-badge.tone-success").count() == 0
    fixture.stale_docker = False
    checks.append("stale Docker readings: Containers header and pills, Overview workloads are last known and neutral")

    # The Engine list truncated at 64: said everywhere, and no claim from absence.
    fixture.docker_warnings = ["The Engine holds 80 containers; the first 64 are shown, running ones first, and stack states count only those"]
    page.goto(f"{BASE}/")
    banner.get_by_text("Docker lists only the first 64 of 80 containers", exact=False).wait_for()
    assert "All systems normal" not in banner.inner_text()
    assert "media stack is only partly running" not in banner.inner_text()
    workloads.get_by_text("first 64 of 80", exact=False).wait_for()
    page.goto(f"{BASE}/containers")
    page.locator(".page-description").filter(has_text="first 64 of 80 listed").wait_for()
    assert row_of(page, "lidarr").locator(".row-note").count() == 0
    fixture.docker_warnings = []
    checks.append("a truncated Engine list is said on the Overview and Containers and no sibling-based note or stack claim is made")

    # History the page can't use: an answer for another range, or a malformed
    # body, is an error that says so, never "couldn't reach the host" and
    # never a "Loading…" that doesn't end.
    section = page.locator('section[aria-labelledby="history-title"]')
    for answer in (lambda asked: history("7d" if asked != "7d" else "24h"), lambda asked: {**history(asked), "points": "none"}):
        fixture.history_answer = answer
        page.goto(f"{BASE}/")
        expect(section).to_contain_text("came back in a form this page can't read", timeout=8000)
        expect(section).not_to_contain_text("couldn't reach the host")
        expect(section.get_by_text("Loading performance history")).to_have_count(0)
    fixture.history_answer = None
    page.reload()
    expect(section.locator(".chart-card").first).to_be_visible(timeout=8000)
    checks.append("history for another range or in a malformed shape is an error saying so, not unreachable and not endless loading")
    page.close()


def lifecycle(browser, checks, problems):
    """Approve flows: per-container submissions, no dismissal mid-request, refusals not retried."""
    fixture = ContainersHousehold(HOST)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    ids = {c["name"]: c["id"] for c in fixture.containers}
    sent = lambda path: [m for m in fixture.mutations if m["path"] == path]
    plans_for = lambda name: [m for m in sent("/api/v1/container/plans") if m["body"]["resource"] == ids[name]]
    approvals = lambda: [m for m in fixture.mutations if m["path"].endswith("/approval")]
    queues = lambda: sent("/api/v1/container/jobs")

    def open_restart(name):
        row_of(page, name).get_by_role("button", name="Restart", exact=True).click()
        dialog = page.get_by_role("dialog", name=f"Restart {name}")
        dialog.wait_for()
        return dialog

    # A: the queue response is lost after the host queued it.
    fixture.intercept("POST", "/api/v1/container/jobs", "lose")
    a = open_restart("sonarr")
    a.get_by_role("button", name="Approve and restart").click()
    a.get_by_role("button", name="Retry same request").wait_for()
    first = queues()[-1]["body"]
    a_plan, a_key = first["proposal"]["plan"]["id"], first["idempotency_key"]
    assert first["proposal"]["plan"]["expected"]["resource"] == ids["sonarr"]
    a.get_by_role("button", name="Close restart preview").click()
    a.wait_for(state="hidden")

    # B: another container's dialog knows nothing of A's retained request.
    b = open_restart("radarr")
    b.get_by_role("button", name="Approve and restart").wait_for()
    assert b.get_by_role("button", name="Retry same request").count() == 0
    assert "interrupted" not in b.inner_text()
    b.get_by_role("button", name="Approve and restart").click()
    b.wait_for(state="hidden")
    second = queues()[-1]["body"]
    assert second["proposal"]["plan"]["expected"]["resource"] == ids["radarr"], second
    assert second["proposal"]["plan"]["id"] != a_plan and second["idempotency_key"] != a_key

    # Reopening A resumes its request: no new plan, the same plan and key.
    planned = len(plans_for("sonarr"))
    a = open_restart("sonarr")
    a.get_by_role("button", name="Retry same request").click()
    a.wait_for(state="hidden")
    assert len(plans_for("sonarr")) == planned == 1
    retry = queues()[-1]["body"]
    assert (retry["proposal"]["plan"]["id"], retry["idempotency_key"]) == (a_plan, a_key)
    assert [m["body"]["idempotency_key"] for m in queues()].count(a_key) == 2  # the lost one and its retry
    assert len([m for m in approvals() if f"/plans/{a_plan}/" in m["path"]]) == 1
    checks.append("approve flow: an interrupted request stays with its container; another container's dialog plans its own; reopening resumes with the same plan and key")

    # While the queue request is in flight the dialog cannot be dismissed.
    fixture.intercept("POST", "/api/v1/container/jobs", "hold")
    c = open_restart("jackett")
    c.get_by_role("button", name="Approve and restart").click()
    for _ in range(100):
        if fixture.held:
            break
        page.wait_for_timeout(50)
    assert fixture.held, "the queue request never arrived"
    expect(c.get_by_role("button", name="Close restart preview")).to_be_disabled()
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert c.is_visible()
    fixture.release()
    c.wait_for(state="hidden")
    checks.append("approve flow: Close and Escape do nothing while the queue request is in flight")

    # A definite refusal of the approval is not offered as a retry.
    fixture.intercept("POST", "/api/v1/container/plans/*", ("refuse", 409, "expired"))
    queued = len(queues())
    d = open_restart("navidrome")
    d.get_by_role("button", name="Approve and restart").click()
    d.get_by_text("The host refused the restart").wait_for()
    assert d.get_by_role("button", name="Retry same request").count() == 0
    assert len(queues()) == queued
    d.get_by_role("button", name="Review again").click()
    d.get_by_role("button", name="Approve and restart").wait_for()
    assert len(plans_for("navidrome")) == 2
    d.get_by_role("button", name="Close restart preview").click()
    checks.append("approve flow: a refused approval offers Review again (a new plan), never a retry, and queues nothing")

    # Every mutating call carried the session's CSRF token; one queue per approval (plus the one retry).
    assert fixture.mutations and all(m["csrf"] == fixture.session["csrf_token"] for m in fixture.mutations), fixture.mutations
    keys = [m["body"]["idempotency_key"] for m in queues()]
    assert len(set(keys)) == len([m for m in approvals()]) - 1, (keys, len(approvals()))  # the refused approval queued nothing
    checks.append("every mutating request carried the CSRF header; exactly one request key per accepted approval")
    page.close()


def release_quietly(fixture):
    try:
        fixture.release()
    except Exception:  # the page aborted the request first: that is the point
        fixture.held = []


def superseded_reads(browser, checks, problems):
    """A slow answer for one container or line count never lands under another."""
    fixture = ContainersHousehold(HOST)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    reads = lambda: len([c for c in fixture.calls if c[0] == "/api/v1/storage/container-dependencies"])

    # B4: jellyfin's mounts read is slow; its drawer closes and sonarr's opens.
    fixture.intercept("GET", "/api/v1/storage/container-dependencies", "hold")
    page.get_by_role("link", name="jellyfin", exact=True).first.click()
    drawer = page.get_by_role("dialog", name="jellyfin")
    drawer.wait_for()
    for _ in range(100):
        if fixture.held:
            break
        page.wait_for_timeout(50)
    assert fixture.held
    page.keyboard.press("Escape")
    drawer.wait_for(state="hidden")
    page.get_by_role("link", name="sonarr", exact=True).first.click()
    sonarr = page.get_by_role("dialog", name="sonarr")
    sonarr.get_by_text("/srv/config/sonarr", exact=False).wait_for()
    release_quietly(fixture)
    page.wait_for_timeout(500)
    assert "/srv/config/jellyfin" not in sonarr.inner_text(), "jellyfin's late answer landed in sonarr's drawer"
    before = reads()
    page.keyboard.press("Escape")
    page.get_by_role("link", name="radarr", exact=True).first.click()
    page.get_by_role("dialog", name="radarr").get_by_text("/srv/config/radarr", exact=False).wait_for()
    assert reads() == before, "a second drawer within a minute read every container's mounts again"
    page.keyboard.press("Escape")
    checks.append("drawer mounts: a superseded read is dropped, answers stay with their container, one read serves a minute of drawers")

    # B5: switching line count while a read is slow reads the new count and labels it from its own answer.
    row_of(page, "jellyfin").get_by_role("button", name="Logs", exact=True).click()
    logs = page.get_by_role("dialog", name="Logs · jellyfin")
    logs.get_by_text("Showing the last 100 lines.").wait_for()
    fixture.intercept("GET", "/api/v1/containers/*", "hold")
    logs.get_by_label("Lines to show").select_option("200")
    for _ in range(100):
        if fixture.held:
            break
        page.wait_for_timeout(50)
    assert fixture.held
    logs.get_by_label("Lines to show").select_option("50")
    logs.get_by_text("Showing the last 50 lines.").wait_for()
    release_quietly(fixture)
    page.wait_for_timeout(500)
    assert logs.get_by_text("Showing the last 50 lines.").count() == 1
    assert logs.locator(".container-logs").inner_text().strip().count("\n") + 1 <= 51  # 50 lines (+ the fixture's redaction line)
    page.keyboard.press("Escape")
    checks.append("logs: changing the line count during a slow read reads the new count; the note matches the text shown")
    page.close()


def layout(browser, checks, problems, screens=None):
    """The Containers table beside the sidebar: nothing clipped or overflowing at common widths."""
    for width in (1024, 1280, 1366, 1440):
        fixture = ContainersHousehold(HOST)
        page = open_page(browser, problems, fixture, width, 900)
        page.goto(f"{BASE}/containers")
        page.locator("a.container-name").first.wait_for()
        settle(page)
        assert fits_viewport(page), width
        surface = page.locator(".container-list-area").bounding_box()
        clipped = []
        for control in page.locator(".container-list-area button, .container-list-area a").all():
            box = control.bounding_box()
            if box and control.is_visible() and (box["x"] < surface["x"] - 1 or box["x"] + box["width"] > surface["x"] + surface["width"] + 1):
                clipped.append((control.inner_text().strip() or control.get_attribute("aria-label"), round(box["x"] + box["width"]), round(surface["x"] + surface["width"])))
        assert not clipped, (width, clipped[:5])
        for cell in page.locator(".container-list-area td, .container-list-area th").all()[:80]:
            box = cell.bounding_box()
            assert box is None or box["x"] + box["width"] <= surface["x"] + surface["width"] + 1, (width, cell.inner_text()[:40])
        if screens and width in (1280, 1366):
            screens.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screens / f"containers-{width}.png"), full_page=True)
        page.close()
    checks.append("Containers at 1024, 1280, 1366 and 1440 px: no clipped controls or cells, no page overflow")


def load(browser, checks, problems):
    fixture = ContainersHousehold(HOST)
    page = open_page(browser, problems, fixture)
    page.goto(f"{BASE}/")
    page.locator(".health-banner").wait_for()
    for _, _, label in PAGES[1:] + PAGES[:1]:
        nav(page, label)
        settle(page, 4000 if label in ("Storage", "Containers") else 500)
    counts = Counter(path for path, _ in fixture.calls)
    stream = counts["/api/v1/observations/stream"]
    # One page load: one stream (the fixture refuses it; the retry waits for a
    # 30 s poll), a few overview GETs (load; the refused stream's fallback is
    # skipped within 10 s), and each page's own reads once per visit.
    assert stream == 1, counts
    assert counts["/api/v1/overview"] <= 3, counts
    assert counts["/api/v1/system/history"] == 2, counts  # two Overview visits
    assert counts["/api/v1/deployment/stacks"] == 1, counts
    assert counts["/api/v1/storage/inventory"] == 1, counts
    assert counts["/api/v1/storage/mounts/jobs"] <= 1 and counts["/api/v1/storage/mounts/targets"] <= 1, counts
    assert counts["/api/v1/container/jobs"] == 1, counts
    assert counts["/api/v1/stack/jobs"] <= 1 and counts["/api/v1/jobs/needs-attention"] <= 2, counts  # admin: one per jobs list
    assert counts["/api/v1/automation/alerts"] == 1 and counts["/api/v1/automation/notifications"] == 1, counts
    assert not [p for p, m in fixture.calls if m != "GET"], fixture.calls
    checks.append("walk through every page: " + ", ".join(f"{p.removeprefix('/api/v1/')} {n}" for p, n in sorted(counts.items())))
    page.close()


def roles(browser, checks, problems):
    for role in ("viewer", "operator"):
        fixture = ContainersHousehold(HOST, role=role)
        page = open_page(browser, problems, fixture)
        page.goto(f"{BASE}/")
        page.locator(".health-banner").wait_for()
        manage = role == "operator"
        for name, path, label in PAGES:
            nav(page, label)
            settle(page)
            assert page.get_by_role("alert").count() == 0, (role, name, page.get_by_role("alert").all()[0].inner_text())
            for button in LIFECYCLE:
                present = page.get_by_role("button", name=button, exact=True).count() > 0
                if not manage or button == "Review mount":
                    assert not present, (role, name, button)
            assert (page.get_by_role("button", name="More actions for jellyfin").count() > 0) == (manage and name == "containers"), (role, name)
        assert (page.get_by_role("navigation", name="Alerts sections").count() > 0) == manage, role
        nav(page, "Stacks")
        page.locator('article[aria-label="Stack media"]').wait_for()
        assert (page.get_by_role("button", name="Restart stack").count() > 0) == manage, role
        paths = {p for p, _ in fixture.calls}
        forbidden = {"/api/v1/storage/mounts/targets", "/api/v1/storage/mounts/jobs", "/api/v1/jobs/needs-attention"}
        if not manage:
            forbidden |= {"/api/v1/container/jobs", "/api/v1/stack/jobs", "/api/v1/automation/health-policy", "/api/v1/automation/schedules"}
        assert not paths & forbidden, (role, sorted(paths & forbidden))
        assert not [p for p, m in fixture.calls if m != "GET"], (role, fixture.calls)
        checks.append(f"{role}: no controls or reads beyond the role, no error banners on any page")
        page.close()


def screens(browser, problems, out):
    for label, (width, height) in (("1440", (1440, 900)), ("390", (390, 844))):
        fixture = ContainersHousehold(HOST, signed_in=False)
        page = open_page(browser, problems, fixture, width, height)
        page.goto(f"{BASE}/")
        page.get_by_role("heading", name="Welcome home.").wait_for()
        page.screenshot(path=str(out / f"login-{label}.png"), full_page=True)
        fixture.signed_in = True
        page.reload()
        page.locator(".health-banner").wait_for()
        for name, path, title in PAGES:
            page.goto(f"{BASE}{path}")
            page.get_by_role("heading", name=title, level=1).wait_for()
            settle(page, 600)
            assert fits_viewport(page), (label, name)
            if label == "390":
                small = small_targets(page)
                assert not small, (name, small)
            page.screenshot(path=str(out / f"{name}-{label}.png"), full_page=True)
        page.goto(f"{BASE}/alerts/policy")
        page.get_by_role("button", name="Save health settings").wait_for()
        settle(page)
        page.screenshot(path=str(out / f"alerts-policy-{label}.png"), full_page=True)
        page.goto(f"{BASE}/containers?container=jellyfin")
        page.get_by_role("dialog", name="jellyfin").wait_for()
        settle(page, 500)
        page.screenshot(path=str(out / f"dialog-container-detail-{label}.png"))
        page.keyboard.press("Escape")
        row = lambda name: page.locator("tr, li.container-card", has=page.locator("a.container-name", has_text=name)).first
        row("jellyfin").get_by_role("button", name="Logs", exact=True).click()
        page.get_by_role("dialog", name="Logs · jellyfin").wait_for()
        settle(page, 500)
        page.screenshot(path=str(out / f"dialog-logs-{label}.png"))
        page.keyboard.press("Escape")
        row("sonarr").get_by_role("button", name="Restart", exact=True).click()
        page.get_by_role("button", name="Approve and restart").wait_for()
        settle(page, 300)
        page.screenshot(path=str(out / f"dialog-restart-{label}.png"))
        page.keyboard.press("Escape")
        page.goto(f"{BASE}/stacks")
        page.locator('article[aria-label="Stack media"]').get_by_role("button", name="Restart stack").click()
        page.get_by_role("dialog", name="Restart stack media").wait_for()
        settle(page, 500)
        page.screenshot(path=str(out / f"dialog-stack-restart-{label}.png"))
        page.keyboard.press("Escape")
        if label == "390":
            page.get_by_role("button", name="Open navigation").click()
            page.get_by_role("dialog", name="Navigation").wait_for()
            page.wait_for_timeout(400)
            page.screenshot(path=str(out / "drawer-390.png"))
            page.keyboard.press("Escape")
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--screens", type=Path)
    parser.add_argument("--only", action="append", help="run only these parts (by function name); for local iteration")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    checks, problems = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True, args=["--disable-dev-shm-usage"])
        try:
            parts = [
                ("links", lambda: links(browser, checks, problems)),
                ("honesty", lambda: honesty(browser, checks, problems)),
                ("lifecycle", lambda: lifecycle(browser, checks, problems)),
                ("superseded_reads", lambda: superseded_reads(browser, checks, problems)),
                ("layout", lambda: layout(browser, checks, problems, args.screens)),
                ("load", lambda: load(browser, checks, problems)),
                ("roles", lambda: roles(browser, checks, problems)),
            ]
            for name, run in parts:
                if not args.only or name in args.only:
                    run()
            if args.screens:
                args.screens.mkdir(parents=True, exist_ok=True)
                screens(browser, problems, args.screens)
                checks.append("screenshots: every page at 1440 and 390 fits without horizontal scroll; 390 px targets are 44 px")
            assert not problems, problems
        finally:
            browser.close()
    (args.output / "result.json").write_text(json.dumps({"checks": checks, "live_host_operations": 0}, indent=2) + "\n")
    print(f"Integration browser checks passed ({len(checks)}).")


if __name__ == "__main__":
    main()
