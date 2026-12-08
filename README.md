# 桥梁健康监测智能分析系统

桥梁工程师、检测技师和结构分析师共同监测桥梁健康状态，采集传感器数据，AI模型分析结构损伤趋势后按规范生成评估报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 桥梁档案 | `bridge_register` | 桥梁档案 | 桥梁编号、桥梁名称、结构类型 |
| 传感器部署 | `sensor_deploy` | 传感器档案 | 传感器编号、传感器类型、安装位置 |
| 应变数据 | `strain_data` | 应变记录 | 记录编号、传感器编号、应变值 |
| 振动数据 | `vibration_data` | 振动记录 | 记录编号、传感器编号、振动频率 |
| 位移监测 | `displacement_data` | 位移记录 | 记录编号、传感器编号、水平位移 |
| 巡检任务 | `inspection_task` | 巡检任务 | 任务编号、对应桥梁、巡检类型 |
| 病害记录 | `defect_record` | 病害记录 | 病害编号、对应桥梁、病害类型 |
| 维修方案 | `repair_plan` | 维修方案 | 方案编号、对应病害、维修工艺 |
| 荷载试验 | `load_test` | 试验记录 | 试验编号、对应桥梁、试验类型 |
| 腐蚀监测 | `corrosion_monitor` | 腐蚀记录 | 记录编号、对应桥梁、检测部位 |
| 索力监测 | `cable_force` | 索力记录 | 记录编号、对应桥梁、拉索编号 |
| 温度监测 | `temperature_monitor` | 温度记录 | 记录编号、对应桥梁、测点位置 |
| 预应力监测 | `tendon_monitor` | 预应力记录 | 记录编号、对应桥梁、钢束编号 |
| 损伤预测 | `damage_predict` | 预测结果 | 预测编号、对应桥梁、预测模型 |
| 支座监测 | `bearing_monitor` | 支座记录 | 记录编号、对应桥梁、支座编号 |
| 风振监测 | `wind_monitor` | 风振记录 | 记录编号、对应桥梁、风速值 |
| 伸缩缝监测 | `expansion_joint` | 伸缩缝记录 | 记录编号、对应桥梁、缝编号 |
| 裂缝监测 | `crack_monitor` | 裂缝记录 | 记录编号、对应桥梁、裂缝位置 |
| AI模型配置 | `ai_model_config` | 模型配置 | 模型编号、模型名称、预测目标 |
| 报告生成 | `report_generate` | 评估报告 | 报告编号、对应桥梁、报告类型 |

## 发布存档与补发复核（新增子系统）

针对“评估报告重开已发布版本时缺少可核对证据”的问题，新增独立的发布存档 /
补发复核闭环（不改变上面 20 个模块的计数与通用路由约定）：

- 选同桥**已审核预测发布**生成发布存档，冻结当时用于结论的原预测与监测证据；
  桥名相近（如“象山港跨海大桥”/“象山湾跨海大桥”）但桥梁编号不同的记录精确排除。
- 同一发布中断重试按发布键/幂等键只记一次已受理存档；发布结果进入带证据关联的
  待归档清单，审批者可打开原项核对存档原值与真实读数。
- 温度 21°C 被监测员更正为 18°C 后，旧存档快照仍保留 21°C；从旧存档发起补发
  复核必须**显式选择继续使用原温度**，复核裁定依据能否用于新结论并返回带哈希
  核验码的复核回执。
- 归档查询恢复中/未恢复（`normal/recovering/down`）时，凭补发受理号仍可当场
  复核补交 21 度旧报告；同受理号断线重试幂等，不产生第二份补交或新发布。
- 18 度材料另立独立新审核，产出“待签发”新结论与可追查的重新确认入口；
  原 21 度报告保持已签发不变，旧存档不会变成新发布；再次进入可查剩余可审核人。

后端入口 `app/services/release_archive.py`（`archive_service` 单例）、
路由 `app/routers/archive.py`（`/api/archive/*`）、表与播种在
`app/archive/`；前端控制台为 `frontend/src/views/ArchiveView.vue`
（侧栏“发布存档复核”，路由 `/archive`）。

完整场景、接口表与不变量见 [`backend/ARCHIVE_WORKFLOW.md`](backend/ARCHIVE_WORKFLOW.md)；
可执行规格为 `backend/tests/test_release_archive.py`，演练脚本为
`backend/scripts/demo_archive_scenario.py`（支持服务层与 `--base-url` HTTP 两种模式）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
