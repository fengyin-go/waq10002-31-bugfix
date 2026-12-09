# 阴极保护读数串档修复 — 验证记录

本目录留存本次修复的合成本机档、Playwright 验收脚本与实测报告。所有结果均在
**Chromium 156（系统 `/usr/bin/chromium`）运行 `frontend/dist` 生产包** 下取得，
CPU 降速通过 CDP `Emulation.setCPUThrottlingRate=6` 施加。

## 一、修复内容

1. **示例读数不再串入旧工作区台账**（`src/data/local-store.ts`）
   - 读取已有主档 `pipeline-patrol:entries` 时严格以档内实际键为准：主档缺少
     `cathodic`（缺页）或显式为 `[]`（零条）时，阴极保护页就是空页，不再把
     `seed.ts` 的 CATH-0001/0002/0003 示例合并进活动数据集。
   - 全新空白浏览器（无主档）仍按原体验播种完整示例并落盘，首次打开即可看到
     CATH-0003 等样例。
   - 保存任意台账只写当前模块，绝不会把其他模块的内置样例顺带写进旧档。
   - 大档（主档 > 256 KB，如夹带 8500 条压力归档，约 1.94 MB）自动进入分片模式：
     点击只同步写 `pipeline-patrol:entries:module:<模块>` 小分片（亚毫秒级），
     不再每次动作重写整档；读取时分片覆盖主档基线，`pagehide/beforeunload/
     visibilitychange(hidden)` 时把合并档回写主档，兼容直接读旧键的校验。

2. **交接单与阴极保护台账的读数引用核对**（`src/domain/turnover-link.ts`，
   `src/api/local-service.ts`，`src/views/WorkbenchView.vue`）
   - 从交接单全部字段宽松提取引用编号（如 `CATH-0003`）与站别/桩号
     （`东站 P24` / `西站 P17`），兼容编号写在附注、专用字段等不同档法。
   - 同一旧号按站别匹配本站原记录：**西站已确认的同号 CATH-0003 不能顶替东站**。
   - 只有「已复核（含复核备注/状态）＋备注注明补的是该笔本站旧读数＋同站」的
     补记才有资格；试验档中即唯一的 **CP-P771**。未复核的 CP-P772、字段含
     「样例」的练习行（含旧 bug 已混入的种子 CATH-0003）一律排除。
   - 接班员未采用 CP-P771 时，从 TO-P241 首次点「确认记录」：原单保持
     **待确认**，受阻原因持久化到行上（`data-testid="turnover-block-reason-<id>"`），
     重开可见，文案明确要求先到阴极保护台账对 CP-P771 点「确认记录」完成采用。
   - 在阴极保护页对 CP-P771 点一次「确认记录」即完成核对采用
     （`adopted=true`、`adoptedBy=TO-P241`，行内出现
     `data-testid="cathodic-adopted-<id>"` 标记）；随后回 TO-P241 同一原单
     再点确认，原单办成 **已确认**，回执锁定
     `receiptReadingId=CP-P771`、`receiptOldRef=CATH-0003`、
     `receiptStation=东站 P24`（行内 `data-testid="turnover-receipt-<id>"`，
     重开可核对本次实际采用编号）。
   - 已确认交接单重复点确认直接幂等返回，不产生新回执、不改时间戳。
   - 不引用任何读数的交接（如 TO-OTHER-09，北站 K3 阀室）走普通确认，照常办理。

3. **测试**：新增 `frontend/tests/turnover-link.test.ts`（9 条纯逻辑用例，含复核
   表述变体与否定式），连同原有用例 `npm test` 共 **14/14 通过**；`npm run build`
   （vue-tsc + vite）通过。

## 二、性能基准（任务规定协议）

脚本：`scripts/verify.py --mode perf`（Playwright Python，venv `/opt/s11-browser`）。
每份试验档是独立 BrowserContext（独立 localStorage），含故事台账
（东站/西站同号 CATH-0003、CP-P771、未复核 CP-P772、混入的样例行、TO-P241、
另一地点交接）＋ **8500 条压力归档**。CDP 6 倍 CPU 降速；每份档在
`/cathodic` 对 CP-P771 行的「确认记录」按钮**真实点击一次**。
探针在文档捕获阶段记录点击时刻，并包裹 `window.setTimeout` 记录点击后第一个
定时回调入口时刻（自带 0ms 哨兵定时器，保证区间覆盖完整点击处理与 Vue 刷新）。

