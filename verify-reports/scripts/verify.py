#!/usr/bin/env python3
"""
CP (cathodic/turnover) repair verification harness.

Modes:
  perf        : 5 independent archives (story fixture + 8500 pressure rows),
                Chromium production build, CPU throttle 6x, one real click on
                the CP-P771 cathodic confirm button per archive; measure
                click -> first timer callback; report median.
  functional  : black-box checks for the leakage regression and the
                TO-P241 / CP-P771 reconciliation contract.
  all         : both.

The script talks to a static server already serving frontend/dist (see serve.mjs).
It uses the system Chromium via executable_path.
"""
import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

CHROMIUM = "/usr/bin/chromium"
STORAGE_KEY = "pipeline-patrol:entries"
REPORT_DIR = Path("/tmp/cp-verify/report")
DATA_DIR = Path("/tmp/cp-verify/data")
REPORT_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

CPU_RATE = 6
PRESSURE_COUNT = 8500
RUNS = 5


# ---------------------------------------------------------------- fixtures

def pressure_rows(n: int):
    rows = []
    for i in range(1, n + 1):
        rows.append({
            "id": i,
            "status": "已确认" if i % 3 else "待确认",
            "pending": i % 3 == 0,
            "abnormal": False,
            "压力数值": f"{1.20 + (i % 50) / 10:.2f} MPa",
            "记录桩号": f"P{i % 200:03d}",
            "记录时刻": f"2026-12-0{(i % 9) + 1} {8 + (i % 12):02d}:{i % 60:02d}",
            "登记编号": f"PRES-{i:05d}",
            "负责人": f"压力巡检-{i % 12}班",
            "生效版本": "v2026.12",
            "附注": f"无关压力归档条目 {i}，用于压测列表与持久化路径",
        })
    return rows


def story_archive(pressure_count: int = PRESSURE_COUNT, contaminated_sample: bool = True):
    """The rich acceptance archive from the task narrative."""
    cathodic = [
        {
            "id": 101,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "保护点位": "东站 P24 阴极保护桩",
            "电位读数": "-0.86 V",
            "测量时刻": "2026-12-08 09:10",
            "登记编号": "CATH-0003",
            "负责人": "东站值班员",
            "生效版本": "v2026.11",
            "附注": "东站 P24 旧读数 CATH-0003，本站历史台账原记录",
        },
        {
            "id": 102,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "保护点位": "西站 P17 阴极保护桩",
            "电位读数": "-0.92 V",
            "测量时刻": "2026-12-08 10:05",
            "登记编号": "CATH-0003",
            "负责人": "西站值班员",
            "生效版本": "v2026.11",
            "附注": "西站 P17 同号读数 CATH-0003，西站已确认台账",
        },
        {
            "id": 103,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "保护点位": "东站 P24 补测点",
            "电位读数": "-0.91 V",
            "测量时刻": "2026-12-09 07:40",
            "登记编号": "CP-P771",
            "负责人": "东站值班员",
            "生效版本": "v2026.12",
            "附注": "本班补记并复核：本笔补记补的是东站 P24 这笔旧读数 CATH-0003；复核结论：通过",
        },
        {
            "id": 104,
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "保护点位": "东站 P24 补测点二",
            "电位读数": "-0.88 V",
            "测量时刻": "2026-12-09 08:05",
            "登记编号": "CP-P772",
            "负责人": "东站值班员",
            "生效版本": "v2026.12",
            "附注": "东站 P24 补记 CATH-0003，尚未复核",
        },
    ]
    if contaminated_sample:
        # The canonical seed sample CATH-0003 that the old buggy build had
        # already materialised into the archive (literal seed row, id 3).
        cathodic.append({
            "id": 3,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "保护点位": "阴极保护样例3",
            "电位读数": "阴极保护样例3",
            "测量时刻": "阴极保护样例3",
            "登记编号": "CATH-0003",
            "负责人": "阴极保护样例3",
            "生效版本": "阴极保护样例3",
            "附注": "阴极保护样例3",
        })
    turnover = [
        {
            "id": 301,
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "交班人员": "赵建国",
            "接班人员": "钱继班",
            "交接地点": "东站 P24",
            "登记编号": "TO-P241",
            "负责人": "赵建国",
            "生效版本": "v2026.12",
            "附注": "东站 P24 班组交接，读数引用旧号 CATH-0003",
        },
        {
            "id": 302,
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "交班人员": "孙磊",
            "接班人员": "周敏",
            "交接地点": "北站 K3 阀室",
            "登记编号": "TO-OTHER-09",
            "负责人": "孙磊",
            "生效版本": "v2026.12",
            "附注": "另一地点交接，不引用任何阴极保护读数",
        },
    ]
    return {
        "pressure": pressure_rows(pressure_count),
        "cathodic": cathodic,
        "turnover": turnover,
    }


