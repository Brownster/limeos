#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.62.0"]
# ///
"""The Containers page against the closed household fixture; no live host.

Filters, search, grouping and sorting (and their URL), the actions menu by
keyboard, a restart and a stop queued through plan and approval with the row
following the job, logs (tail, auto-refresh, wrap, truncation), the detail
drawer with mounts, a stale Docker source, an operator's and a viewer's view,
and 390 px. With --screens DIR, also writes the review screenshots.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from containers_fixture import ContainersHousehold  # noqa: E402
from browser_checks import fits_viewport, focus_within, forbid_page_eval, is_focused, small_targets, texts, until  # noqa: E402

HOST = "limeos-containers.invalid"
BASE = f"https://{HOST}"
HEX64 = re.compile(r"\b[0-9a-f]{64}\b")


def watch(page, problems):
    forbid_page_eval(page)
    page.on("pageerror", lambda error: problems.append(f"pageerror: {error}"))
    page.on(
        "console",
        lambda message: problems.append(f"console: {message.text}")
        if message.type == "error" and "Failed to load resource" not in message.text
        else None,
    )


def no_overflow(page):
    return fits_viewport(page)


def names(page):
    return texts(page.locator("a.container-name"))


def query(page):
    page.wait_for_timeout(400)  # the URL follows the view after a short delay (typing)
    search = urlsplit(page.url).query
    return f"?{search}" if search else ""


def focused(locator):
    return is_focused(locator)


def job_row_focused(page):
    return page.locator(".job-row:focus").count() == 1


def settle(page, read, expected, what, timeout=8000):
    """Wait until read() == expected (state that settles after a render), then say what it was if not."""
    for _ in range(timeout // 50):
        value = read()
        if value == expected:
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"{what}: expected {expected!r}, got {read()!r}")


def expect_names(page, expected, ordered=False):
    settle(page, lambda: names(page) if ordered else sorted(names(page)), expected, "container names")


def shot(page, screens, name, full=True):
    if screens:
        page.wait_for_timeout(250)
        page.screenshot(path=str(screens / name), full_page=full)


def open_page(browser, problems, width=1440, height=900, role="administrator", path="/containers"):
    page = browser.new_page(viewport={"width": width, "height": height}, has_touch=width < 600)
    watch(page, problems)
    fixture = ContainersHousehold(HOST, role=role)
    page.route(f"{BASE}/**", fixture.respond)
    page.goto(f"{BASE}{path}")
    page.get_by_role("heading", name="Containers", level=1).wait_for()
    page.locator("a.container-name").first.wait_for()
    return page, fixture


def desktop(browser, checks, problems, screens):
    page, fixture = open_page(browser, problems)
    table = page.locator("table.containers-table")
    table.wait_for()
    settle(page, lambda: len(names(page)), 11, "containers listed")
    assert not HEX64.search(table.inner_text()), "a full container ID is shown in the list"
    assert table.locator("tbody tr").first.locator("a.container-name").inner_text() == "audiobookshelf"
    assert "lscr.io/" in table.inner_text() and "jellyfin/jellyfin:10.10.3" in table.inner_text()
    expect(page.locator(".page-description")).to_contain_text("8 running · 3 stopped · 1 needs attention")
    expect(page.get_by_role("progressbar", name="CPU of prowlarr")).to_have_attribute("aria-valuetext", "91.0%, very high")
    expect(page.get_by_role("progressbar", name="Memory of lidarr")).to_have_attribute("aria-valuetext", "Not running")
    expect(page.get_by_role("button", name="Restart", exact=True)).to_have_count(8)
    expect(page.get_by_role("button", name="Start", exact=True)).to_have_count(3)
    shot(page, screens, "list-1440.png")
    checks.append("1440: table of all 11 containers, readable images, no 64-character IDs, bars on overview thresholds")

    # Filters, search, sort and grouping, all reflected in the URL and kept on reload.
    show = page.get_by_role("group", name="Show")
    show.get_by_role("button", name="Needs attention").click()
    # A stop is not attention (lidarr carries a quieter note instead).
    expect_names(page, ["transmission"])
    settle(page, lambda: query(page), "?filter=attention", "URL query")
    show.get_by_role("button", name="Running").click()
    settle(page, lambda: len(names(page)), 8, "running containers")
    assert "lidarr" not in names(page), names(page)
    show.get_by_role("button", name="Stopped").click()
    expect_names(page, ["lidarr", "photo-import", "watchtower"])
    show.get_by_role("button", name="All").click()
    search = page.get_by_role("searchbox", name="Search containers by name, image or stack")
    search.fill("download")
    expect_names(page, ["jackett", "prowlarr", "transmission"])
    expect(page.locator(".result-line")).to_contain_text("Showing 3 of 11 containers")
    search.fill("ghcr")
    expect_names(page, ["prowlarr"])
    search.fill("nothing-matches-this")
    page.get_by_text("No containers match").wait_for()
    page.get_by_role("button", name="Clear filters").first.click()
    settle(page, lambda: len(names(page)), 11, "containers after clearing filters")
    settle(page, lambda: query(page), "", "URL query after clearing filters")
    page.get_by_label("Sort").select_option("cpu")
    settle(page, lambda: names(page)[:3], ["prowlarr", "jellyfin", "transmission"], "highest CPU first")
    assert names(page)[-1] in ("lidarr", "photo-import", "watchtower"), names(page)
    page.get_by_label("Sort").select_option("name")
    show.get_by_role("button", name="Running").click()
    search.fill("media")
    shot(page, screens, "filtered-1440.png")
    page.wait_for_url(re.compile(r"filter=running.*q=media"))  # the URL is written once typing pauses
    page.reload()
    page.locator("a.container-name").first.wait_for()
    expect(page.get_by_role("group", name="Show").get_by_role("button", name="Running")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("searchbox")).to_have_value("media")
    expect_names(page, ["jellyfin", "radarr", "sonarr"])
    page.get_by_role("button", name="Clear filters").first.click()
    group = page.get_by_role("button", name="Group by stack")
    group.click()
    expect(group).to_have_attribute("aria-pressed", "true")
    settle(page, lambda: query(page), "?group=stack", "URL query")
    expect(page.locator(".group-heading")).to_have_count(3)
    headings = texts(page.locator(".group-heading"))
    assert [h.split("\n")[0].strip() for h in headings] == ["downloads", "media", "Not in a stack"], headings
    assert "3 of 4 running" in headings[1] and "3 of 3 running" in headings[0] and "2 of 4 running" in headings[2], headings
    expect(page.locator('th[scope="colgroup"]')).to_have_count(3)
    shot(page, screens, "grouped-1440.png")
    show.get_by_role("button", name="Needs attention").click()
    expect(page.locator(".group-heading")).to_have_count(1)
    expect(page.locator(".group-heading").first).to_contain_text("1 shown")
    page.goto(f"{BASE}/containers?group=stack&filter=stopped&sort=memory")
    page.locator(".group-heading").first.wait_for()
    expect(page.get_by_role("group", name="Show").get_by_role("button", name="Stopped")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_label("Sort")).to_have_value("memory")
    page.goto(f"{BASE}/containers")
    page.locator("a.container-name").first.wait_for()
    checks.append("filters (incl. needs attention), search, sort and group by stack with running-of-total; URL reproduces the view")

    # Actions menu, keyboard only.
    more = page.get_by_role("button", name="More actions for jellyfin")
    more.focus()
    page.keyboard.press("Enter")
    menu = page.get_by_role("menu", name="More actions for jellyfin")
    menu.wait_for()
    expect(more).to_have_attribute("aria-expanded", "true")
    start = menu.get_by_role("menuitem", name="Start", exact=True)
    expect(start).to_be_focused()
    expect(start).to_be_disabled()
    expect(start).to_contain_text("It is already running")
    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("menuitem", name="Stop", exact=True)).to_be_focused()
    page.keyboard.press("End")
    expect(menu.get_by_role("menuitem", name="Details", exact=True)).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(start).to_be_focused()
    page.keyboard.press("l")
    expect(menu.get_by_role("menuitem", name="Logs", exact=True)).to_be_focused()
    shot(page, screens, "menu-1440.png", full=False)
    page.keyboard.press("Enter")  # an aria-disabled item does nothing; Logs opens the log dialog
    page.get_by_role("dialog", name="Logs · jellyfin").wait_for()
    page.keyboard.press("Escape")
    page.get_by_role("dialog", name="Logs · jellyfin").wait_for(state="hidden")
    expect(more, "focus did not return to the menu button").to_be_focused()
    page.keyboard.press("ArrowDown")
    menu.wait_for()
    start = menu.get_by_role("menuitem", name="Start", exact=True)
    start.press("Enter")
    expect(menu).to_be_visible()
    expect(page.locator("dialog[open]"), "an unavailable item opened a dialog").to_have_count(0)
    page.keyboard.press("Escape")
    menu.wait_for(state="hidden")
    expect(more).to_be_focused()
    more.click()
    menu.wait_for()
    page.mouse.click(5, 5)
    menu.wait_for(state="hidden")
    checks.append("actions menu: Enter/arrows/Home/End/type-ahead, unavailable items focusable with a reason, Escape returns focus, click outside closes")

    # Restart through the primary action: preview, approve, the row follows the job.
    row = page.locator("tr", has=page.locator("a.container-name", has_text="sonarr"))
    restart = row.get_by_role("button", name="Restart", exact=True)
    restart.click()
    dialog = page.get_by_role("dialog", name="Restart sonarr")
    dialog.get_by_role("button", name="Approve and restart").wait_for()
    # The plan details arrive after the button: wait for them (CI failed on a bare read here).
    expect(dialog).to_contain_text("linuxserver/sonarr:latest")
    expect(dialog.get_by_role("button", name="Approve and restart")).to_be_enabled()
    shot(page, screens, "approve-1440.png", full=False)
    for _ in range(6):
        page.keyboard.press("Tab")
        expect(page.locator("dialog[open]:focus, dialog[open] :focus"), "focus left the dialog").to_have_count(1)
    fixture.hold_jobs = True
    dialog.get_by_role("button", name="Approve and restart").click()
    dialog.wait_for(state="hidden")
    expect(restart).to_be_focused()
    badge = row.locator(".row-job")
    badge.wait_for()
    expect(badge).to_have_text(re.compile(r"^Restart queued"))
    expect(row.get_by_role("button", name="Restart", exact=True)).to_be_disabled()
    page.get_by_role("heading", name="Recent container operations").wait_for()
    expect(page.locator(".job-row").first).to_contain_text("Restart · sonarr · 000000000000")
    badge.click()
    until(lambda: job_row_focused(page), page, what="focus on the job row")
    overviews = fixture.overview_calls
    fixture.hold_jobs = False
    page.locator(".job-row").first.get_by_text("succeeded", exact=True).wait_for(timeout=10000)
    badge.wait_for(state="detached")
    settle(page, lambda: fixture.overview_calls > overviews, True, "the overview re-read when the job settled")
    checks.append("restart: preview, approval, row shows the job in flight and links to it, re-reads the overview when it settles")

    # Stop from the menu: the row becomes exited without a manual refresh.
    row = page.locator("tr", has=page.locator("a.container-name", has_text="radarr"))
    more = row.get_by_role("button", name="More actions for radarr")
    more.click()
    page.get_by_role("menuitem", name="Stop", exact=True).click()
    stop = page.get_by_role("dialog", name="Stop radarr")
    stop.get_by_role("button", name="Approve and stop").click()
    stop.wait_for(state="hidden")
    expect(more).to_be_focused()
    row.get_by_text("exited", exact=True).wait_for(timeout=10000)
    row.get_by_role("button", name="Start", exact=True).wait_for()
    assert fixture.jobs[-1]["plan"]["operation"] == "stop", fixture.jobs[-1]["plan"]
    checks.append("stop from the actions menu: focus returns to the menu button, the row turns exited by itself")

    # Logs: tail, truncation, auto-refresh only while open and visible, wrap and copy.
    calls = len(fixture.log_calls)
    logs_button = page.locator("tr", has=page.locator("a.container-name", has_text="jellyfin")).get_by_role("button", name="Logs", exact=True)
    logs_button.click()
    logs = page.get_by_role("dialog", name="Logs · jellyfin")
    logs.locator(".container-logs").wait_for()
    logs.get_by_text("Showing the last 100 lines.").wait_for()
    settle(page, lambda: fixture.log_calls[calls:], [100], "log reads")
    logs.get_by_label("Lines to show").select_option("200")
    logs.get_by_text("Output reached the size limit.", exact=True).wait_for()
    logs.get_by_text("Showing the newest 141 of the last 200 lines.").wait_for()
    logs.get_by_label("Lines to show").select_option("50")
    logs.get_by_text("Showing the last 50 lines.").wait_for()
    settle(page, lambda: fixture.log_calls[calls:], [100, 200, 50], "log reads")
    expect(logs.get_by_text("Output reached the size limit.", exact=True)).to_have_count(0)
    wrap = logs.get_by_role("button", name="Wrap lines")
    expect(wrap).to_have_attribute("aria-pressed", "true")
    wrap.click()
    expect(logs.locator(".container-logs")).to_have_class(re.compile(r"\bnowrap\b"))
    auto = logs.get_by_role("button", name="Auto-refresh off")
    before = len(fixture.log_times)
    switched = time.monotonic()
    auto.click()
    logs.get_by_role("button", name="Auto-refresh on").wait_for()
    # One read every 5 s, timed where the fixture receives them: no read at
    # once, the first about 5 s after switching on, the next about 5 s later.
    settle(page, lambda: len(fixture.log_times) - before >= 2, True, "two auto-refresh reads", timeout=16000)
    first, second = fixture.log_times[before:before + 2]
    assert 4.0 <= first - switched <= 7.0, f"first auto-refresh read {first - switched:.1f} s after switching on"
    assert 4.0 <= second - first <= 6.5, f"auto-refresh reads {second - first:.1f} s apart"
    assert fixture.log_calls[before:before + 2] == [50, 50], fixture.log_calls[before:]
    shot(page, screens, "logs-1440.png", full=False)
    page.keyboard.press("Escape")
    logs.wait_for(state="hidden")
    expect(logs_button).to_be_focused()
    after = len(fixture.log_calls)
    page.wait_for_timeout(6000)
    assert len(fixture.log_calls) == after, "logs were read after the dialog closed"
    logs_button.click()
    logs.locator(".container-logs").wait_for()
    expect(logs.get_by_role("button", name="Auto-refresh off")).to_have_count(1)
    settle(page, lambda: fixture.log_calls[-1], 50, "the reopened dialog's line count")
    page.keyboard.press("Escape")
    lidarr = page.locator("tr", has=page.locator("a.container-name", has_text="lidarr"))
    lidarr.get_by_role("button", name="Logs", exact=True).click()
    page.get_by_role("dialog", name="Logs · lidarr").get_by_text("Showing all 3 lines").wait_for()
    page.keyboard.press("Escape")
    checks.append("logs: tail 50/100/200 sent to the API, truncation notice, line note, wrap, auto-refresh every 5 s that stops on close")

    # Detail drawer: deep link, identity with copy, operations, mounts read once.
    storage = fixture.storage_calls
    name = page.get_by_role("link", name="jellyfin", exact=True)
    name.click()
    drawer = page.get_by_role("dialog", name="jellyfin")
    drawer.wait_for()
    settle(page, lambda: query(page), "?container=jellyfin", "URL query")
    for fragment in ("0" * 63 + "1", "Docker Hub", "10.10.3"):
        expect(drawer).to_contain_text(fragment)
    drawer.get_by_text("/srv/config/jellyfin").wait_for()
    expect(drawer).to_contain_text("read-only")
    expect(drawer.locator(".detail-facts")).to_contain_text("2026")
    settle(page, lambda: fixture.storage_calls, storage + 1, "storage-dependency reads")
    drawer.get_by_role("button", name="Copy container ID").wait_for()
    expect(drawer.get_by_role("button", name="Start", exact=True)).to_have_count(0)
    shot(page, screens, "detail-1440.png", full=False)
    page.keyboard.press("Escape")
    drawer.wait_for(state="hidden")
    until(lambda: query(page) == "", page, what="the drawer's query cleared")
    until(lambda: page.locator(":focus").filter(has_text=re.compile(r"^jellyfin$")).count() == 1, page, what="focus back on jellyfin")
    page.goto(f"{BASE}/containers?container=sonarr")
    drawer = page.get_by_role("dialog", name="sonarr")
    drawer.wait_for()
    drawer.get_by_text("Your recent operations").wait_for()
    drawer.locator(".detail-jobs li").first.get_by_text("succeeded").wait_for()
    drawer.get_by_role("link", name="Details").first.click()
    drawer.wait_for(state="hidden")
    until(lambda: job_row_focused(page), page, what="focus on the job row")
    page.goto(f"{BASE}/containers?container=no-such-thing")
    page.get_by_text("No container named “no-such-thing” is reported").wait_for()
    page.keyboard.press("Escape")
    checks.append("detail drawer: deep link, full ID with copy, image parts, start time and mounts (one read), operations link, focus return")

    # A stale Docker source: statuses kept with a warning, readings unknown.
    fixture.stale_docker = True
    page.get_by_role("button", name="Refresh now").click()
    page.get_by_text("Docker readings are out of date").wait_for()
    expect(page.get_by_role("progressbar", name="CPU of prowlarr")).to_have_attribute("aria-valuetext", re.compile(r"^Unknown"))
    expect(page.locator("table.containers-table")).not_to_contain_text("91.0%")
    shot(page, screens, "stale-1440.png", full=False)
    fixture.stale_docker = False
    fixture.overview_down = True
    page.get_by_role("button", name="Refresh now").click()
    page.get_by_role("alert").filter(has_text="The latest observation").wait_for()
    fixture.overview_down = False
    checks.append("stale Docker source: warning, CPU and memory Unknown; a failed refresh keeps the list and says so")
    page.close()


def first_load(browser, checks, problems):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    watch(page, problems)
    fixture = ContainersHousehold(HOST)
    fixture.overview_down = True
    page.route(f"{BASE}/**", fixture.respond)
    page.goto(f"{BASE}/containers")
    alert = page.get_by_role("alert").filter(has_text="Host observations")
    alert.wait_for()
    fixture.overview_down = False
    alert.get_by_role("button", name="Try again").click()
    page.locator("a.container-name").first.wait_for()
    fixture.containers.clear()
    page.get_by_role("button", name="Refresh now").click()
    page.get_by_text("No containers reported").wait_for()
    checks.append("first load failing shows an error with retry; an empty host says no containers are reported")
    page.close()


def page_small_targets(page):
    """Everything pressable in the page below 44 px high (text inside a paragraph excepted)."""
    return small_targets(page, "main button, main a, main input, main select", exempt=("p", ".state-support"))


def mobile(browser, checks, problems, screens):
    page, fixture = open_page(browser, problems, width=390, height=844)
    expect(page.locator("li.container-card")).to_have_count(11)
    expect(page.locator("table.containers-table")).to_have_count(0)
    assert no_overflow(page)
    assert not page_small_targets(page), page_small_targets(page)
    shot(page, screens, "list-390.png")
    page.get_by_role("button", name="Group by stack").click()
    expect(page.locator(".group-heading").first).to_be_visible()
    assert no_overflow(page)
    assert not page_small_targets(page), page_small_targets(page)
    shot(page, screens, "grouped-390.png")
    more = page.get_by_role("button", name="More actions for transmission")
    more.scroll_into_view_if_needed()
    more.click()
    menu = page.get_by_role("menu", name="More actions for transmission")
    menu.wait_for()
    box = menu.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390, box
    shot(page, screens, "menu-390.png", full=False)
    page.keyboard.press("Escape")
    page.get_by_role("link", name="jellyfin", exact=True).click()
    drawer = page.get_by_role("dialog", name="jellyfin")
    drawer.wait_for()
    box = drawer.bounding_box()
    assert box["width"] <= 390.5, box
    assert no_overflow(page)
    shot(page, screens, "detail-390.png", full=False)
    page.keyboard.press("Escape")
    page.locator("li.container-card", has=page.locator("a.container-name", has_text="jellyfin")).get_by_role("button", name="Logs", exact=True).click()
    page.get_by_role("dialog", name="Logs · jellyfin").locator(".container-logs").wait_for()
    assert no_overflow(page)
    shot(page, screens, "logs-390.png", full=False)
    page.keyboard.press("Escape")
    checks.append("390 px: cards, no horizontal overflow, 44 px targets, menu inside the viewport, full-width drawer and logs")
    page.close()


def operator(browser, checks, problems):
    page, fixture = open_page(browser, problems, role="operator", path="/containers?container=jellyfin")
    drawer = page.get_by_role("dialog", name="jellyfin")
    drawer.wait_for()
    drawer.get_by_text("Storage mounts are shown to accounts that may manage storage").wait_for()
    drawer.get_by_role("button", name="Restart", exact=True).wait_for()
    assert fixture.storage_calls == 0, "an operator's drawer read storage mounts"
    checks.append("operator: lifecycle controls, no storage read and a plain explanation instead of mounts")
    page.close()


def viewer(browser, checks, problems, screens):
    page, fixture = open_page(browser, problems, role="viewer")
    for label in ["Start", "Stop", "Restart", "Logs"]:
        assert page.get_by_role("button", name=label, exact=True).count() == 0, label
    assert page.get_by_role("button", name=re.compile("^More actions")).count() == 0
    assert page.get_by_role("heading", name="Recent container operations").count() == 0
    page.get_by_role("link", name="sonarr", exact=True).click()
    drawer = page.get_by_role("dialog", name="sonarr")
    drawer.wait_for()
    expect(drawer.get_by_role("button", name="Restart", exact=True)).to_have_count(0)
    expect(drawer).not_to_contain_text("Your recent operations")
    page.keyboard.press("Escape")
    shot(page, screens, "viewer-1440.png")
    forbidden = [p for p, _ in fixture.calls if p.startswith(("/api/v1/container", "/api/v1/storage", "/api/v1/jobs"))]
    assert not forbidden, forbidden
    checks.append("viewer: no lifecycle, log or menu controls, no operations list and no reads for them")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--screens", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    checks, problems = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path="/usr/bin/google-chrome",
            headless=True,
            args=["--disable-dev-shm-usage"],
        )
        try:
            desktop(browser, checks, problems, args.screens)
            first_load(browser, checks, problems)
            mobile(browser, checks, problems, args.screens)
            operator(browser, checks, problems)
            viewer(browser, checks, problems, args.screens)
            assert not problems, problems
        finally:
            browser.close()
    (args.output / "result.json").write_text(
        json.dumps({"checks": checks, "live_host_operations": 0}, indent=2) + "\n"
    )
    print(f"Containers browser checks passed ({len(checks)}).")


if __name__ == "__main__":
    main()
