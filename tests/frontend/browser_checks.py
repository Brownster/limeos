"""CSP-safe browser checks shared by the tests in tests/frontend.

The UI is served under `script-src 'self'` without 'unsafe-eval'. Playwright
(1.62) runs page.evaluate, locator.evaluate, evaluate_all, evaluate_handle,
wait_for_function, all_inner_texts and all_text_contents (the last two via
eval_on_selector_all) by calling `globalThis.eval` in the page's main world,
which such a CSP forbids, so those calls fail in a browser that enforces it.
Locator actions, expectations and queries run in Playwright's isolated
utility world and are fine. Use these helpers instead of page evaluation;
the Chrome DevTools Protocol helpers below read browser state without
evaluating a string in the page.
"""

from playwright.sync_api import Page

# Some Chrome builds let DevTools-initiated eval through a page's CSP, so a
# stray page.evaluate passes locally and fails in CI. This init script makes
# every main-world eval fail everywhere, the way an enforcing browser does.
# The app never uses eval (its CSP forbids it), so only test code can trip it.
FORBID_PAGE_EVAL = """
Object.defineProperty(globalThis, "eval", {
  value: function () {
    throw new EvalError("page-world eval is forbidden in these tests: the UI's CSP has no 'unsafe-eval'; use tests/frontend/browser_checks.py");
  },
});
"""


def forbid_page_eval(page: Page) -> None:
    page.add_init_script(FORBID_PAGE_EVAL)


def _cdp(page: Page, method: str, params: dict | None = None) -> dict:
    session = page.context.new_cdp_session(page)
    try:
        return session.send(method, params or {})
    finally:
        session.detach()


def horizontal_overflow(page: Page) -> float:
    """CSS pixels by which the document is wider than the viewport (0 when it fits)."""
    metrics = _cdp(page, "Page.getLayoutMetrics")
    content = metrics["cssContentSize"]["width"]
    viewport = metrics["cssLayoutViewport"]["clientWidth"]
    return max(0.0, content - viewport)


def fits_viewport(page: Page) -> bool:
    return horizontal_overflow(page) <= 1


def cdp_value(page: Page, expression: str):
    """Read one value from the page through DevTools (not page eval).

    For probes that only JavaScript can answer (a global the page must not
    have set, a native binding). Prefer locators for anything in the DOM.
    """
    reply = _cdp(page, "Runtime.evaluate", {"expression": expression, "returnByValue": True})
    if "exceptionDetails" in reply:
        raise AssertionError(reply["exceptionDetails"].get("exception", {}).get("description", reply["exceptionDetails"]))
    return reply["result"].get("value")


def focus_within(page: Page, scope: str) -> bool:
    """Whether keyboard focus is on `scope` or inside it (a CSS selector)."""
    return page.locator(f"{scope}:focus, {scope} :focus").count() == 1


def texts(locator) -> list:
    """Inner text of every match (all_inner_texts evaluates in the page; this does not)."""
    return [item.inner_text() for item in locator.all()]


def is_focused(locator) -> bool:
    """Whether `locator` has keyboard focus now (no waiting; expect(...).to_be_focused() waits)."""
    return locator.and_(locator.page.locator(":focus")).count() == 1


def until(predicate, page: Page, timeout: int = 5000, what: str = "condition") -> None:
    """Poll a Python predicate (which may use locators) until it holds."""
    for _ in range(max(1, timeout // 50)):
        if predicate():
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"never true: {what}")


def small_targets(page: Page, selector: str = "main button, main a, header button",
                  exempt: tuple = ("table", "p", ".state-support", ".link-list")) -> list:
    """Visible controls matching `selector` under 44 px tall, as (name, height).

    Controls inside an `exempt` ancestor (a tag name or a .class) are skipped:
    inline links in prose, controls inside data tables.
    """
    parts = []
    for item in exempt:
        if item.startswith("."):
            parts.append(f"ancestor::*[contains(concat(' ', normalize-space(@class), ' '), ' {item[1:]} ')]")
        else:
            parts.append(f"ancestor::{item}")
    inside = ("xpath=" + " | ".join(parts)) if parts else None
    small = []
    for control in page.locator(selector).all():
        if not control.is_visible() or (inside and control.locator(inside).count()):
            continue
        box = control.bounding_box()
        if box and round(box["height"]) < 44:
            small.append((control.inner_text().strip() or control.get_attribute("aria-label"), round(box["height"])))
    return small


def scrolls_horizontally(page: Page, region, marker) -> bool:
    """Whether `region` scrolls sideways: wheel over it and watch `marker` move."""
    before = marker.bounding_box()["x"]
    region.hover()
    page.mouse.wheel(2000, 0)
    page.wait_for_timeout(150)
    moved = marker.bounding_box()["x"] < before - 1
    page.mouse.wheel(-2000, 0)
    return moved
