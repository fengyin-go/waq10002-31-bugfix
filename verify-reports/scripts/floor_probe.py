#!/usr/bin/env python3
"""Decompose click->first-timer latency under 6x throttle on the heavy archive."""
import json
import statistics
from playwright.sync_api import sync_playwright
from verify import story_archive, fixture_init_script, PROBE_INIT, CHROMIUM

FLOOR_PROBE = r"""
window.__floor = { clickAt: 0, firstAt: null, delta: null, kind: null };
(function () {
  const orig = window.setTimeout.bind(window);
  window.setTimeout = function (fn, ms, ...args) {
    const wrapped = function (...a) {
      if (window.__floor.clickAt && window.__floor.firstAt === null) {
        window.__floor.firstAt = performance.now();
      }
      if (typeof fn === 'function') return fn.apply(this, a);
      return fn;
    };
    return orig(wrapped, ms, ...args);
  };
  document.addEventListener('click', function (e) {
    window.__floor.kind = (e.target && e.target.getAttribute && e.target.getAttribute('data-testid')) || 'other';
    window.__floor.clickAt = performance.now();
    window.__floor.firstAt = null;
    window.__floor.delta = null;
    window.setTimeout(function () {
      if (window.__floor.firstAt === null) window.__floor.firstAt = performance.now();
      window.__floor.delta = window.__floor.firstAt - window.__floor.clickAt;
    }, 0);
  }, true);
})();
"""

def measure(page, locator, n=5):
    deltas = []
    for i in range(n):
        locator.click()
        page.wait_for_function("() => window.__floor && window.__floor.delta != null", timeout=10000)
        d = page.evaluate("() => window.__floor.delta")
        kind = page.evaluate("() => window.__floor.kind")
        deltas.append(round(d, 2))
        page.wait_for_timeout(150)
    return deltas, kind

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                 args=["--no-sandbox", "--disable-dev-shm-usage"])
    arch = story_archive()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    ctx.add_init_script(FLOOR_PROBE)
    ctx.add_init_script(fixture_init_script(arch))
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 6})
    page.goto("http://127.0.0.1:4173/cathodic", wait_until="networkidle")
    page.wait_for_selector("table.data-table tbody tr", timeout=15000)
    page.wait_for_timeout(800)

    cp = page.locator("tr[data-testid^='row-']").filter(has_text="CP-P771").first
    cp_id = cp.get_attribute("data-testid").split("row-", 1)[1]
    cp_btn = cp.get_by_test_id(f"action-{cp_id}-确认记录")

    # 1) Real CP confirm click (already adopted after first; handler is idempotent-ish).
    d1, k1 = measure(page, cp_btn, 5)
    print("CP confirm clicks:", d1, "median", statistics.median(d1), "kind", k1)

    # 2) Neutral reset-filters button (reload only, no save).
    reset_btn = page.get_by_test_id("reset")
    d2, k2 = measure(page, reset_btn, 5)
    print("reset button clicks:", d2, "median", statistics.median(d2), "kind", k2)

    # 3) Query button (form submit -> reload).
    query_btn = page.get_by_test_id("query")
    d3, k3 = measure(page, query_btn, 5)
    print("query button clicks:", d3, "median", statistics.median(d3), "kind", k3)

    # 4) A plain non-interactive heading click (no handler).
    h2 = page.locator("h2", has_text="阴极保护")
    d4, k4 = measure(page, h2, 5)
    print("h2 clicks:", d4, "median", statistics.median(d4), "kind", k4)

    # 5) Same CP click with throttling OFF.
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
    page.wait_for_timeout(500)
    d5, _ = measure(page, cp_btn, 5)
    print("CP clicks no throttle:", d5, "median", statistics.median(d5))

    browser.close()
