# 素屿·暖焙 · 烘焙商城后端（FastAPI MVP）

> 植物之味 · 温暖如岛。后端提供真实可信的商品目录、可预约时段/容量、结算报价、订单创建（含幂等与并发预占）、取消、开发环境模拟支付、过期预占清理及独立管理员后台能力。
>
> **本轮不接真实微信登录 / 微信支付 / 短信 / 地图 / 物流；不修改前端、不修改 `/home/Ethan/bakery-db`、不修改 Nginx/systemd。**

---

## 一、技术栈与依赖

- Python：现有 Conda 环境 `/home/Ethan/miniconda3/envs/fastapi-env`（Python 3.11.18，未新建 venv/Conda 环境）
- FastAPI 0.165.0 / Starlette 1.10.0 / Pydantic 2.14.4 / pydantic-settings 2.16.4
- SQLAlchemy 2.1.9（同步会话，事务边界清晰）/ Alembic 1.20.1 / MySQL 8.0.46 / PyMySQL 1.2.4 / cryptography 51.0.1
- 测试：pytest 9.2.0 + httpx 0.29.0（FastAPI TestClient）
- 依赖版本锁定：`requirements.txt`（运行）与 `requirements-dev.txt`（测试）；本轮只补装了缺失的 `pydantic-settings`、`alembic`、`pymysql`、`cryptography` 及其必要传递依赖，未升级已有包。

> 现有 fastapi/starlette 组合下，TestClient 会输出一条“httpx 与 starlette.testclient 已弃用”的警告（提示未来改用 httpx2）。这是预装环境版本组合的提示，不影响测试结果；本轮未升级/更换 httpx。

## 二、现有 MySQL 如何被发现与使用

只读检查了 `/home/Ethan/bakery-db/docker-compose.yml`、`mysql/conf/my.cnf`，并执行了 `docker ps` / `docker inspect bakery-mysql`：

- 容器 `bakery-mysql`（`mysql:8.0`，运行中），映射 `0.0.0.0:3306->3306`
- 数据目录挂载：`/home/Ethan/bakery-db/mysql/data -> /var/lib/mysql`
- 配置挂载：`/home/Ethan/bakery-db/mysql/conf -> /etc/mysql/conf.d`（utf8mb4 / utf8mb4_unicode_ci）
- 容器内原有 `bakery_db` 数据库与既有账号均保持原样，未做任何修改、迁移、清库或删除。

为了隔离数据，通过现有容器内的 root 凭据**只新建**了以下对象（未触碰 `bakery_db` 及数据文件）：

| 数据库 | 用途 | 字符集 |
| --- | --- | --- |
| `vegan_bakery` | 开发业务库 | utf8mb4 / utf8mb4_unicode_ci |
| `vegan_bakery_test` | 自动化测试专用库（每测清空重建数据） | utf8mb4 / utf8mb4_unicode_ci |

| 账号 | 权限 |
| --- | --- |
| `vegan_bakery_app` | 仅对上述两个库有 `SELECT, INSERT, UPDATE, DELETE`（运行时使用） |
| `vegan_bakery_migrator` | 仅对上述两个库有 DDL/DML 权限（Alembic 迁移使用） |

所有连接串、随机密码与签名密钥只写入本地 `.env`（权限 `600`，已加入 `.gitignore`），仓库内任何文件均不包含真实凭据。创建命令是一次性的环境初始化操作，未写入仓库。

## 三、启动方式