修复前基线（同协议）：中位数 **85.9 ms**（5 次 85.9 / 74.4 / 95.8 / 104.0 / 70.8），
根因是每次点击同步 `JSON.stringify` + `localStorage.setItem` 约 1.94 MB 整档
（6x 降速下单次保存约 55 ms；只写阴极保护小模块约 0.34 ms）。

修复后最终生产包实测（`perf-report-final.json`，对应最终 `dist` 包
`app-BLC9iVN5.js`）：

| 试验档 | 点击→首个定时回调 (ms) | 重开后 CP-P771 | 压力归档数 |
| --- | --- | --- | --- |
| 1 | 34.4 | 已确认 + adopted | 8500 |
| 2 | 25.9 | 已确认 + adopted | 8500 |
| 3 | 26.2 | 已确认 + adopted | 8500 |
| 4 | 24.1 | 已确认 + adopted | 8500 |
| 5 | 21.2 | 已确认 + adopted | 8500 |

**中位数 25.9 ms ≤ 35 ms（通过）**；每份重开（新页面）核对 CP-P771 确认已入账、
压力归档均为 8500 条、无页面错误。开发过程中同协议多轮复跑中位数为
33.0 / 23.8 / 24.3 / 20.7 / 25.8 ms（vite preview 服务下 20.7 ms），均达标；
单次偶发抖动（如 34.4 ms）不影响五档中位数。

## 三、功能验收（20/20 通过）

`scripts/verify.py --mode functional`（报告 `functional-report-final.json`）覆盖：

- 全新空白浏览器仍播种并显示 CATH-0003 样例（`阴极保护样例3`）；
- 仅有班组交接、无阴极保护页的旧档：阴极保护页为空态、不出现 CATH-0003；
  在交接工作台确认另一地点交接后，主档键仍只有 `turnover`，样例未被写入，
  重开阴极保护页仍无样例；
- 明确 `cathodic: []` 的档保存其他台账后仍为 `[]`；
- TO-P241 首次确认被阻断、保持待确认、行内与重开后均可见含 CP-P771 的原因；
- CP-P771 确认采用（adopted/adoptedBy 落盘、UI 标记）；
- TO-P241 再次确认办成，回执 CP-P771/CATH-0003/东站 P24，重开可核对；
- 重复确认幂等（回执时间戳不变）；
- 不引用读数的 TO-OTHER-09 正常确认；
- 全流程后压力归档仍为 8500 条。

另有 `scripts/reopen_check.py` 以「只注入一次 + reload 重开」的验收方式验证：
大档 reload 后**原始主档键**中 CP-P771 已确认且 adopted（pagehide 回写生效）、
主档压力仍 8500、压力页页脚「共 8500 条压力记录」；小档两步流程 reload 后
原始主档的受阻原因与最终 CP-P771 回执均在。

## 四、复现方法

```bash
cd /workspace/frontend
npm ci            # 依赖已在 node_modules
npm run build     # 生产包 -> dist/
npm test          # 14/14 单元测试

# 静态服务（带 SPA fallback）：
node /workspace/verify-reports/scripts/serve.mjs /workspace/frontend/dist 4173
# 或：cd /workspace/frontend && npx vite preview --port 4173

# 性能 + 功能验收（使用 /opt/s11-browser 的 Playwright 与系统 Chromium）：
/opt/s11-browser/bin/python /workspace/verify-reports/scripts/verify.py --mode all \
  --base-url http://127.0.0.1:4173
/opt/s11-browser/bin/python /workspace/verify-reports/scripts/reopen_check.py
```

脚本内的合成本机档由 `verify.py` 的 `story_archive()` / `basic_archive()`
生成，也可直接使用 `fixtures/` 下的样例档。
