# 管线巡检台

巡检班组沿管线路线记录隐患点，按区段核对巡检完成状态。

界面使用 Vue 3 + Vite + TypeScript。业务数据由
`frontend/src/data/` 下的本地数据层提供：首次打开用示例数据播种，之后的登记、筛选与状态流转
结果都持久化在浏览器 `localStorage` 里，刷新或重开浏览器都还在。dev server 已关掉自动打开页面，
启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端（唯一运行单元）
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/domain/           每个模块独立数据计算与状态逻辑
│   ├── src/api/local-service.ts   本地数据服务：列表、筛选、动作流转、导出
│   ├── src/data/             模块元数据 / 示例数据 / localStorage 持久化
│   └── vite.config.ts        dev server 配置（open: false，无 /api 代理）
├── .gitignore
└── docker-compose.yml
```

## 启动

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，需要自己访问。

生产构建：

```bash
cd frontend
npm run build
```

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 管线区段 | `segment` | 管线区段 | 区段编号、起点桩号、终点桩号 |
| 巡检路线 | `patrol` | 巡检路线 | 路线名称、覆盖区段、巡检频次 |
| 隐患记录 | `finding` | 隐患记录 | 隐患类型、发现时刻、所在桩号 |
| 泄漏检测 | `leak` | 泄漏检测 | 检测方式、浓度读数、检测时刻 |
| 压力记录 | `pressure` | 压力记录 | 压力数值、记录桩号、记录时刻 |
| 腐蚀评估 | `corrosion` | 腐蚀评估 | 评估位置、腐蚀等级、检测方法 |
| 维修登记 | `repair` | 维修登记 | 维修编号、维修内容、下达时刻 |
| 阴极保护 | `cathodic` | 阴极保护 | 保护点位、电位读数、测量时刻 |
| 阀门台账 | `valve` | 阀门台账 | 阀门编号、开关状态、所在桩号 |
| 标志桩 | `marker` | 标志桩 | 桩号名称、桩体类型、埋设位置 |
| 穿越记录 | `crossing` | 穿越记录 | 穿越类型、穿越位置、防护措施 |
| 廊道巡查 | `rightofway` | 廊道巡查 | 巡查段落、侵占类型、发现时刻 |
| 涂层检测 | `coating` | 涂层检测 | 检测段落、涂层类型、破损程度 |
| 清管记录 | `pigging` | 清管记录 | 清管器编号、收发站名称、运行时刻 |
| 应急演练 | `drill` | 应急演练 | 演练主题、参与班组、演练日期 |
| 作业许可 | `permit` | 作业许可 | 许可编号、作业内容、有效期至 |
| 承包商日志 | `contractor` | 承包商日志 | 承包商名称、工作内容、施工日期 |
| 班组交接 | `turnover` | 班组交接 | 交班人员、接班人员、交接地点 |

## 约定

- 所有模块共享 `frontend/src/views/WorkbenchView.vue|tsx`，读写统一走
  `frontend/src/api/local-service.ts`。
- 字段、状态、动作与流转目标集中在 `frontend/src/data/modules.ts`；示例数据在
  `frontend/src/data/seed.ts`。
- 状态流转由 `local-service.ts` 统一落盘，模块级字段校验和动作规则在
  `frontend/src/domain/<模块>.ts`，共享页面不写业务判断。
- 想回到初始数据：清掉浏览器里 `pipeline-patrol:entries` 这一项（大档分片模式下
  还会用到 `pipeline-patrol:entries:module:<模块>` 分片键，清主档时应用会在首次
  启动时自动清理残留分片），或调用 `resetModule(模块)`。

## 本机台账与读数引用核对

- 持久化主档键为 `pipeline-patrol:entries`（`{ 模块key: 行数组 }`）。读取已有
  主档时严格以档内实际键为准：旧工作区缺少某个模块页或该页明确录有零条时，
  该页就是空的，内置示例（如阴极保护 CATH-0001~0003）不会合并进活动数据，
  保存其他台账也不会把示例写回旧档；只有全新空白浏览器才播种完整示例。
- 当主档很大（例如夹带数千条无关压力归档）时，保存动作只写当前模块的分片键
  `pipeline-patrol:entries:module:<模块>`，避免每次点击同步重写整档；页面隐藏/
  卸载前会把合并档回写主档。
- 班组交接的「确认记录」会核对其引用的阴极保护读数（逻辑在
  `src/domain/turnover-link.ts`）：按编号 + 站别匹配本站原记录，西站同号、
  含「样例」的练习行、未复核补记都不能顶替；东站 P24 的已复核补记 CP-P771
  需由接班员在阴极保护台账对其点「确认记录」完成采用，TO-P241 才能办结，
  回执锁定实际采用的 CP-P771；未采用时原单保持待确认并持久化受阻原因，
  重开可见；重复确认幂等；不引用读数的交接照常办理。
- 端到端验证脚本与实测报告见工作区核验目录 `verify-reports/`（与 `frontend/`
  同级；性能协议：Chromium 生产包、6 倍 CPU 降速、8500 条压力归档、5 份独立档
  各点击一次 CP-P771 确认，点击到首个定时回调中位数要求 ≤ 35 ms）。