```bash
cd /home/Ethan/vegan-bakery-api
# 以下命令直接使用现有 Conda 环境，也可先 conda activate fastapi-env
PY=/home/Ethan/miniconda3/envs/fastapi-env/bin/python

# 1) 数据库迁移（使用 .env 中的 MIGRATION_DATABASE_URL，只作用于 vegan_bakery）
/home/Ethan/miniconda3/envs/fastapi-env/bin/alembic upgrade head
/home/Ethan/miniconda3/envs/fastapi-env/bin/alembic current

# 2) 演示种子数据（幂等、可重复执行；production 环境会拒绝执行）
$PY -m scripts.seed_dev

# 3) 启动开发服务
/home/Ethan/miniconda3/envs/fastapi-env/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 接口文档：<http://127.0.0.1:8000/docs>（OpenAPI：`/openapi.json`）
- 健康检查：`GET /api/v1/health`（含数据库连接状态）、`GET /api/v1/health/live`（仅进程存活）
- 应用启动**不会**自动建表（无 `create_all`）或自动运行过期清理任务。

### 过期预占清理 worker

```bash
$PY -m app.worker expire-orders --limit 200
```

- 独立命令，可在 cron/systemd timer 中按分钟执行（本轮未修改系统定时任务）。
- 不在 API 进程启动时运行；重复执行幂等。
- 下单事务与 API 读取也会识别已过期占用：读取时从余量中剔除过期 held 占用；创建订单时在事务内懒清理相关资源上的过期占用。

### 管理员账号

种子脚本按 `.env` 中的 `ADMIN_BOOTSTRAP_USERNAME` / `ADMIN_BOOTSTRAP_PASSWORD` 初始化管理员（已存在则不覆盖）。登录接口：`POST /api/v1/admin/auth/login`。凭据仅保存在本地 `.env`（权限 600），请勿提交或分享。

## 四、配置说明（`.env` / `.env.example`）

| 变量 | 说明 |
| --- | --- |
| `ENVIRONMENT` | `development` / `test` / `production` |
| `DATABASE_URL` | 应用运行时连接串（最小权限账号） |
| `MIGRATION_DATABASE_URL` | Alembic 迁移连接串（仅 DDL 库账号） |
| `TEST_DATABASE_URL` / `TEST_MIGRATION_DATABASE_URL` | 测试库连接串；库名必须以 `_test` 结尾 |
| `SECRET_KEY` | 签名令牌密钥（本地随机生成） |
| `PAYMENT_MODE` | `mock`（仅 development/test 生效）/ `disabled`；`ENVIRONMENT=production` 时无论取值如何模拟支付都不可用 |
| `ORDER_RESERVATION_MINUTES` | 未支付订单预占时长，默认 15 分钟 |
| `TIMEZONE` | 业务日期时区，默认 `Asia/Shanghai`；所有时间戳均为带 Z 的 UTC ISO 字符串 |
| `CORS_ORIGINS` | 允许的前端来源（逗号分隔） |
| `ADMIN_BOOTSTRAP_USERNAME` / `ADMIN_BOOTSTRAP_PASSWORD` | 仅开发种子脚本初始化管理员用 |

## 五、数据库与迁移

- 初始迁移：`alembic/versions/65304c0b00c3_initial_schema.py`（Alembic 管理全部表结构；迁移一致性已用 `alembic check` 验证：`No new upgrade operations detected`）。
- 迁移到开发库与测试库均从空库成功执行（测试库由 pytest 会话自动 `upgrade head`）。
- 核心表：`customers`、`customer_addresses`、`admin_users`、`categories`、`products`、`product_channels`、`product_skus`、`sku_fulfillments`、`customization_options`、`customization_choices`、`stores`、`fulfillment_methods`、`delivery_regions`、`promotion_rules`、`shipping_provinces`、`slot_templates`、`business_calendars`、`calendar_exceptions`、`slot_capacities`、`sku_daily_capacities`、`inventory`、`app_settings`、`orders`、`order_addresses`、`order_lines`、`order_line_customizations`、`order_events`、`resource_reservations`、`idempotency_records`、`payments`、`payment_events`、`refunds`。
- 约束与索引：订单号/幂等键唯一、订单明细外键引用 SKU/商品、预占记录外键关联时段容量/SKU 日产能/库存、库存与容量非负/不超卖检查约束、过期扫描索引等。

## 六、业务规则与实现要点

- **金额**：全部为整数「分」，禁止浮点；优惠、运费、定制价差由服务端从数据库规则计算，前端传入的金额/运费/折扣/状态字段全部忽略。
- **商品与履约**：鲜作商品仅走西安通道（`pickup` / `local_delivery`），常温快递商品仅走 `express`；`product_channels`、`sku_fulfillments`、`fulfillment_methods` 全部数据库维护。
- **定制项**：文本必填/字数上限、选项合法性、默认值与价差按前端一致规则在服务端校验；订单保存定制文字快照。
- **时段与容量**：`slot_capacities`（日 + 履约方式 + 时段）、`sku_daily_capacities`（日 + SKU + 履约方式）、`inventory`（可售库存）共同决定余量；片区 `capacity_reduction` 真实影响同城配送余量。读取时能识别已过期但尚未清理的预占。
- **报价不占容量**；**创建订单**在同一事务里重新校验资格/联系人/地址/时段/真实容量，插入幂等记录并原子预占（订单行锁 + 资源行锁 `SELECT ... FOR UPDATE` + 条件 `UPDATE` + 唯一约束）。
- **幂等**：下单以 `(customer_id, client_request_id)` 唯一，重复提交返回同一张订单且不重复扣减；不同顾客使用相同 `clientRequestId` 互不影响。支付通知按 `(provider, event_id)` 与渠道交易号双重幂等。
- **订单状态**：`payment_status`、`production_status`、`fulfillment_status` 三个独立字段；顾客只能创建/查看/取消/（开发环境）模拟支付自己的订单，不能设置制作/履约状态。后台流转遵循 `app/modules/orders/state_machine.py` 的合法转换表并记录 `order_events`。
- **支付过期异常路径**：未支付订单超过预占时间即取消并释放资源；若支付成功通知在取消/过期后才到达，不恢复容量、不扣减库存，记录收款并生成待退款单（`refunds`，一支付最多一退款），开发环境可由管理员模拟退款，重复通知/重复退款保持幂等。
- **快照**：订单保存商品名、规格、单价、定制内容、联系人、地址、门店/时段文案与金额快照，后续后台改商品不影响历史订单。
- **顾客身份**：`POST /api/v1/auth/guest` 签发 HMAC 签名访客 Bearer 令牌（对应 `customers` 表），订单接口必须携带令牌且只操作本人订单；非本人订单一律返回 404 避免枚举。后续微信登录可实现同一 `customers`/令牌签发逻辑并绑定 `wechat_openid`。
- **管理端认证**：独立 `admin_users` 表 + 独立 `admin` 类型令牌；所有后台写接口均需管理员令牌，顾客令牌/无令牌返回 401。
- **错误结构**：`{ "code", "message", "field", "details" }`，错误码沿用前端业务含义并映射合理 HTTP 状态；数据库异常与堆栈不返回给顾客，日志也不记录 SQL、连接串或令牌。
- **模拟支付保护**：仅当 `ENVIRONMENT ∈ {development, test}` 且 `PAYMENT_MODE=mock` 时可用；`production` 下即使误配 `mock` 也会返回 403 `FORBIDDEN`。真实支付适配接口见 `app/integrations/payments.py`（含微信支付占位实现）。

更完整的接口清单、状态转换表与错误码见 [`docs/api.md`](docs/api.md)。

## 七、目录结构

```
app/
  main.py                  FastAPI 入口（统一异常、CORS、访问日志、路由）
  worker.py                独立维护任务（expire-orders）
  models.py                汇总全部 ORM 模型
  core/                    配置、时钟/时区、数据库会话、错误、日志、安全
  api/                     依赖（认证、DB 会话）、路由聚合、健康检查
  modules/
    catalog/               分类、商品、SKU、定制项
    inventory_or_capacity/ 时段/产能/库存/日历/区域/运费/优惠/营业设置
    checkout/              报价领域纯规则、表单校验、报价服务
    orders/                订单模型、创建/查询/取消、预占、过期生命周期、状态机
    payments/              支付/退款模型、模拟支付与支付通知幂等处理
    customers/             顾客与访客身份
    admin/                 管理员认证、后台商品/容量/订单服务
  integrations/            支付、通知、物流适配接口与占位实现
  seed/                    演示种子数据（显式标注演示，仅 dev/test）
