#!/usr/bin/env python3
"""Microbenchmark storage costs with the 8500-row archive under 6x throttle."""
import json
from playwright.sync_api import sync_playwright
from verify import story_archive, fixture_init_script, STORAGE_KEY, CHROMIUM

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                 args=["--no-sandbox", "--disable-dev-shm-usage"])
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    arch = story_archive()
    ctx.add_init_script(fixture_init_script(arch))
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 6})
    page.goto("http://127.0.0.1:4173/", wait_until="networkidle")
    page.wait_for_timeout(500)

    info = page.evaluate("""() => {
      const raw = localStorage.getItem('pipeline-patrol:entries');
      const parsed = JSON.parse(raw);
      const out = { rawBytes: raw.length, pressureRows: parsed.pressure.length };
      // cost of JSON.stringify whole archive
      let t = performance.now();
      for (let i = 0; i < 5; i++) JSON.stringify(parsed);
      out.stringifyWholeMs = (performance.now() - t) / 5;
      // cost of stringify just cathodic
      t = performance.now();
      for (let i = 0; i < 5; i++) JSON.stringify(parsed.cathodic);
      out.stringifyCathodicMs = (performance.now() - t) / 5;
      // cost of full setItem (stringify + write)
      t = performance.now();
      for (let i = 0; i < 5; i++) localStorage.setItem('pipeline-patrol:entries', JSON.stringify(parsed));
      out.setItemWholeMs = (performance.now() - t) / 5;
      // cost of small setItem
      t = performance.now();
      for (let i = 0; i < 5; i++) localStorage.setItem('cp-probe-small', JSON.stringify(parsed.cathodic));
      out.setItemSmallMs = (performance.now() - t) / 5;
      // simulated click-path save: spread + stringify + setItem once
      const next = { ...parsed, cathodic: parsed.cathodic };
      t = performance.now();
      localStorage.setItem('pipeline-patrol:entries', JSON.stringify(next));
      out.clickSaveMs = performance.now() - t;
      return out;
    }""")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    browser.close()