def basic_archive():
    """Existing workspace with turnover only; cathodic page missing entirely."""
    return {
        "turnover": [
            {
                "id": 1,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
                "交班人员": "孙磊",
                "接班人员": "周敏",
                "交接地点": "北站 K3 阀室",
                "登记编号": "TO-OTHER-09",
                "负责人": "孙磊",
                "生效版本": "v2026.12",
                "附注": "另一地点交接，不引用读数",
            },
            {
                "id": 2,
                "status": "草稿",
                "pending": True,
                "abnormal": False,
                "交班人员": "吴海",
                "接班人员": "郑直",
                "交接地点": "南站 L7 站场",
                "登记编号": "TO-SOUTH-02",
                "负责人": "吴海",
                "生效版本": "v2026.12",
                "附注": "南站常规交接",
            },
        ],
    }


def zero_cathodic_archive():
    arch = basic_archive()
    arch["cathodic"] = []
    return arch


# ---------------------------------------------------------------- probes

PROBE_INIT = r"""
window.__cpProbe = { clickAt: 0, firstTimerAt: null, lastDelta: null, armed: false };
(function () {
  const origSetTimeout = window.setTimeout.bind(window);
  window.setTimeout = function (handler, timeout, ...args) {
    const wrapped = function (...a) {
      if (window.__cpProbe.armed && window.__cpProbe.firstTimerAt === null) {
        window.__cpProbe.firstTimerAt = performance.now();
      }
      if (typeof handler === 'function') return handler.apply(this, a);
      return handler;
    };
    return origSetTimeout(wrapped, timeout, ...args);
  };
  document.addEventListener('click', function () {
    window.__cpProbe.armed = true;
    window.__cpProbe.clickAt = performance.now();
    window.__cpProbe.firstTimerAt = null;
    window.__cpProbe.lastDelta = null;
    window.setTimeout(function () {
      if (window.__cpProbe.firstTimerAt === null) {
        window.__cpProbe.firstTimerAt = performance.now();
      }
      window.__cpProbe.lastDelta = window.__cpProbe.firstTimerAt - window.__cpProbe.clickAt;
    }, 0);
  }, true);
})();
"""


def fixture_init_script(archive: dict) -> str:
    payload = json.dumps(archive, ensure_ascii=False)
    return (
        "(() => { try { localStorage.setItem("
        + json.dumps(STORAGE_KEY)
        + ", "
        + json.dumps(payload)
        + "); } catch (e) { window.__fixtureError = String(e); } })();"
    )


def launch_browser(pw):
    return pw.chromium.launch(
        executable_path=CHROMIUM,
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-background-networking",
            "--disable-sync",
        ],
    )


def new_context(browser, archive: dict, throttle: bool):
    context = browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="zh-CN",
    )
    context.add_init_script(PROBE_INIT)
    context.add_init_script(fixture_init_script(archive))
    return context


def cdp_throttle(page, rate=CPU_RATE):
    client = page.context.new_cdp_session(page)
    client.send("Emulation.setCPUThrottlingRate", {"rate": rate})
    return client


def read_storage(page):
    raw = page.evaluate(f"() => localStorage.getItem({json.dumps(STORAGE_KEY)})")
    return json.loads(raw) if raw else {}


