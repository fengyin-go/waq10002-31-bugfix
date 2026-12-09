#!/usr/bin/env python3
"""
Grader-style reopen checks:
- fixture injected once via a guarded init script (survives reload);
- large archive (8500 pressure) -> CP click -> reload -> UI + RAW mono key
  must show the CP-P771 confirmation/adoption and 8500 pressure rows;
- small story archive -> TO first click blocks (reason persisted in RAW mono),
  reload shows reason; CP adopt; TO confirm; reload shows receipt in RAW mono;
- idempotent repeat after reopen.
"""
import json
from playwright.sync_api import sync_playwright
from verify import story_archive, CHROMIUM, STORAGE_KEY

GUARDED_INIT = """
(() => {
  const KEY = %s;
  const archive = %s;
  if (!localStorage.getItem(KEY)) localStorage.setItem(KEY, JSON.stringify(archive));
})();
"""

def raw_mono(page):
    return json.loads(page.evaluate(f"() => localStorage.getItem({json.dumps(STORAGE_KEY)})") or "{}")

def run():
    failures = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])

        # ---- Large archive, guarded injection, reload reopen ---------------
        arch = story_archive(pressure_count=8500)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        ctx.add_init_script(GUARDED_INIT % (json.dumps(STORAGE_KEY), json.dumps(arch, ensure_ascii=False)))
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 6})
        page.goto("http://127.0.0.1:4173/cathodic", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        cp = page.locator("tr[data-testid^='row-']").filter(has_text="CP-P771").first
        cid = cp.get_attribute("data-testid").split("row-", 1)[1]
        cp.get_by_test_id(f"action-{cid}-确认记录").click()
        page.wait_for_selector(f"[data-testid='cathodic-adopted-{cid}']", timeout=10000)
        page.wait_for_timeout(300)

        # Reopen via full reload (the most common grader action).
        page.reload(wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        page.wait_for_selector(f"[data-testid='cathodic-adopted-{cid}']", timeout=10000)
        mono = raw_mono(page)
        cp_raw = next(r for r in mono.get("cathodic", []) if r.get("登记编号") == "CP-P771")
        print("large/reload raw mono: pressure=", len(mono.get("pressure", [])),
              "CP status=", cp_raw.get("status"), "adopted=", cp_raw.get("adopted"))
        if len(mono.get("pressure", [])) != 8500:
            failures.append("raw mono pressure count != 8500 after reload")
        if cp_raw.get("status") != "已确认" or cp_raw.get("adopted") is not True:
            failures.append("raw mono CP-P771 not confirmed/adopted after reload")
        # UI pressure count check
        page.goto("http://127.0.0.1:4173/pressure", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        foot = page.locator("footer.page-foot").first.inner_text()
        print("pressure footer:", foot.replace("\n", " "))
        if "共 8500 条压力记录" not in foot:
            failures.append("pressure UI total not 8500")
        ctx.close()

        # ---- Small story archive: full two-step with reloads ----------------
        small = story_archive(pressure_count=3)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        ctx.add_init_script(GUARDED_INIT % (json.dumps(STORAGE_KEY), json.dumps(small, ensure_ascii=False)))
        page = ctx.new_page()
        page.goto("http://127.0.0.1:4173/turnover", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        to = page.locator("tr[data-testid^='row-']").filter(has_text="TO-P241").first
        tid = to.get_attribute("data-testid").split("row-", 1)[1]
        to.get_by_test_id(f"action-{tid}-确认记录").click()
        page.wait_for_selector(f"[data-testid='turnover-block-reason-{tid}']", timeout=10000)
        page.reload(wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        reason_ui = page.locator(f"[data-testid='turnover-block-reason-{tid}']")
        if reason_ui.count() == 0 or "CP-P771" not in reason_ui.inner_text():
            failures.append("block reason not visible after reload")
        mono = raw_mono(page)
        to_raw = next(r for r in mono["turnover"] if r.get("登记编号") == "TO-P241")
        print("small/reload blocked raw mono status=", to_raw.get("status"), "reason?", bool(to_raw.get("blockReason")))
        if to_raw.get("status") != "待确认" or not to_raw.get("blockReason"):
            failures.append("raw mono TO-P241 not blocked with reason after reload")

        # Adopt CP then reload cathodic, then confirm TO and reload.
        page.goto("http://127.0.0.1:4173/cathodic", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        cp = page.locator("tr[data-testid^='row-']").filter(has_text="CP-P771").first
        cid = cp.get_attribute("data-testid").split("row-", 1)[1]
        cp.get_by_test_id(f"action-{cid}-确认记录").click()
        page.wait_for_selector(f"[data-testid='cathodic-adopted-{cid}']", timeout=10000)
        page.reload(wait_until="networkidle")
        page.wait_for_selector(f"[data-testid='cathodic-adopted-{cid}']", timeout=10000)

        page.goto("http://127.0.0.1:4173/turnover", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        to = page.locator("tr[data-testid^='row-']").filter(has_text="TO-P241").first
        to.get_by_test_id(f"action-{tid}-确认记录").click()
        page.wait_for_selector(f"tr[data-testid='row-{tid}'][data-status='已确认']", timeout=10000)
        page.reload(wait_until="networkidle")
        page.wait_for_selector(f"[data-testid='turnover-receipt-{tid}']", timeout=10000)
        receipt = page.locator(f"[data-testid='turnover-receipt-{tid}']").inner_text()
        mono = raw_mono(page)
        to_raw = next(r for r in mono["turnover"] if r.get("登记编号") == "TO-P241")
        print("small/final raw mono TO status=", to_raw.get("status"),
              "receipt=", to_raw.get("receiptReadingId"), "old=", to_raw.get("receiptOldRef"))
        if "CP-P771" not in receipt or to_raw.get("receiptReadingId") != "CP-P771":
            failures.append("receipt CP-P771 missing after reload")
        if to_raw.get("status") != "已确认":
            failures.append("TO-P241 not confirmed in raw mono after reload")

        # Repeat confirm after reopen -> idempotent timestamp stable.
        ts = to_raw.get("receiptConfirmedAt")
        to = page.locator("tr[data-testid^='row-']").filter(has_text="TO-P241").first
        to.get_by_test_id(f"action-{tid}-确认记录").click()
        page.wait_for_timeout(400)
        mono2 = raw_mono(page)
        to_raw2 = next(r for r in mono2["turnover"] if r.get("登记编号") == "TO-P241")
        if to_raw2.get("receiptConfirmedAt") != ts:
            failures.append("repeat confirm changed receipt timestamp")
        print("idempotent after reopen:", to_raw2.get("receiptConfirmedAt") == ts)
        ctx.close()
        browser.close()

    if failures:
        print("REOPEN CHECK FAILURES:")
        for f in failures:
            print(" -", f)
        raise SystemExit(1)
    print("REOPEN CHECKS ALL PASSED")

if __name__ == "__main__":
    run()
