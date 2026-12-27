# 素屿·暖焙 · 烘焙商城后端（FastAPI MVP）

> 植物之味 · 温暖如岛。后端提供真实可信的商品目录、可预约时段/容量、结算报价、订单创建（含幂等与并发预占）、取消、开发环境模拟支付、过期预占清理，以及独立管理员后台能力。
>
> 本轮新增：后台商品全生命周期（分类 / 商品 / SKU / 定制项 / 本地商品图片）、公共结算配置 `GET /api/v1/checkout/options` 与后台经营设置（门店、配送片区、全国快递、自动满减、取消说明）。
>
> **本轮不接真实微信登录 / 微信支付 / 短信 / 地图 / 骑手 / 对象存储；不修改前端、不修改 `/home/Ethan/bakery-db`、不修改 Nginx/systemd。**

---

## 一、技术栈与依赖

- Python：现有 Conda 环境 `/home/Ethan/miniconda3/envs/fastapi-env`（Python 3.11.18，未新建 venv/Conda 环境）
- FastAPI 0.165.0 / Starlette 1.10.0 / Pydantic 2.14.4 / pydantic-settings 2.16.4
- SQLAlchemy 2.1.9（同步会话，事务边界清晰）/ Alembic 1.20.1 / MySQL 8.0.46 / PyMySQL 1.2.4 / cryptography 51.0.1
- 图片处理与上传：Pillow 12.3.0、python-multipart 0.0.37（本轮仅向现有 Conda 环境补装这两个必要依赖）
- 测试：pytest 9.2.0 + httpx 0.29.0（FastAPI TestClient）
- 依赖版本锁定：`requirements.txt`（运行）与 `requirements-dev.txt`（测试）。

> 现有 fastapi/starlette 组合下，TestClient 会输出一条“httpx 与 starlette.testclient 已弃用”的警告（提示未来改用 httpx2）。这是预装环境版本组合的提示，不影响测试结果；本轮未升级/更换 httpx。

## 二、现有 MySQL 如何被发现与使用

只读检查了 `/home/Ethan/bakery-db/docker-compose.yml`、`mysql/conf/my.cnf`，并执行 `docker ps` / `docker inspect bakery-mysql`：

- 容器 `bakery-mysql`（`mysql:8.0`，运行中），映射 `0.0.0.0:3306->3306`
- 数据目录挂载：`/home/Ethan/bakery-db/mysql/data -> /var/lib/mysql`
- 配置挂载：`/home/Ethan/bakery-db/mysql/conf -> /etc/mysql/conf.d`（utf8mb4 / utf8mb4_unicode_ci）
- 容器内原有 `bakery_db` 数据库与既有账号均保持原样，未做任何修改、迁移、清库或删除。

通过现有容器内凭据只新建/使用以下专用数据库：

| 数据库 | 用途 | 字符集 |
| --- | --- | --- |
| `vegan_bakery` | 开发业务库 | utf8mb4 / utf8mb4_unicode_ci |
| `vegan_bakery_test` | 自动化测试专用库（每测清空重建数据；库名必须以 `_test` 结尾） | utf8mb4 / utf8mb4_unicode_ci |

所有连接串、随机密码与签名密钥只写入本地 `.env`（权限 `600`，已加入 `.gitignore`），仓库内任何文件均不包含真实凭据。

## 三、启动方式

