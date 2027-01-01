# TestHub（Python 版）

自动化测试管理平台。Web 层用 Flask，默认存储用 SQLite，可选 MySQL 8.4，默认使用本地数据库和内置队列；Worker 会真实调用姊妹项目 AutoTest Pro 的 CLI 执行用例，解析 `report.json` 回填统计与质量门禁。

> 说明：这是本人独立设计与实现的个人练习项目，未包装成企业生产平台。Redis / RabbitMQ / Vue3 生产档不在默认验收范围内。

## 技术栈

Python 3 · Flask · SQLite(WAL) · 手写 HS256 JWT + RBAC · 事务 Outbox · 后台 Worker · Cron 调度 · 线性插值 Percentile · pytest

## 核心能力

| 能力 | 说明 |
|---|---|
| JWT + RBAC | VIEWER / OPERATOR / ADMIN 三级角色，接口级鉴权；演示级密钥 |
| 事务 Outbox | `th_run` 与 `th_outbox` 同一事务写入，避免"写了任务没发消息" |
| CAS 幂等领取 | `UPDATE ... WHERE status='NEW'` 保证多 worker 只有一个领到；run 状态二次 CAS `PENDING→RUNNING` |
| 幂等键 | `idempotency_key` 唯一索引，重复触发返回同一 run |
| 业务失败 vs 平台故障 | 用例断言失败=业务结果，直接 FAILED 由 CI 门禁拦截，**不重试**；引擎缺失/超时/无报告=平台故障，指数退避重试，超上限进死信 |
| 死信重放 | 生成全新 run，绝不修改历史 |
| 引擎隔离 | 每次运行独立工作目录，复制用例+环境配置快照，写 `config-snapshot.json`/`command.txt`/`engine.log`，动态分配端口 |
| 性能分析 | P50/P90/P95/P99/AVG/MAX 线性插值，数据来自真实 `report.json` 的 `responseTimeMs` |
| CI 门禁 | `GET /runs/{no}/gate` 返回 allowed/exitCode，只有 SUCCESS 且 failed=0 才放行 |
| 单文件控制台 | 免构建 HTML，登录→触发→查询→门禁→性能一条龙 |

## 快速开始

在两个项目的共同父目录下运行以下命令。两个仓库均使用 main 分支。已有本地副本时可直接进入 `testhub` 安装依赖，或用 `TESTHUB_ENGINE_SOURCE` 指向引擎根目录。

```bash
git clone https://github.com/258866-Ronk/autotest-pro.git
git clone https://github.com/258866-Ronk/testhub.git
cd testhub
python -m pip install -r requirements.txt -r ../autotest-pro/requirements.txt
python -m pytest tests                # 单元测试与引擎集成测试
python server.py --no-cron             # 启动 API + Worker（另开终端）
python smoke_test.py                   # 端到端冒烟 14 项
```

浏览器打开 `http://127.0.0.1:9090`。演示账号：`op/123456`（OPERATOR）、`admin/123456`（ADMIN）、`viewer/123456`（VIEWER）。

## 实测结果

```
pytest: 全绿
health: status=UP, engineReady=true
smoke : 14/14 checks passed
run RUN-... -> SUCCESS, 8/8 用例, P95 已计算, CI gate allowed=true
```

## 设计要点

1. **业务失败绝不重试**：断言失败是测试结果，重试没有意义还会污染统计；只有平台级故障才进入重试/死信链路。
2. **Outbox 与 run 同事务**：先写 run 再发消息可能出现"任务存在但没人执行"，放在同一事务里从根上避免。
3. **为什么死信重放生成新 run**：直接改历史 run 会破坏审计链；重放新建 run 保留完整轨迹。
4. **配置快照**：首次执行把用例、CSV 和环境复制到任务的 `inputs/` 目录。引擎按快照路径读取，同一任务重试时复用快照，每次先移除旧报告。引擎源码不在快照内。运行目录可能包含本地配置，请勿公开。

## 核对接口、数据库和用例明细

带现有登录令牌请求 `GET /api/v1/runs/{run_no}/audit`，返回 consistent、issues 和 counts。
审计使用 LEFT JOIN 与条件聚合校验主表及明细。运行中任务返回 not_terminal。
接口返回的汇总可直接传给 `testhub.audit.reconcile(run_no, snapshot)`，检查字段与数据库是否一致。
CI 门禁对「成功但无明细」、用例总数不符、存在失败记录等情况拒绝放行。
一致性通过仅代表数据一致，业务通过仍以 /gate 为准。新增的第 14 项冒烟检查在真实 HTTP 请求中核对计数。

## 运行 MySQL 8.4 演示

安装 Docker Compose v2（支持 up --wait）。在 testhub 目录下执行以下命令，确保相邻目录为
autotest-pro，包含示例用例和引擎。只挂载受信任、不含个人配置的演示副本。
完整联调命令会生成临时密码和随机项目名，启动服务，运行冒烟测试和日志汇总，最后清理此次专用容器与卷。

```bash
python compose_check.py
```

长期保留本地演示数据时，先在本机 .env 设置独立的 TESTHUB_MYSQL_PASSWORD 和 TESTHUB_SECRET，
不要提交。执行 `docker compose up -d --build --wait`，访问 http://127.0.0.1:9090，
用 `docker compose exec app python smoke_test.py` 验证。用 `docker compose down` 停止并保留卷。
演示账号仅限本机开发，禁止部署到公网。MySQL 不发布主机端口。默认 SQLite 数据不会自动迁移。
已有 MySQL 卷需沿用首次初始化时的数据库密码。使用独立 MySQL 时按 compose.yaml 设置 TESTHUB_BACKEND
及 TESTHUB_MYSQL_* 环境变量并安装 requirements-mysql.txt。请使用专用空数据库。

## Linux 故障定位

在本地运行测试任务后，可按运行编号读取 data/runs 下的 events.jsonl，或在容器内运行相同命令。

```bash
python -m testhub.diagnose
python -m testhub.diagnose --run RUN-实际编号
grep -h 'engine_timeout' data/runs/RUN-*/events.jsonl
```

事件按尝试记录类别和处理动作，不记录令牌、请求或原始异常。case_failed 表示用例失败；
engine_timeout、engine_missing、report_missing、report_invalid 和 platform_error 区分平台故障。
retry 表示等待重试，dead_letter 表示已耗尽重试。脚本在无记录或出现损坏行时退出码为 1。
结合该次运行的 engine.log 和 report.json 进一步分析。不要公开运行目录、快照和日志。

## 并发触发、领取与事务回归

```sh
python -m pytest -q tests/test_concurrency.py
```

测试使用临时 SQLite 文件、独立的 Flask 测试客户端和线程屏障，不会启动生产任务。

- 20 个客户端提交同一幂等键，核对只生成一个运行编号、一行任务和一条 Outbox 消息。随后 8 个线程竞争领取，检查只有一个成功、任务进入 RUNNING 且 attempt 为 1。
- 12 个不同键分别创建。相同键再次提交必须匹配套件和执行模式，冲突时 HTTP 409。MySQL 唯一键竞争后的重查路径也执行同一校验。
- 注入 Outbox 写入失败，检查主任务一并回滚。解除故障后使用原键重试，可正常创建。

以上验证覆盖单次领取和事务一致性，不涵盖进程崩溃后的端到端恰好一次执行。MySQL 的 Compose 冒烟检查与这里的 SQLite 并发测试分开统计。
