# 发布存档与补发复核子系统

评估报告重开已发布版本时，必须能核对“当时真正用于结论的原预测与监测依据”。
本子系统在既有 20 个业务模块之外，新增一套独立的 `arc_*` 持久化表（与主仓库
同一个 SQLite 文件，路径仍由 `WORKBENCH_DB` 决定），实现：

- 同桥**已审核预测发布**的发布存档：冻结原预测 + 监测证据快照；桥名相近但
  桥梁编号不同的记录精确排除；
- 同一发布中断重试只产生**一份已受理存档**（受理号 + 发布自然键 + 幂等键
  三重去重）；发布结果进入带证据关联的**待归档清单**，审批者可打开原项核对
  存档原值与监测库真实读数；
- 存档受理后发布响应可能未送达；监测员可更正温度（21°C→18°C）、预测人可
  补交新版本；**已签发报告**与**待审新结论**资格分开核对；
- 从旧存档发起**补发复核**时，归档员必须显式选择“继续采用存档原温度”；
  存档只保证原值可见，复核还要裁定该依据能否用于新结论，并返回带哈希核验码
  的**复核回执**；
- 归档查询故障（`down`）期间，仍可凭**补发受理号**完成复核与补交，当场取得
  有效回执；同一受理号断线重试幂等，不产生第二份补交或新发布；
- 18°C 材料另立**独立新审核**，产出状态为“待签发”的新结论与可追查的
  **重新确认入口**；新审核不改写原 21°C 签发，旧存档永远不会变成新发布；
- 再次进入复核可列出面板上**剩余可审核人**，其他审核人可追加会签意见。

## 标准场景（启动即播种，幂等）

| 对象 | 编号 | 关键内容 |
| --- | --- | --- |
| 目标桥 | `BRID-XSG-01` 象山港跨海大桥 | 场景归属桥 |
| 相近桥 | `BRID-XSW-02` 象山湾跨海大桥 | 仅一字之差，其证据/预测必须排除 |
| 目标预测发布 | `DAMA-XSG-01@v1`（已审核/已发布） | 结论采用 `TEMP-XSG-01=21°C` 等三证据 |
| 相近桥预测 | `DAMA-XSW-01@v1` | 含 `TEMP-XSW-01=23.5°C`，用于隔离断言 |
| 温度证据 | `TEMP-XSG-01` | 存档快照 **21°C**；后续更正为 **18°C**（赵敏核实） |
| 原签发报告 | `REPO-XSG-2026-001`（已签发，21°C） | 李建国签发，任何流程不改写 |
| 发布存档 | `ARCH-2026-0001` | 存档受理号 `AC-2026-0001`，首次响应“未送达” |
| 待归档项 | `PEND-2026-0001` | 关联存档与三条证据读数 |
| 补发复核案件 | `FH-2026-0001` | 补发受理号 `BF-2026-0001`（演练中生成） |
| 复核回执 / 补交 | `HZ-2026-0001` / `BJ-2026-0001` | 凭 `BF-2026-0001` 复核 21 度旧报告时生成 |
| 18 度独立新审 | `FH-2026-0002` / `BF-2026-0002` | 新结论 `REPO-XSG-2026-002`（待签发） |
| 重新确认入口 | `RCE-…` / token `RC-…………` | 挂在 18 度新结论上，确认只留痕不签发 |

审核面板（可审核角色）：`u_lin` 林岚（归档复核员）、`u_zhang` 张丰龙
（预测审核人）、`u_li` 李建国（报告审批人）、`u_zhao` 赵敏（监测复核人）。
`u_zhou` 周工（监测员，更正操作人）不在复核面板内。

## 代码入口

- 领域服务：`app/services/release_archive.py` → `ReleaseArchiveService`
  （模块级单例 `archive_service`，同时注册为通用资源模块 `release_archive`）；
  `app/services/reissue_review.py` → `ReissueReviewService`（通用模块
  `reissue_review`，委托同一状态）。
- 仓储与表：`app/archive/repository.py`（`arc_*` 表、事务、序列、事件、KV）；
  场景播种：`app/archive/scenario.py`（`bootstrap` / `reset_scenario`）。
- HTTP 路由：`app/routers/archive.py`，前缀 `/api/archive`，在
  `app/routers/__init__.py` 中先于通用资源路由注册，避免被 `/api/{module}` 吞掉。
- 前端控制台：`frontend/src/views/ArchiveView.vue`（路由 `/archive`，侧栏
  “发布存档复核”），接口封装 `frontend/src/api/archive-service.ts`，
  回执/重新确认卡片在 `frontend/src/components/`。
- 可执行规格：`backend/tests/test_release_archive.py`（12 个用例，含完整
  叙述链路断言）；演练脚本 `backend/scripts/demo_archive_scenario.py`。

## HTTP 接口一览