```bash
cd /home/Ethan/vegan-bakery-api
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
- 公共结算配置：`GET /api/v1/checkout/options`（无需登录）
- 商品图片：`/media/products/<随机文件名>`（本地持久目录，见下文“媒体目录与部署注意事项”）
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
| `ORDER_RESERVATION_MINUTES` | 未支付订单预占时长，默认 15 分钟；同时用于 `/checkout/options` 的 `booking.reservationMinutes` 与订单预占到期时间 |
| `TIMEZONE` | 业务日期时区，默认 `Asia/Shanghai`；用于订单/时段/公共配置 |
| `CORS_ORIGINS` | 允许的前端来源（逗号分隔） |
| `ADMIN_BOOTSTRAP_USERNAME` / `ADMIN_BOOTSTRAP_PASSWORD` | 仅开发种子脚本初始化管理员用 |
| `MEDIA_ROOT` | 本地持久化商品图片目录，默认 `/home/Ethan/vegan-bakery-api/uploads`（相对路径按项目根解析）；已加入 `.gitignore` |
| `MEDIA_URL_PREFIX` | 图片对外 URL 前缀，默认 `/media`；数据库只保存 `products/<随机文件名>` 相对路径 |
| `MEDIA_MAX_UPLOAD_BYTES` | 单张图片上传上限，默认 `5242880`（5MB）；超限返回 413 `FILE_TOO_LARGE` |

## 五、数据库与迁移

- 初始迁移：`alembic/versions/65304c0b00c3_initial_schema.py`
- 本轮迁移：`alembic/versions/3b436b8d3449_extend_catalog_media_and_storefront_.py`（在初始迁移之上新增，不修改旧迁移）
  - 新表 `product_images`：商品图片相对路径、说明、排序、主图/启用标记、内容类型与尺寸元数据；外键指向 `products`（`RESTRICT`）。
  - `stores.closed_note`：店休说明（回填现有演示门店“每周一店休（演示）”）。
  - `order_lines.image_url`：可为空的图片 URL 快照；旧订单保持 `NULL`，继续按旧 `imageKey` 展示。
  - `customization_options.is_active`：定制项整组保存时停用被移除的模板项，避免物理删除/外键问题。
  - 缺失时为 `app_settings` 写入默认 `cancel_policy_short` / `cancel_policy_full`（与演示文案一致）。
- Alembic 管理全部表结构；应用启动不执行 `create_all`。迁移已验证：开发库从旧版保留现有数据升级成功、空测试库从零升级到 head、`alembic check` 为 `No new upgrade operations detected.`。
- 核心表：`customers`、`customer_addresses`、`admin_users`、`categories`、`products`、`product_channels`、`product_skus`、`sku_fulfillments`、`customization_options`、`customization_choices`、`stores`、`fulfillment_methods`、`delivery_regions`、`promotion_rules`、`shipping_provinces`、`slot_templates`、`business_calendars`、`calendar_exceptions`、`slot_capacities`、`sku_daily_capacities`、`inventory`、`app_settings`、`orders`、`order_addresses`、`order_lines`、`order_line_customizations`、`order_events`、`resource_reservations`、`idempotency_records`、`payments`、`payment_events`、`refunds`、`product_images`。
- 约束与索引：订单号/幂等键/商品 slug/SKU 编码/自定义选项键唯一，图片 `file_path` 唯一；订单明细外键引用 SKU/商品；库存与容量非负/不超卖检查约束；图片排序非负与元数据非负检查约束。

## 六、业务规则与实现要点

- **金额**：全部为整数「分」，禁止浮点；优惠、运费、定制价差由服务端从数据库规则计算，前端传入的金额/运费/折扣/状态字段全部忽略。
- **商品与履约**：鲜作商品仅走西安通道（`pickup` / `local_delivery`），常温快递商品仅走 `express`；`product_channels`、`sku_fulfillments`、`fulfillment_methods` 全部数据库维护。后台创建/修改 SKU 及修改商品销售通道时会校验兼容性，禁止制造矛盾状态。
- **商品生命周期**：
  - 公共目录只返回启用分类下、已上架且存在可售 SKU 的商品；公共分类只返回启用分类；公共 SKU 不返回 `trackInventory`/`sortOrder` 等后台字段。
  - 新建商品默认下架草稿；未填 slug 时生成 `product-<随机标识>`；slug 创建后不可修改（修改名称不会改变已有链接）。上架前必须至少有一个启用的 SKU 且其履约方式与商品销售通道兼容。
  - 分类、商品、SKU 均不做物理删除；分类/商品/SKU 通过 `isActive` 停用，历史订单快照不受影响。已有商品继续兼容 `imageKey`，新商品 `imageKey` 为空字符串且可用 `imageUrl`/`images` 展示。
  - SKU 编码唯一；启用 `trackInventory` 时新增 SKU 在同一事务创建 `inventory` 记录（库存非负，初始库存只允许在启用库存管理时填写）。
- **定制项**：后台以“整组有序列表”`PUT /api/v1/admin/skus/{skuId}/customizations` 保存；只支持顾客端可渲染的 `text` / `choice`，校验 option id 唯一、choice value 唯一、文本长度/默认值、选项型默认值必须合法、价差非负、group/type/id/value 枚举/格式与长度；被移除的模板项软停用，订单仍保存下单时文字/选项快照，后续模板修改不影响历史订单。
- **商品图片**：本地持久化媒体（`MEDIA_ROOT/products/`）；Pillow 按真实内容识别 JPEG/JPG/PNG/WebP，拒绝 SVG/HTML/脚本/未知二进制/伪装或与内容不一致的扩展名/路径穿越，纠正 EXIF 方向并缩放至最长边 1600px；随机文件名保存，数据库只存相对路径。每个商品最多一张主图，首图默认主图；排序确定可重复；移除图片只停用关联并保留文件，历史订单图片 URL 仍可访问。
- **图片快照**：`QuoteLine.imageUrl` 与 `OrderLine.imageUrl` 保存结算/下单时主图 URL 快照；旧订单 `imageUrl` 为空时继续使用旧 `imageKey`。
- **公共结算配置与后台设置**：`GET /api/v1/checkout/options` 直接读取数据库与当前环境配置，与 Quote/下单使用同一份有效数据。后台可维护默认门店（含 `closedNote`）、配送片区（id 创建后稳定，停用后公共配置与新订单不再提供）、全国快递（运费/说明/寄送提示/启用省份）、每个通道一条自动满减（可停用，校验优惠不高于门槛）与取消说明（新订单保存新说明快照）。`booking.windowDays=7`、`reservationMinutes` 与 `timezone` 为当前代码/环境实际生效的只读项。
- **时段与容量**：`slot_capacities`（日 + 履约方式 + 时段）、`sku_daily_capacities`（日 + SKU + 履约方式）、`inventory`（可售库存）共同决定余量；片区 `capacity_reduction` 真实影响同城配送余量。新 SKU 上线后需通过现有后台容量接口配置 `sku_daily_capacities`。
- **报价不占容量**；**创建订单**在同一事务里重新校验资格/联系人/地址/时段/真实容量，插入幂等记录并原子预占（订单行锁 + 资源行锁 `SELECT ... FOR UPDATE` + 条件 `UPDATE` + 唯一约束）。
- **幂等**：下单以 `(customer_id, client_request_id)` 唯一，重复提交返回同一张订单且不重复扣减；不同顾客使用相同 `clientRequestId` 互不影响。支付通知按 `(provider, event_id)` 与渠道交易号双重幂等。
- **订单状态**：`payment_status`、`production_status`、`fulfillment_status` 三个独立字段；顾客只能创建/查看/取消/（开发环境）模拟支付自己的订单，不能设置制作/履约状态。后台流转遵循 `app/modules/orders/state_machine.py` 的合法转换表并记录 `order_events`。
- **支付过期异常路径**：未支付订单超过预占时间即取消并释放资源；若支付成功通知在取消/过期后才到达，不恢复容量、不扣减库存，记录收款并生成待退款单（`refunds`，一支付最多一退款），开发环境可由管理员模拟退款，重复通知/重复退款保持幂等。
- **快照**：订单保存商品名、规格、单价、定制内容、联系人、地址、门店/时段文案、主图 URL、满减/运费与取消说明快照，后续后台改商品/配置不影响历史订单。
- **顾客身份**：`POST /api/v1/auth/guest` 签发 HMAC 签名访客 Bearer 令牌（对应 `customers` 表），订单接口必须携带令牌且只操作本人订单；非本人订单一律返回 404 避免枚举。
- **管理端认证**：独立 `admin_users` 表 + 独立 `admin` 类型令牌；所有后台写接口（含商品、图片、容量、经营设置、订单）均需管理员令牌，顾客令牌/无令牌返回 401。
- **错误结构**：`{ "code", "message", "field", "details" }`，错误码沿用前端业务含义并映射合理 HTTP 状态；数据库异常与堆栈不返回给顾客，日志也不记录 SQL、连接串或令牌。唯一冲突返回 409 `CONFLICT`，图片超限返回 413 `FILE_TOO_LARGE`。
- **模拟支付保护**：仅当 `ENVIRONMENT ∈ {development, test}` 且 `PAYMENT_MODE=mock` 时可用；`production` 下即使误配 `mock` 也会返回 403 `FORBIDDEN`。

完整接口清单、请求响应、状态转换表与错误码见 [`docs/api.md`](docs/api.md)。

## 七、媒体目录与部署注意事项

- 默认上传目录：`/home/Ethan/vegan-bakery-api/uploads`（由 `MEDIA_ROOT` 配置；`uploads/` 已加入 `.gitignore`）。服务重启后文件仍保留在磁盘，访问 `/media/products/<文件名>` 可继续读取。
- 本地开发由 FastAPI 提供只读媒体访问：仅允许 `GET`/`HEAD`，返回正确 `Content-Type`（JPEG/PNG/WebP）、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox` 与 `Cache-Control: public, max-age=31536000, immutable`。
- 上线时 Nginx 可直接只读托管同一路径，无需改动接口返回的相对 URL（当前 Nginx 配置本轮未修改）：
  ```nginx
  location /media/ {
      alias /home/Ethan/vegan-bakery-api/uploads/;
      add_header X-Content-Type-Options nosniff always;
      add_header Content-Security-Policy "default-src 'none'; sandbox" always;
      add_header Cache-Control "public, max-age=31536000, immutable" always;
  }
  ```
