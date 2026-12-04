# 会员端对接意向接口（Mini Connect Requests）

会员小程序「我想对接接口」的后端实现：会员对已发布资源提交对接意向、查看自己的对接列表、撤回进行中的意向。
提交后写入商机线索（同步调用 + 事务性 outbox 兜底），响应与列表不返回任何一方联系方式。

- 技术栈：Python 3.11、FastAPI、SQLAlchemy 2.0（ORM）、Pydantic v2、Alembic、pytest、PostgreSQL 16（psycopg 3）
- 数据表统一带 `id`(UUID) / `org_id` / `site_id` / `created_at` / `created_by` / `updated_at` / `deleted_at`
- 所有时间戳按 UTC 存取（自定义 `UtcDateTime` 类型），每日额度按配置时区（默认 UTC+8）计算

## 快速开始

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

export DATABASE_URL="postgresql+psycopg://postgres@pg16:5432/mini_connect"   # 换成你的 PG16 主机
export MINI_TOKEN_SECRET="replace-with-a-long-random-secret"
alembic upgrade head
uvicorn app.asgi:app --port 8000
```

健康检查：`GET /healthz` -> `{"status": "ok"}`。

## 配置（全部来自环境变量，不落盘）

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 无（必填） | PostgreSQL 16 连接串，`postgresql+psycopg://...` |
| `MINI_TOKEN_SECRET` | `insecure-local-dev-secret` | 登录态 HMAC 密钥，生产必须替换 |
| `MINI_TOKEN_TTL_SECONDS` | `43200` | 令牌有效期 |
| `CONNECT_DAILY_LIMIT` | `10` | 每用户每日提交上限 |
| `QUOTA_UTC_OFFSET_MINUTES` | `480` | 额度「当天」所用时区偏移（分钟） |
| `PAGE_SIZE_DEFAULT` / `PAGE_SIZE_MAX` | `20` / `50` | 列表分页默认值与上限 |
| `LEAD_SERVICE_URL` | 空 | 线索服务地址；为空时使用本地记录型桩 |
| `LEAD_TIMEOUT_SECONDS` | `3.0` | 线索服务超时 |
| `CONTENT_SAFETY_BLOCKLIST` | 内置词库 | 内容安全词库，逗号分隔 |
| `OUTBOX_MAX_ATTEMPTS` | `10` | outbox 事件最大重试次数 |

## 接口

登录态：`Authorization: Bearer <token>`。令牌只携带用户 id（`sub`），用户所属企业在服务端从数据库读取，
客户端无法通过改令牌伪造成其他企业。

### POST /api/mini/resources/{resource_id}/connect-requests

请求体：

```json
{"intent": "希望与贵司在供应链数字化方面对接，计划安排一次线上沟通。", "expected_way": "online"}
```

- `intent`：10-300 字，提交前做联系方式检测与内容安全检测
- `expected_way`：`online` | `offline` | `event`
- 成功 `201`，响应含 `id`、`status`、`intent`、`resource`、`counterpart_org`、`submitted_at`、`status_changed_at`、`staff_note_public`、`lead_sync`

校验顺序（错误码优先级自高到低）：

| 场景 | 状态码 | code |
| --- | --- | --- |
| 资源不存在 / 未发布 / 已删除 | 404 | `RESOURCE_NOT_FOUND` |
| 资源属于本企业 | 422 | `OWN_RESOURCE` |
| 同一用户对该资源已有进行中意向 | 409 | `DUPLICATE_ACTIVE_REQUEST` |
| 当日第 11 条 | 429 | `DAILY_LIMIT_EXCEEDED`（带 `Retry-After`） |
| `intent` 含联系方式 | 422 | `INTENT_CONTACT_INFO`（`details.patterns` 只给种类名） |
| `intent` 未通过内容安全 | 422 | `INTENT_CONTENT_UNSAFE` |

### GET /api/mini/me/connect-requests

查询参数：`status`（可重复或逗号分隔，取值 `submitted`/`following`/`connected`/`closed`/`withdrawn`）、
`page`（从 1 开始）、`page_size`（默认 20，上限 50）。
按 `submitted_at` 倒序返回，字段包含资源标题、对方企业简称、状态、提交时间与 `staff_note_public`。

### POST /api/mini/me/connect-requests/{id}/withdraw

仅 `submitted` / `following` 可撤回到 `withdrawn`（200）；其余状态 409 `INVALID_STATE_TRANSITION`；
非本人或不存在 404 `CONNECT_REQUEST_NOT_FOUND`。撤回同样写 outbox 事件。

### 错误响应

```json
{"code": "DUPLICATE_ACTIVE_REQUEST", "message": "该资源已有进行中的对接意向", "details": {"resource_id": "..."}}
```

参数校验失败统一为 422 `VALIDATION_ERROR`，`details.errors` 只含 `loc` / `type` / `msg`，**不回显请求原文**，
避免把用户误填的手机号写回响应或日志。

## 联系方式防泄漏