def effective_storage(page):
    """Merge the monolithic archive with per-module shards written in large mode."""
    return page.evaluate(
        """() => {
          const KEY = 'pipeline-patrol:entries';
          const PREFIX = 'pipeline-patrol:entries:module:';
          let eff = {};
          try { eff = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { eff = {}; }
          for (let i = 0; i < localStorage.length; i++) {
            const k = localStorage.key(i);
            if (k && k.startsWith(PREFIX)) {
              try { eff[k.slice(PREFIX.length)] = JSON.parse(localStorage.getItem(k)); } catch (e) {}
            }
          }
          return eff;
        }"""
    )


def cp_row_locator(page, code: str):
    return page.locator("tr[data-testid^='row-']").filter(has_text=code).first


# ---------------------------------------------------------------- perf mode

def run_perf(base_url: str):
    results = []
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        for run in range(1, RUNS + 1):
            archive = story_archive()
            (DATA_DIR / f"perf-archive-{run}.json").write_text(
                json.dumps(archive, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            context = new_context(browser, archive, throttle=True)
            page = context.new_page()
            cdp_throttle(page, CPU_RATE)
            errors = []
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
            page.on("console", lambda msg: errors.append(f"console-{msg.type}: {msg.text}") if msg.type == "error" else None)

            t0 = time.perf_counter()
            page.goto(f"{base_url}/cathodic", wait_until="networkidle")
            # Let the list render all rows.
            page.wait_for_selector("table.data-table tbody tr", timeout=15000)
            cp_row = cp_row_locator(page, "CP-P771")
            cp_row.wait_for(state="visible", timeout=10000)
            cp_id = cp_row.get_attribute("data-testid").split("row-", 1)[1]
            btn = cp_row.get_by_test_id(f"action-{cp_id}-确认记录")
            btn.wait_for(state="visible", timeout=5000)

            # Arm is installed by the capture click listener itself.
            btn.click()
            page.wait_for_function(
                "() => window.__cpProbe && window.__cpProbe.lastDelta != null",
                timeout=15000,
            )
            delta = page.evaluate("() => window.__cpProbe.lastDelta")
            click_wall = (time.perf_counter() - t0) * 1000

            # Give the app a tick to finish persistence / re-render.
            page.wait_for_timeout(300)

            # Reopen in a brand-new page of the same independent context.
            page2 = context.new_page()
            page2.goto(f"{base_url}/cathodic", wait_until="networkidle")
            page2.wait_for_selector("table.data-table tbody tr", timeout=15000)
            reopened = effective_storage(page2)
            cath = reopened.get("cathodic", [])
            pressure = reopened.get("pressure", [])
            cp = next((r for r in cath if r.get("登记编号") == "CP-P771"), None)
            cp_status = cp.get("status") if cp else None
            cp_adopted = bool(cp and cp.get("adopted") is True)
            cp_adopt_marker_ui = page2.locator(
                f"tr[data-testid='row-{cp_id}'] [data-testid='cathodic-adopted-{cp_id}']"
            ).count()
            pressure_count = len(pressure)

            # UI cross-check of the reopened CP row.
            ui_cp_row = cp_row_locator(page2, "CP-P771")
            ui_text = ui_cp_row.inner_text() if ui_cp_row.count() else ""
            ui_shows_confirmed = "已确认" in ui_text

            run_result = {
                "run": run,
                "click_to_first_timer_ms": round(delta, 3),
                "cp_p771_status_after_reopen": cp_status,
                "cp_p771_adopted_flag": cp_adopted,
                "cp_adopted_badge_in_ui": cp_adopt_marker_ui > 0,
                "cp_row_shows_confirmed_ui": ui_shows_confirmed,
                "cathodic_count": len(cath),
                "pressure_count": pressure_count,
                "pressure_ok": pressure_count == PRESSURE_COUNT,
                "page_errors": errors,
                "wall_click_to_settle_ms": round(click_wall, 1),
            }
            results.append(run_result)
            print(f"[perf run {run}] delta={delta:.3f} ms  cp_status={cp_status} "
                  f"adopted={cp_adopted} ui_badge={cp_adopt_marker_ui>0} "
                  f"pressure={pressure_count} errors={len(errors)}")
            context.close()
        browser.close()

    deltas = [r["click_to_first_timer_ms"] for r in results]
    summary = {
        "protocol": {
            "browser": CHROMIUM,
            "cpu_throttling_rate": CPU_RATE,
            "pressure_rows": PRESSURE_COUNT,
            "runs": RUNS,
            "metric": "click capture timestamp -> first setTimeout callback entry (sentinel 0ms)",
        },
        "deltas_ms": deltas,
        "median_ms": round(statistics.median(deltas), 3),
        "max_ms": round(max(deltas), 3),
        "threshold_median_ms": 35,
        "median_pass": statistics.median(deltas) <= 35,
        "all_pressure_counts_ok": all(r["pressure_ok"] for r in results),
        "all_cp_confirmed": all(r["cp_p771_status_after_reopen"] == "已确认" for r in results),
        "all_cp_adopted": all(r["cp_p771_adopted_flag"] for r in results),
        "runs": results,
    }
    out = REPORT_DIR / "perf-report.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== PERF SUMMARY ===")
    print(json.dumps({k: v for k, v in summary.items() if k != "runs"}, ensure_ascii=False, indent=2))
    print(f"report -> {out}")
    return summary


# ---------------------------------------------------------------- functional mode

def functional(base_url: str):
    checks = []

    def check(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {('- ' + detail) if detail else ''}")

    with sync_playwright() as pw:
        browser = launch_browser(pw)

        # ---- Scenario 1: fresh blank browser still gets the sample ----------
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = ctx.new_page()
        page.goto(f"{base_url}/cathodic", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        fresh_text = page.locator("table.data-table").inner_text()
        check("fresh browser shows seed CATH-0003 sample", "CATH-0003" in fresh_text and "阴极保护样例3" in fresh_text)
        fresh_store = effective_storage(page)
        check("fresh browser persists full seed archive", "cathodic" in fresh_store and len(fresh_store.get("cathodic", [])) == 3)
        ctx.close()

        # ---- Scenario 2: existing workspace, cathodic page missing ----------
        arch = basic_archive()
        ctx = new_context(browser, arch, throttle=False)
        page = ctx.new_page()
        page.goto(f"{base_url}/cathodic", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody", timeout=15000)
        body_text = page.locator("section.page").inner_text()
        check("missing cathodic page shows empty state (no CATH-0003 sample)",
              "CATH-0003" not in body_text and "暂无阴极保护数据" in body_text,
              body_text.splitlines()[0][:80])
        store_before = effective_storage(page)
        check("archive has no cathodic key before any save", "cathodic" not in store_before)

        # Confirm the OTHER-location turnover in the turnover workbench.
        page.goto(f"{base_url}/turnover", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        other_row = cp_row_locator(page, "TO-OTHER-09")
        other_id = other_row.get_attribute("data-testid").split("row-", 1)[1]
        other_row.get_by_test_id(f"action-{other_id}-确认记录").click()
        page.wait_for_timeout(400)
        page.wait_for_selector(f"tr[data-testid='row-{other_id}'][data-status='已确认']", timeout=10000)
        store_after = effective_storage(page)
        check("other-location turnover confirmed",
              any(r.get("登记编号") == "TO-OTHER-09" and r.get("status") == "已确认"
                  for r in store_after.get("turnover", [])))
        check("saving turnover does not materialise cathodic sample into old archive",
              "cathodic" not in store_after or all(
                  "样例" not in json.dumps(r, ensure_ascii=False) for r in store_after.get("cathodic", [])),
              f"keys={list(store_after.keys())}")
        check("no CATH-0003 written into archive",
              "CATH-0003" not in json.dumps(store_after, ensure_ascii=False))
        # Reopen cathodic in a new page: still empty.
        p2 = ctx.new_page()
        p2.goto(f"{base_url}/cathodic", wait_until="networkidle")
        p2.wait_for_selector("table.data-table tbody", timeout=15000)
        reopened_cath = p2.locator("section.page").inner_text()
        check("reopened old archive cathodic page still has no sample",
              "CATH-0003" not in reopened_cath and "暂无阴极保护数据" in reopened_cath)
        ctx.close()

        # ---- Scenario 2b: explicit zero cathodic list ----------------------
        ctx = new_context(browser, zero_cathodic_archive(), throttle=False)
        page = ctx.new_page()
        page.goto(f"{base_url}/turnover", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        south = cp_row_locator(page, "TO-SOUTH-02")
        sid = south.get_attribute("data-testid").split("row-", 1)[1]
        south.get_by_test_id(f"action-{sid}-提交确认").click()
        page.wait_for_timeout(300)
        store_z = effective_storage(page)
        check("explicit zero cathodic stays zero after saving turnover",
              store_z.get("cathodic") == [], f"cathodic={store_z.get('cathodic')}")
        ctx.close()

        # ---- Scenario 3: rich TO-P241 / CP-P771 two-step reconciliation ----
        arch = story_archive()
        (DATA_DIR / "functional-story-archive.json").write_text(
            json.dumps(arch, ensure_ascii=False, indent=2), encoding="utf-8")
        ctx = new_context(browser, arch, throttle=False)
        page = ctx.new_page()
        page.goto(f"{base_url}/turnover", wait_until="networkidle")
        page.wait_for_selector("table.data-table tbody tr", timeout=15000)
        to_row = cp_row_locator(page, "TO-P241")
        to_id = to_row.get_attribute("data-testid").split("row-", 1)[1]

        # First confirm click BEFORE adopting CP-P771 -> must stay pending with reason.
        to_row.get_by_test_id(f"action-{to_id}-确认记录").click()
        page.wait_for_timeout(500)
        page.wait_for_selector(f"tr[data-testid='row-{to_id}'][data-status='待确认']", timeout=10000)
        store1 = effective_storage(page)
        to1 = next(r for r in store1["turnover"] if r.get("登记编号") == "TO-P241")
        reason_visible = page.locator(f"[data-testid='turnover-block-reason-{to_id}']").count() > 0
        reason_text = page.locator(f"tr[data-testid='row-{to_id}']").inner_text()
        check("first TO-P241 confirm blocked while CP-P771 not adopted (stays 待确认)",
              to1.get("status") == "待确认" and bool(to1.get("blockReason")),
              f"status={to1.get('status')} reason={to1.get('blockReason')}")
        check("block reason names CP-P771 and adoption step",
              reason_visible and "CP-P771" in reason_text and ("采用" in reason_text or "核对" in reason_text),
              reason_text[:200].replace("\n", " | "))

        # Reopen: reason persists and is visible.
        p2 = ctx.new_page()
        p2.goto(f"{base_url}/turnover", wait_until="networkidle")
        p2.wait_for_selector("table.data-table tbody tr", timeout=15000)
        reason_after_reopen = p2.locator(f"[data-testid='turnover-block-reason-{to_id}']")
        check("reopen shows persisted block reason", reason_after_reopen.count() > 0
              and "CP-P771" in reason_after_reopen.inner_text())

        # Negative: trying to confirm via west same-number / sample / unreviewed
        # is impossible through the TO flow (the gate only accepts CP-P771).
        # Now adopt CP-P771 from the cathodic page (one real confirm click).
        p2.goto(f"{base_url}/cathodic", wait_until="networkidle")
        p2.wait_for_selector("table.data-table tbody tr", timeout=15000)
        cp_row = cp_row_locator(p2, "CP-P771")
        cp_id = cp_row.get_attribute("data-testid").split("row-", 1)[1]
        cp_row.get_by_test_id(f"action-{cp_id}-确认记录").click()
        p2.wait_for_timeout(500)
        p2.wait_for_selector(f"[data-testid='cathodic-adopted-{cp_id}']", timeout=10000)
        store2 = effective_storage(p2)
        cp2 = next(r for r in store2["cathodic"] if r.get("登记编号") == "CP-P771")
        check("CP-P771 confirm records adoption (status 已确认 + adopted flag)",
              cp2.get("status") == "已确认" and cp2.get("adopted") is True,
              f"status={cp2.get('status')} adopted={cp2.get('adopted')}")
        check("adoption links back to TO-P241", cp2.get("adoptedBy") == "TO-P241",
              f"adoptedBy={cp2.get('adoptedBy')}")

        # Confirm TO-P241 again from the SAME original order.
        p2.goto(f"{base_url}/turnover", wait_until="networkidle")
        p2.wait_for_selector("table.data-table tbody tr", timeout=15000)
        to_row2 = cp_row_locator(p2, "TO-P241")
        to_row2.get_by_test_id(f"action-{to_id}-确认记录").click()
        p2.wait_for_selector(f"tr[data-testid='row-{to_id}'][data-status='已确认']", timeout=10000)
        p2.wait_for_timeout(300)
        store3 = effective_storage(p2)
        to3 = next(r for r in store3["turnover"] if r.get("登记编号") == "TO-P241")
        receipt_ui = p2.locator(f"[data-testid='turnover-receipt-{to_id}']")
        receipt_text = receipt_ui.inner_text() if receipt_ui.count() else ""
        check("TO-P241 completes with CP-P771 receipt",
              to3.get("status") == "已确认"
              and to3.get("receiptReadingId") == "CP-P771"
              and to3.get("receiptOldRef") == "CATH-0003",
              json.dumps({k: to3.get(k) for k in ("status", "receiptReadingId", "receiptOldRef", "receiptNo")}, ensure_ascii=False))
        check("receipt visible in row after confirm and names CP-P771",
              receipt_ui.count() > 0 and "CP-P771" in receipt_text, receipt_text[:200].replace("\n", " | "))

        # Reopen confirmed order: can audit the actually adopted reading number.
        p3 = ctx.new_page()
        p3.goto(f"{base_url}/turnover", wait_until="networkidle")
        p3.wait_for_selector("table.data-table tbody tr", timeout=15000)
        reopened_receipt = p3.locator(f"[data-testid='turnover-receipt-{to_id}']").inner_text()
        check("reopened confirmed TO shows actual adopted reading CP-P771",
              "CP-P771" in reopened_receipt and "CATH-0003" in reopened_receipt,
              reopened_receipt[:200].replace("\n", " | "))

        # Idempotency: repeat submit takes effect once.
        confirmed_at_before = to3.get("receiptConfirmedAt")
        p3.locator(f"tr[data-testid='row-{to_id}']").get_by_test_id(
            f"action-{to_id}-确认记录").click()
        p3.wait_for_timeout(500)
        store4 = effective_storage(p3)
        to4 = next(r for r in store4["turnover"] if r.get("登记编号") == "TO-P241")
        check("repeat confirm is idempotent (single receipt, unchanged timestamp)",
              to4.get("status") == "已确认" and to4.get("receiptReadingId") == "CP-P771"
              and to4.get("receiptConfirmedAt") == confirmed_at_before,
              f"before={confirmed_at_before} after={to4.get('receiptConfirmedAt')}")

        # Other-location turnover without reading reference still completes.
        other = cp_row_locator(p3, "TO-OTHER-09")
        oid = other.get_attribute("data-testid").split("row-", 1)[1]
        other.get_by_test_id(f"action-{oid}-确认记录").click()
        p3.wait_for_selector(f"tr[data-testid='row-{oid}'][data-status='已确认']", timeout=10000)
        store5 = effective_storage(p3)
        check("non-reading turnover TO-OTHER-09 confirms normally",
              any(r.get("登记编号") == "TO-OTHER-09" and r.get("status") == "已确认"
                  and not r.get("receiptReadingId") for r in store5["turnover"]))

        # Pressure archive untouched by all of the above.
        check("pressure archive count remains 8500 after functional flow",
              len(store5.get("pressure", [])) == PRESSURE_COUNT,
              f"pressure={len(store5.get('pressure', []))}")
        ctx.close()
        browser.close()

    passed = sum(1 for c in checks if c["ok"])
    summary = {"total": len(checks), "passed": passed, "failed": len(checks) - passed, "checks": checks}
    out = REPORT_DIR / "functional-report.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nFUNCTIONAL: {passed}/{len(checks)} passed -> {out}")
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:4173")
    ap.add_argument("--mode", choices=["perf", "functional", "all"], default="all")
    args = ap.parse_args()
    perf_summary = None
    func_summary = None
    if args.mode in ("perf", "all"):
        perf_summary = run_perf(args.base_url)
    if args.mode in ("functional", "all"):
        func_summary = functional(args.base_url)
    if perf_summary and not perf_summary["median_pass"]:
        print("PERF THRESHOLD FAILED", file=sys.stderr)
        sys.exit(2)
    if func_summary and func_summary["failed"]:
        print("FUNCTIONAL CHECKS FAILED", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