- `MEDIA_ROOT` 必须挂载在持久盘上并随数据库一起备份；不要将可写目录暴露为脚本执行目录。订单快照保存的是相对 URL（如 `/media/products/xxx.png`），不要随意更改 `MEDIA_URL_PREFIX`，否则历史订单图片地址会失效。
- 移除商品展示图片不会立即删除磁盘文件（历史订单仍可能引用）；后续如需物理清理，应实现引用检查任务后再删除无引用文件。

## 八、后台新增接口速查（完整说明见 docs/api.md）

| 能力 | 方法与路径 |
| --- | --- |
| 分类管理 | `GET/POST /api/v1/admin/categories`、`PATCH /api/v1/admin/categories/{categoryId}` |
| 商品生命周期 | `GET/POST /api/v1/admin/products`、`PATCH /api/v1/admin/products/{productId}` |
| SKU 管理 | `POST /api/v1/admin/products/{productId}/skus`、`PATCH /api/v1/admin/skus/{skuId}` |
| 定制项整组保存 | `GET/PUT /api/v1/admin/skus/{skuId}/customizations` |
| 商品图片 | `GET/POST /api/v1/admin/products/{productId}/images`、`PUT .../images/order`、`PATCH/DELETE .../images/{imageId}` |
| 门店设置 | `GET/PATCH /api/v1/admin/settings/store` |
| 配送片区 | `GET/POST /api/v1/admin/settings/delivery-regions`、`PATCH .../delivery-regions/{regionId}` |
| 全国快递 | `GET/PATCH /api/v1/admin/settings/express` |
| 自动满减 | `GET /api/v1/admin/settings/promotions`、`PATCH .../promotions/{channel}` |
| 取消说明 | `GET/PATCH /api/v1/admin/settings/cancellation` |
| 公共结算配置 | `GET /api/v1/checkout/options`（无需登录） |