1. 入参：`intent` 命中手机号、座机、400 热线、境外号码、邮箱、微信、QQ 中任一种类即 422，响应只返回种类名。
2. 出参：`intent`、资源标题、对方企业简称、`staff_note_public` 在序列化前统一过 `redact_contact()`，命中片段替换为 `[已隐藏]`；
   历史脏数据也不会带出联系方式。
3. 响应模型 `ConnectRequestOut` / `ConnectRequestPage` 不含任何联系方式字段，参数校验错误不回显输入。

## 依赖桩

| 依赖 | 接口 | 默认实现 | 说明 |
| --- | --- | --- | --- |
| 商机线索服务 | `LeadClient.create_lead(LeadDraft) -> lead_id` | `RecordingStubLeadClient` | 记录调用并返回 `LEAD-STUB-000001` 递增编号；配置 `LEAD_SERVICE_URL` 时改用 `HttpLeadClient` |
| 内容安全 | `ContentSafety.check(text) -> SafetyVerdict` | `KeywordContentSafety` | 本地词库实现，可替换为真实内容安全服务 |
| 登录态签发 | `issue_token()` / `decode_token()` | HMAC-SHA256 | 只签名用户 id；真实环境由小程序登录流程签发给客户端 |
| 时钟 | `Callable[[], datetime]` | `utcnow` | 测试注入 `FakeClock` 验证每日额度边界 |

线索服务 HTTP 契约（`HttpLeadClient`）：`POST {LEAD_SERVICE_URL}/internal/v1/leads`，
请求头 `Idempotency-Key` 为对接意向 id，响应体至少包含 `lead_id`。

## 数据与一致性

- 对接意向表 `connect_requests`：`org_id` 为请求方企业，`resource_org_id` 为资源方企业，`requester_user_id` 为提交人。
- 活跃唯一索引 `uq_connect_requests_active`：`(requester_user_id, resource_id) WHERE status IN ('submitted', 'following') AND deleted_at IS NULL`，
  服务层判重之外由数据库兜底，撤回后可再次提交。
- 提交时「意向行 + outbox 事件」在同一事务提交；事务提交后再同步调用线索服务：
  成功则回写 `lead_id`、事件标记 `published_at` 并返回 `lead_sync="synced"`；
  失败（`LeadSyncError`）不回滚业务数据，返回 `lead_sync="queued"`，事件保留未发布状态、累加 `attempts` 并记录 `last_error` 等调度器重试。
- outbox 事件类型：`resource.connect_requested`（提交）、`resource.connect_request_withdrawn`（撤回）。

## 测试

```bash
export DATABASE_URL="postgresql+psycopg://postgres@pg16:5432/mini_connect"
python -m pytest -q
```

109 条用例，覆盖：三个接口的成功/失败/边界、判定顺序、每日额度跨日、分页与过滤、响应字段白名单与联系方式零泄漏、
数据库 CHECK 约束与活跃部分唯一索引、Alembic 迁移/回滚、线索客户端 HTTP 契约与失败分支、内容安全可替换。

测试连接真实 PostgreSQL 16 实例：`DATABASE_URL` 由环境变量提供，建表由 `alembic upgrade head` 迁移链完成
（不用 `create_all`），每个用例前 `TRUNCATE` 业务表；迁移用例在实例内另建随机 scratch 库跑 upgrade/downgrade。
另注入固定时钟与记录型线索桩，不依赖外网。

## 目录结构

```text
app/
  api/routes.py            三个接口
  auth.py                  HMAC 登录态与当前用户
  config.py                环境变量配置
  db.py                    引擎/会话工厂
  deps.py                  会话依赖
  errors.py                统一错误结构（校验错误不回显输入）
  models.py                ORM 模型、枚举、CHECK、活跃唯一索引
  schemas.py               Pydantic 入参/出参
  services/connect_requests.py  提交/列表/撤回业务逻辑
  services/leads.py        线索服务协议、记录型桩、HTTP 客户端
  services/outbox.py       事务性 outbox
  services/text_guard.py   联系方式识别/脱敏、内容安全
  main.py                  create_app 组装（依赖可注入）
  asgi.py                  uvicorn 入口
migrations/                Alembic（0001_initial）
tests/                     pytest 用例与夹具
```

## 已知限制

- 只实现会员端 3 个接口；运营端审核、状态推进（`following`/`connected`/`closed`）、消息通知均不在本单范围，
  测试通过直接改库模拟状态变化。
- outbox 只负责落库与线索同步结果标记，未实现后台投递器；撤回事件由后续调度器消费。
- 线索服务与内容安全均为可替换桩，未接真实生产服务；`HttpLeadClient` 只实现单次调用，不负责重试。
- 登录态签发（小程序登录换 token）依赖外部登录流程，本仓库只实现验签与用户装载。
- 验证环境为 PostgreSQL 16.2（真实迁移链建表）；其它 PG 小版本未逐一验证，升级前建议在目标版本重跑全量用例。