alembic/                   迁移脚本
scripts/seed_dev.py        可重复执行的种子命令
tests/
  unit/                    纯规则单元测试（定制、金额、状态机、安全、配置）
  integration/             真实 MySQL 集成测试（含并发、幂等、过期、权限）
docs/api.md                接口与状态说明
```

## 八、测试

```bash
cd /home/Ethan/vegan-bakery-api
/home/Ethan/miniconda3/envs/fastapi-env/bin/python -m pytest
```

- 共 **56** 个测试，全部通过（unit + 真实 MySQL 集成测试）。
- 测试只连接 `.env` 中的 `TEST_DATABASE_URL`（`vegan_bakery_test`）；`tests/conftest.py` 与集成 fixture 双重断言库名以 `_test` 结尾并拒绝在非测试库上清理数据。
- 集成测试每个用例前清空测试库并重新写入演示种子（使用独立测试库，不影响 `vegan_bakery` / `bakery_db`）。

实测验证记录（本轮实际执行）：

- `alembic upgrade head` → 成功；`alembic current` → `65304c0b00c3 (head)`；`alembic check` → `No new upgrade operations detected.`
- `python -m scripts.seed_dev` 连续运行两次：第一次写入演示商品/规则/容量/管理员，第二次各项均为 `+0`（幂等）。
- `python -m app.worker expire-orders` → `{"task": "expire-orders", "processed": 0}`。
- 在 fastapi-env 中启动 Uvicorn（`127.0.0.1:8000`）并用真实 HTTP 请求验证：`/docs` Swagger UI 200、`/openapi.json` 25 个路径、健康检查、商品筛选、时段、报价（48200 - 2000 = 46200，整数分）、访客令牌、创建订单、查询、取消、管理员登录与订单列表均成功。
  - 说明：这次真实运行在开发库 `vegan_bakery` 中留下 1 笔已取消的联调验证订单（`XNWB-261223-LBGZRZMLQZ`），不影响后续种子或测试。
- 测试覆盖重点：商品通道筛选与 404、定制项必填/字数/选项/价差/限购、篡改金额无效、报价不占容量、创建才预占、真实并发抢最后 1 个名额仅 1 人成功、并发相同 `clientRequestId` 只生成 1 单、重复取消/模拟支付/过期清理/支付回调幂等、取消或超时后资源恢复、超时后到账走待退款路径且不恢复容量、非法状态转换被拒、非所有者不能读/取消/支付、生产配置下模拟支付不可用、统一错误结构、数据库异常不泄漏内部细节。

## 九、本轮未完成 / 待后续事项

1. **真实支付未接入**：微信支付需要商户号、证书、APIv3 密钥、回调域名等凭据；本轮仅定义 `PaymentAdapter` 接口、`WeChatPayAdapter` 占位与开发/测试模拟支付（`/orders/{order_no}/demo-pay`、`/admin/orders/{order_no}/refund` 均为模拟，不是正式支付实现）。
2. **真实微信登录未接入**：当前为签名访客令牌；`customers.kind` / `wechat_openid` 已预留，接微信登录后沿用同一令牌签发与订单归属逻辑。
3. **短信、地图、物流接口未接入**：`app/integrations/notifications.py`、`shipping.py` 为预留接口；物流单号由后台手工录入，无轨迹查询。
4. **管理员会话**：当前为密码登录 + 签名令牌（有效期内无服务端吊销/刷新/限流），上线前应补充强密码策略、登录限流、令牌吊销与审计、角色细分权限。
5. **前端联调**：本轮未修改前端；现有前端仍读取 mock/localStorage。下一步需在 `src/services/*` 的服务层加 HTTP 适配器：先调用 `POST /api/v1/auth/guest` 获取并保存令牌，再把商品/时段/报价/订单请求转发到 `/api/v1`，并将错误体的 `code/message/field` 映射为 `ServiceError`。`/orders` 列表现在按令牌只返回本人订单；预置演示订单（`seedOrders`）需由前端移除或迁移。
6. **部署相关**：未修改 Nginx/systemd/证书，未容器化 FastAPI；已提供独立 `worker` 命令，上线时需配置定时任务（如每分钟运行 `python -m app.worker expire-orders`）。
7. **其他**：未初始化 Git 仓库（目录非 Git 仓库，未提交任何内容）；`bakery-db` 与既有 `bakery_db` 未改动。