## 九、目录结构

```
app/
  main.py                  FastAPI 入口（统一异常、CORS、访问日志、路由、只读媒体访问）
  worker.py                独立维护任务（expire-orders）
  models.py                汇总全部 ORM 模型
  core/                    配置、时钟/时区、数据库会话、错误、日志、安全
  api/                     依赖（认证、DB 会话）、路由聚合、健康检查
  modules/
    catalog/               分类、商品、SKU、定制项、图片模型与后台管理服务/媒体存储
    inventory_or_capacity/ 时段/产能/库存/日历/区域/运费/优惠/营业设置与后台经营设置服务
    checkout/              报价领域纯规则、表单校验、报价服务、公共结算配置
    orders/                订单模型、创建/查询/取消、预占、过期生命周期、状态机
    payments/              支付/退款模型、模拟支付与支付通知幂等处理
    customers/             顾客与访客身份
    admin/                 管理员认证、后台路由、容量/订单服务
  integrations/            支付、通知、物流适配接口与占位实现
  seed/                    演示种子数据（显式标注演示，仅 dev/test）
alembic/                   迁移脚本
scripts/seed_dev.py        可重复执行的种子命令
uploads/                   本地商品图片持久目录（默认，已 gitignore）
tests/
  unit/                    纯规则单元测试（定制、金额、状态机、安全、配置）
  integration/             真实 MySQL 集成测试（含并发、幂等、过期、权限、商品/定制/图片/经营设置）
docs/api.md                接口与状态说明
```

## 十、测试

```bash
cd /home/Ethan/vegan-bakery-api
/home/Ethan/miniconda3/envs/fastapi-env/bin/python -m pytest
```