所有写接口返回业务对象；业务错误返回 HTTP 4xx/5xx，
`detail = { code, message, details }`。

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/archive/overview` | 模式与计数总览 |
| `POST /api/archive/scenario/reset` | 恢复标准场景（仅清 arc_* 表） |
| `GET /api/archive/system/state` / `POST /api/archive/system/query-mode` | 归档查询模式 `normal/recovering/down` |
| `GET /api/archive/bridges` | 场景桥梁（含相近桥） |
| `GET /api/archive/predictions?bridge=` | 可选已审核预测发布 |
| `GET /api/archive/evidence?bridge=`、`GET /evidence/{no}` | 证据与更正历史 |
| `POST /api/archive/evidence/{no}/correct` | 监测员更正温度（live，留更正记录） |
| `POST /api/archive/evidence/{no}/verify` | 核实新证据 |
| `POST /api/archive/archives` | 选桥+预测建存档（幂等：`idempotency_key` 或 `pred_no@version`） |
| `GET /api/archive/archives`、`GET /archives/{no}` | 存档列表/详情（`down` 时详情 503） |
| `POST /api/archive/archives/{no}/delivery` | 发布响应送达对账 |
| `GET /api/archive/pending`、`GET /pending/{no}` | 待归档清单 / 原项真实读数 |
| `POST /api/archive/pending/{no}/verify` | 审批者核对通过/异常 |
| `GET /api/archive/eligibility?bridge=` | 已发布 vs 待审资格分别核对 |
| `GET /api/archive/reports`、`GET /reports/{no}` | 报告与补交记录 |
| `POST /api/archive/cases` | 发起复核（`kind=reissue_21|new_18`，幂等） |
| `GET /api/archive/cases`、`GET /cases/{no}` | 案件详情（申请/面板/记录/冲突/回执/轨迹） |
| `POST /api/archive/cases/{no}/applications` | 提交申请（`continue_original_temperature` 必须带 `election`；`new_evidence`） |
| `GET /api/archive/cases/{no}/reviewers` | 面板与剩余可审核人 |
| `POST /api/archive/cases/{no}/review` | 复核结论（通过则按类型生成补交+回执或新结论+确认入口） |
| `GET /api/archive/acceptances/{no}/verify` | 核验存档受理号(AC)或补发受理号(BF) |
| `POST /api/archive/acceptances/{no}/review` | **查询故障时凭 BF 受理号复核**（同一幂等通道） |
| `GET /api/archive/receipts/{no}/verify` | 回执载荷哈希复验 |
| `GET /api/archive/reconfirm/{token}`、`POST /reconfirm/{token}/confirm` | 重新确认入口与留痕 |
| `GET /api/archive/events?entity_no=` | 审计事件流 |

通用资源路由也暴露了两个模块：`GET/POST /api/release_archive[...]` 与
`/api/reissue_review[...]`（含 `复核通过` 等动作），与专用接口共享同一状态。

## 关键不变量（测试固化）

1. 存档证据 `bridge_code` 全部等于所选桥；相近桥证据进入 `excluded`，
   跨桥预测直接 `PREDICTION_BRIDGE_MISMATCH`；模糊桥名解析返回
   `BRIDGE_NOT_EXACT` 并附候选。
2. 同一 `release_key` / 幂等键重复建存档返回同一 `ARCH/AC`，计数不增。
3. 存档快照 JSON 不可变：live 温度 21→18 后快照仍为 21。
4. 沿用原温度必须显式 `election='continue_original'`，否则
   `ORIGINAL_TEMPERATURE_ELECTION_REQUIRED`（409）。
5. 21 案复核成功后恰好一份 `BJ` 补交与一份 `HZ` 回执（哈希可验）；
   同受理号重试 `replayed=true` 且计数不变；不同审核人仅追加会签记录。
6. `down` 模式只封锁存档详情查询（503 `ARCHIVE_QUERY_UNAVAILABLE`），
   受理号核验与复核通道照常。
7. 18 独立案生成 `REPO-XSG-2026-002/待签发` 与 `RC-*` 入口；
   重新确认后报告仍为 `待签发`；`REPO-XSG-2026-001` 始终 `已签发/21°C`。
8. `store.module_names()` 仍为 20（新子系统不占种子模块计数），
   既有 68 个测试与新增 12 个测试全部通过。

## 运行

```bash
cd backend
.venv/bin/pytest tests/ -q                      # 全部 80 个测试
.venv/bin/pytest tests/test_release_archive.py -q # 仅子系统规格
.venv/bin/python scripts/demo_archive_scenario.py                 # 服务层演练
.venv/bin/python scripts/demo_archive_scenario.py --base-url http://127.0.0.1:8000  # HTTP 演练
./run.sh                                         # 启动后端 :8000

cd ../frontend && npm run dev                    # 前端 :5173，/archive 控制台
```
