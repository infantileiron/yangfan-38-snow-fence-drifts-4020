# 垣岭风雪·导雪栅堆雪走廊补测

用沿栅与下风向的两维坐标估计堆雪深度，把区间跨线和空白样带交给测深队。

垣岭风雪观测站导雪栅试验组 · 5 人，以独立样线记录一场风雪后的堆雪形状。测深员沿导雪栅设置样线，逐桩登记下风向距离和雪深。站员在等距纸上画雪峰，用相邻读数猜未测区，再电话交代待补测点。

- 堆雪边界沿栅和下风向变化速率不同，等距最近点常把狭窄的峰区涂宽。
- 离测点较远的区域也会得到一个估计深度，缺少不确定性时容易被当成已实测。
- 补测点按紧急程度选取，同一条样线交给测深员时又需要按行进顺序排站。

**上游** 输入同轮风雪后的测点相对于导雪栅的桩号坐标。整条样线划为拟合、盲测或待补测。候选点只记录坐标。

**下游** 给试验员输出深雪走廊与需要补测的点，给下班测深员输出按样线分组并按距离排序的已签路线。

## 业务接口

| 模块 | 接口 |
|---|---|
| 导雪栅样线批 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 雪深曲面重建 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 补测坐标预测 | `GET /api/domain/snow-transect-packets/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 样线补测包 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 补测单 | `GET /api/supplement-orders` 已发补测单列表，`GET /api/supplement-orders/{id}` 详情（已签点逐点回传状态与批次），`GET /api/runs/{id}/supplement-order` 按计算单反查 |
| 分批回传 | `POST /api/supplement-orders/{id}/returns` 交回 `{readings:[{sample_id,depth_cm}], idempotency_key?}`；`POST /api/supplement-orders/{id}/returns/csv` 交回 `sample_id,depth_cm` CSV；`POST /api/runs/{run_id}/returns` 为计算单入口 |
| 回传重算与新走线 | 回传受理后读数并入实测点、生成新数据版本并自动入队重算；`GET /api/domain/snow-transect-packets/{run_id}` 按新区间重分流，`inherited_signed` 给出已签未回、留在原走线的点 |
| 补测单导出 | `GET /api/supplement-orders/{id}/handoff.csv` 导出签发明细并附 `returned_depth_cm` |
| 审计 | `GET /api/audit` 读取导入、计算、签发、回传、退回记录 |

## 模型与输入

**各向异性 Matérn 高斯过程与预测区间补测分流**

Matérn 3/2 核以沿栅 19 m、下风 11 m 缩放距离，模型标准化后加入 0.008 噪声方差。先以三条以上拟合样线拟合，在独立盲测样线上要求 MAE 至少比中位数基线低 10%，且 95% 区间覆盖达到 50%。通过后用同轮全体实测点重建雪深场。按 μ ± 1.96σ 生成预测区间并截断非负。先核验下界达到阈值的深雪点，再把宽度至少 44 cm 的点视为待补空白，剩余区间穿越阈值的点用于确认边界。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 测点编号 | text |
| `survey_round` | 观测轮次 | text |
| `transect` | 样线编号 | text |
| `along_fence_m` | 沿栅桩距（m） | 0–300 |
| `downwind_m` | 下风向距离（m） | 0–150 |
| `split` | 测点用途 | 实测拟合 / 实测盲测 / 待补测 |
| `depth_cm` | 实测雪深（cm） | 0–600 · 可空 |

运行参数 `drift_threshold_cm` 默认 57，范围 20–130。比较模型区间下界、宽度和阈值覆盖，生成实地补测建议。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19527/healthz
```

API `http://127.0.0.1:19527`，OpenAPI 入口 `/docs`，数据库端口 `18027`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19527/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `垣岭_试验导雪栅S09样线_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 07:38 录入垣岭_试验导雪栅S09样线_2026-11-29.csv，保留两条整样线盲测。
2. 07:55 汇总 32 点拟合、16 点盲测、10 点待补测，输入 57 cm 走廊深度线。
3. 08:04 核对独立样线 MAE 与区间覆盖，过门槛后重建曲面。
4. 08:12 核对 YL-P01 在 35 m 样线下风 29 m，预测下界超过 70 cm。
5. 08:20 将离开已测范围的 YL-P04 放入空白样带，YL-P03 维持巡点。
6. 08:32 签发 YL-P01，测深员的 YL-T35 样线包中出现下风向 29 m 测点。

## 补测回传班次

签发即开具一张持久化的**补测单**（`supplement_orders`，一张计算单至多一张），单上记录全部已签点、首算参数与原分流快照；已发补测单在后续任何重算之后仍可经列表、详情与 CSV 导出查询。

补测队按补测单分批交回已签点雪深：

```bash
curl -fsS http://127.0.0.1:19527/api/supplement-orders/<order_id>/returns \
  -H "Authorization: Bearer <analyst-token>" -H 'Content-Type: application/json' \
  -d '{"idempotency_key":"batch-20261129-01","readings":[{"sample_id":"YL-P01","depth_cm":87.4}]}'
```

业务规则与实现口径：

- **只收已签点**：回传 `sample_id` 必须在补测单名单内，否则 422；雪深按 CSV 同口径限制 0–600 cm。
- **重试不新增读数**：相同 `idempotency_key` 或相同归一化载荷指纹的重复提交直接回放首次受理结果（同一批次、同一重算单），不写新读数。
- **同点两个深度拦下**：同一批内同点异深返回 422；跨批次对同一已回传点上报不同深度返回 409；相同深度按重试处理。数据库层以 `(order_id, sample_id)` 唯一约束兜底。
- **并入重拟合、盲测沿用首算**：每批新读数把对应 `待补测` 行改为 `实测拟合` 并写入深度，生成内容哈希去重的新数据版本，自动入队一张新 Run。重算仍跑同一套 Matérn 流程，但三项盲测指标（MAE、中位数基线、95% 覆盖率）通过 `carries_metrics_from` 直接沿用首算结果，不再用扩大后的拟合集重新评定门槛。
- **按新区间重分流**：新 Run 的结果行是剩余候选点在新 μ±1.96σ 区间下的重新分流；补测包 `recommended_order` 按新决策与区间宽度重排。
- **已签未回留在原走线**：组装新补测包时，同谱系更早补测单中已签但尚无回传的点，以原决策任务（`task`）和原下风向顺序并入各样线 `signed_route`，条目标记 `route_source:"issued"` 并附 `order_id/order_code`，同时在顶层 `inherited_signed` 列出；已回传点转为实测点，不再出现在候选与走线中。
- **中断可恢复**：重算复用 Run 队列的租约（10 分钟）、`skip_locked` 领取与最多 3 次尝试；worker 崩溃后租约过期的 `running` 单会被重新领取并整单重算，批次受理与数据版本在事务内落库，Redis 唤醒失败时 worker 轮询数据库兜底。
- **签发时效**：每张 Run 带谱系根 `lineage_root` 与修订水位 `input_revision`（等于其并入的全局回传批次序号）。复核签发时若同谱系已有更新批次（`MAX(return_batches.seq) > run.input_revision`），该旧结果返回 409「已有更新的补测回传……不能签发」，必须基于最新回传重算后再签发。

回传接口另挂有等价路径 `/api/survey-orders`、`/api/orders`、`/api/backfill-orders` 下的同名子资源，以及 `POST /api/runs/{run_id}/returns`、`POST /api/supplement-returns`（请求体带 `order_id`），便于不同接入方对接。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