- 共 **69** 个测试，全部通过（原有 56 个测试全部保留并通过 + 本轮新增 13 个）。
- 测试只连接 `.env` 中的 `TEST_DATABASE_URL`（`vegan_bakery_test`）；`tests/conftest.py` 与集成 fixture 双重断言库名以 `_test` 结尾并拒绝在非测试库上清理数据。
- 集成测试每个用例前清空测试库并重新写入演示种子（使用独立测试库，不影响 `vegan_bakery` / `bakery_db`）；测试上传图片写入独立 `/tmp` 临时目录，不污染项目 `uploads/`。
- 本轮新增测试覆盖：草稿商品→SKU→定制项→启用→公共可见→下架隐藏；非法 slug/重复 SKU 编码/空 SKU/负价格/错误通道履约/非法定制项事务回滚；新商品 Quote 计价与订单文本/选项/价差/主图快照，改价/改模板/换主图不影响旧订单；真实图片上传与 URL 持久可读、伪造扩展名/SVG/超大文件/路径穿越/未授权/软移除后旧订单图片可访问；`/checkout/options` 与数据库/下单一致，停用片区不可下单；门店/片区/全国快递/满减/取消说明修改后新 Quote/新订单生效且旧订单快照不变，无效参数与权限拒绝；管理端并发重复 SKU 编码与图片主图/排序一致性。

实测验证记录（本轮实际执行）：

- 迁移前备份开发库到 `/home/Ethan/bakery-backups/vegan_bakery_20261227_pre_extension.sql`（包含现有订单数据）。
- 空测试库从零 `alembic upgrade head`（`65304c0b00c3 -> 3b436b8d3449`）成功，`alembic current` 为 `3b436b8d3449 (head)`，`alembic check` 输出 `No new upgrade operations detected.`。
- 开发库 `alembic upgrade head` 成功：迁移前后 `orders=18`、`order_lines=18`、`products=4`、`product_skus=4`、`customization_options=15`、`customization_choices=12`、`delivery_regions=3`、`promotion_rules=2`、`shipping_provinces=31` 数量不变；旧商品 `imageKey` 保持 berry/chocolate/lemon/loaf；旧订单 `order_lines.image_url` 为 NULL；演示门店 `closed_note` 与取消说明设置已回填。
- 使用现有 fastapi-env 在 `127.0.0.1:8010` 临时启动真实 Uvicorn 服务（验证后已停止，仅停止本次启动进程；未重启原有 8000 进程），通过真实 HTTP 请求验证：健康检查、商品列表/详情旧字段、分类、时段、`/checkout/options` 与后台设置一致、管理员登录、18 笔历史订单可读；并创建名称含“后端验收”的临时分类/商品/图片验证上传与上下架，验证后已停用商品与分类、移除图片展示（文件保留），订单总数仍为 18。临时数据：分类 `acceptance-temp`（已停用）、商品 `p-216b8ab48bec` / `backend-acceptance-temp-20261227`（已停用）、SKU `sku-38c4997debe8`、图片 `/media/products/012c5c4821032ac14e4c0ca34b8c25e4.png`。

## 十一、本轮未完成 / 待后续事项

1. **真实支付未接入**：微信支付需要商户号、证书、APIv3 密钥、回调域名等凭据；本轮仅定义 `PaymentAdapter` 接口、`WeChatPayAdapter` 占位与开发/测试模拟支付（`/orders/{order_no}/demo-pay`、`/admin/orders/{order_no}/refund` 均为模拟，不是正式支付实现）。
2. **真实微信登录未接入**：当前为签名访客令牌；`customers.kind` / `wechat_openid` 已预留，接微信登录后沿用同一令牌签发与订单归属逻辑。
3. **短信、地图、骑手、物流接口、对象存储未接入**：`app/integrations/notifications.py`、`shipping.py` 为预留接口；图片为本地上传，未接 OSS；物理图片清理任务留待后续。
4. **管理员会话**：当前为密码登录 + 签名令牌（有效期内无服务端吊销/刷新/限流），上线前应补充强密码策略、登录限流、令牌吊销与审计、角色细分权限。
5. **前端联动（本轮未修改前端）**：
   - 顾客端：将 `config/commerce.ts` 中写死的片区/门店/省份/取消说明改为读取 `GET /api/v1/checkout/options`；商品与购物车/订单图片优先使用新增的 `imageUrl` / `images`，`imageKey` 仅作旧订单兼容回退；结算页 QuoteLine 使用 `imageUrl`。
   - 管理端：在现有商品管理上接入分类、新建商品、SKU 新增/编辑、定制项整组保存、图片上传/主图/排序/移除，以及经营设置分组页面（门店、配送片区、全国快递、自动满减、取消说明）。
6. **部署相关**：未修改 Nginx/systemd/证书，未容器化 FastAPI；已提供独立 `worker` 命令，上线时需配置定时任务（如每分钟运行 `python -m app.worker expire-orders`），并按“媒体目录与部署注意事项”挂载持久 `MEDIA_ROOT` 与配置 `/media/` 静态托管。
7. **其他**：未初始化 Git 提交；`bakery-db` 与既有 `bakery_db` 未改动。
