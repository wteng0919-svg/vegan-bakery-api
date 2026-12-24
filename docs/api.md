# 接口说明（`/api/v1`）

- 所有对外 JSON 字段为 camelCase（如 `skuId`、`priceCents`、`paymentStatus`、`fulfillmentInfo`、`clientRequestId`）。
- 所有金额为整数「分」；所有时间为带 `Z` 的 UTC ISO 时间戳；业务日期（时段、发货日）按 `TIMEZONE`（默认 `Asia/Shanghai`）。
- Swagger：`/docs`；OpenAPI：`/openapi.json`。

## 统一错误结构

```json
{
  "code": "SLOT_UNAVAILABLE",
  "message": "所选时段已约满，请选择其他时段",
  "field": "slot",
  "details": {}
}
```

| code | HTTP | 说明 |
| --- | --- | --- |
| `NOT_FOUND` | 404 | 商品/订单/接口不存在（含他人订单，避免枚举） |
| `VALIDATION_ERROR` | 422 | 请求参数/表单校验失败，`field` 对齐前端表单字段（`contactName`、`contactPhone`、`localDetail`、`province`、`city`、`district`、`expressDetail`、`agreement`、`slot` 等） |
| `CART_EMPTY` | 422 | 购物袋为空 |
| `FULFILLMENT_INVALID` | 422 | 通道与履约方式不匹配 |
| `ITEM_UNAVAILABLE` | 409 | 商品/SKU 已下架、库存未配置；创建时库存不足 |
| `ITEM_CHANNEL_MISMATCH` | 422 | 商品不属于当前销售通道 |
| `ITEM_FULFILLMENT_MISMATCH` | 422 | SKU 不支持所选履约方式 |
| `QUANTITY_LIMIT` | 422 | 数量非法或超过每单限购 |
| `CUSTOMIZATION_INVALID` | 422 | 定制项必填/字数/选项非法 |
| `REGION_REQUIRED` / `REGION_INVALID` | 422 | 同城配送片区缺失/无效 |
| `SLOT_REQUIRED` / `SLOT_INVALID` | 422 | 时段未选择/已失效（不在可预约窗口或未知格式） |
| `SLOT_UNAVAILABLE` | 409 | 时段已满/过期/关闭或余量不足 |
| `ORDER_CANCELLED` | 409 | 订单已取消，不能支付/重复取消 |
| `CANNOT_CANCEL` | 409 | 已支付订单不支持在线取消 |
| `ALREADY_PAID` | 409 | 当前支付状态不支持模拟支付 |
| `UNAUTHORIZED` | 401 | 缺少/无效/过期的 Bearer 令牌 |
| `FORBIDDEN` | 403 | 无权限；生产环境下模拟支付不可用 |
| `INVALID_TRANSITION` | 409 | 后台非法订单状态流转 |
| `METHOD_NOT_ALLOWED` | 405 | HTTP 方法不支持 |
| `INTERNAL_ERROR` | 500 | 内部/数据库异常（不返回 SQL、堆栈、连接串等细节） |

## 认证

- 顾客：`POST /api/v1/auth/guest` → 返回 `{ customerId, token, tokenType: "Bearer", expiresAt }`；之后 `Authorization: Bearer <token>`。顾客只能访问自己的订单。
- 管理员：独立 `admin_users` 表，`POST /api/v1/admin/auth/login` → 返回管理员类型令牌；后台接口不接受顾客令牌。

## 公共接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health/live` | 进程存活（不访问数据库） |
| GET | `/api/v1/health` | 健康检查，包含 `database.connected`；数据库不可用时返回 503 `status: degraded` |
| GET | `/api/v1/products?channel=local\|express&category=all\|cake\|dessert\|bakery` | 当前通道已上架且可售商品；SKU 已按通道履约方式过滤 |
| GET | `/api/v1/products/{slug}` | 商品详情；不存在/下架返回 404 `NOT_FOUND`（`field: slug`） |
| GET | `/api/v1/categories` | 商品分类 |
| GET | `/api/v1/availability/slots?fulfillment=...&skuIds=...&from=YYYY-MM-DD&to=YYYY-MM-DD&regionId=...` | 真实可预约时段：`id/date/start/end/label/capacity/remaining/status/reason`；`status ∈ open/full/closed/expired`。`skuIds` 支持重复参数或逗号分隔；默认未来 7 天，单次区间最多 31 天 |
| POST | `/api/v1/checkout/quote` | 结算试算（不占容量、不建单）。请求体为 `CheckoutDraft`（`channel/fulfillment/items[{skuId,quantity,customizations}]/slotId/regionId/contact/address/agreementAccepted`），返回 `Quote`（`lines/itemCount/itemsSubtotalCents/customizationTotalCents/shippingFeeCents/shippingLabel/discountCents/discountLabel/promotionProgress/totalCents/eligible/issues/computedAt`）。请求中额外的金额、状态字段一律忽略 |

## 顾客订单接口（需顾客令牌）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/orders` | 创建订单（201）。服务端重新校验全部资格/联系人/地址/时段/容量并按数据库价格重算金额；同一 `(顾客, clientRequestId)` 重复提交返回同一订单且不重复预占；不同顾客相同 `clientRequestId` 互不影响 |
| GET | `/api/v1/orders` | 仅返回当前顾客自己的订单（按创建时间倒序）；未认证返回 401，**不存在公开的全量订单接口** |
| GET | `/api/v1/orders/{orderNo}` | 本人订单详情；非本人返回 404 |
| POST | `/api/v1/orders/{orderNo}/cancel` | 取消本人待支付订单并释放预占；重复取消返回 409 `ORDER_CANCELLED` 且不重复释放；已支付返回 409 `CANNOT_CANCEL` |
| POST | `/api/v1/orders/{orderNo}/demo-pay` | **仅开发/测试环境**模拟支付（需 `ENVIRONMENT ∈ {development,test}` 且 `PAYMENT_MODE=mock`）。成功：`paymentStatus=paid`、`paidAt` 写入、预占转正式占用、`productionStatus` 仍为 `pending`；重复调用幂等返回同一订单；已取消/已过期返回 `ORDER_CANCELLED`；`production` 环境返回 403 `FORBIDDEN` |
| GET | `/api/v1/auth/me` | 当前顾客身份 |

### 订单对象关键结构

```jsonc
{
  "orderNo": "XNWB-261223-XXXXXXXXXX",       // 随机不可猜测，不作为授权凭证
  "channel": "local",
  "fulfillment": "pickup",
  "paymentStatus": "unpaid",                  // unpaid | paid | refunding | refunded
  "productionStatus": "pending",              // pending | in_progress | ready | cancelled | not_applicable
  "fulfillmentStatus": "unfulfilled",         // unfulfilled | ready_for_pickup | out_for_delivery | shipped | completed | cancelled
  "items": [ { "skuId", "productSlug", "productName", "skuLabel", "imageKey", "quantity",
               "basePriceCents", "unitPriceCents", "lineTotalCents",
               "customizations": [{ "optionId", "label", "value", "displayValue", "priceDeltaCents" }],
               "customSummary": [] } ],
  "amounts": { "itemsSubtotalCents", "customizationTotalCents", "shippingFeeCents",
               "shippingLabel", "discountCents", "discountLabel", "totalCents" },
  "contact": { "name", "phone" },
  "fulfillmentInfo": { "channel", "fulfillment", "label", "slotId", "date", "dateLabel", "timeLabel",
                       "regionId?", "regionName?", "storeName?", "storeAddress?",
                       "addressText?", "shipNote?" },
  "cancelPolicy": "…",
  "createdAt": "2026-…Z",
  "updatedAt": "2026-…Z",
  "paidAt": "…Z",                              // 可选
  "cancelledAt": "…Z",                         // 可选
  "clientRequestId": "…",                      // 可选
  "reservationExpiresAt": "…Z",                // 未支付预占到期时间
  "cancelReason": "customer|expired",          // 可选
  "trackingCompany": "…", "trackingNo": "…"    // 发货后可选
}
```

## 管理后台接口（需管理员令牌）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/admin/auth/login` | 管理员登录（独立于顾客认证） |
| GET | `/api/v1/admin/me` | 当前管理员 |
| GET | `/api/v1/admin/products` | 后台商品列表（含下架商品/SKU 及 `isActive`） |
| PATCH | `/api/v1/admin/products/{productId}` | 修改名称/文案/上下架/销售通道等 |
| PATCH | `/api/v1/admin/skus/{skuId}` | 修改价格/限购/上下架/履约方式/库存管理标记 |
| PUT | `/api/v1/admin/capacities/slots` | 按日期区间批量设置时段容量/关闭状态（不能低于已预占+已确认） |
| GET | `/api/v1/admin/capacities/slots?dateFrom=&dateTo=&fulfillment=` | 查看时段容量 |
| PUT | `/api/v1/admin/capacities/sku-daily` | 按日期区间批量设置某 SKU 日产能 |
| GET | `/api/v1/admin/capacities/sku-daily?dateFrom=&dateTo=&skuId=` | 查看 SKU 日产能 |
| PUT | `/api/v1/admin/inventory/{skuId}` | 设置可售库存（不能低于已预占+已售出） |
| GET | `/api/v1/admin/inventory/{skuId}` | 查看库存 |
| GET | `/api/v1/admin/orders` | 后台订单列表（可按 `channel/fulfillment/paymentStatus/productionStatus/fulfillmentStatus` 过滤，`limit/offset` 分页，含 `events`） |
| GET | `/api/v1/admin/orders/{orderNo}` | 后台订单详情（含事件时间线） |
| POST | `/api/v1/admin/orders/{orderNo}/transition` | 推进制作/履约状态，请求体 `{ field: "productionStatus"\|"fulfillmentStatus", to, trackingCompany?, trackingNo?, note? }` |
| POST | `/api/v1/admin/orders/{orderNo}/refund` | **仅开发/测试环境**处理待退款单（模拟退款，重复调用幂等）；production 下返回 403 |

### 合法状态转换表

- 制作状态（`productionStatus`，要求订单已支付且未取消）：
  - `pending → in_progress | ready | not_applicable`
  - `in_progress → ready`
  - `ready` / `not_applicable` / `cancelled` 为终态（后台不可再流转）
- 履约状态（`fulfillmentStatus`，按履约方式）：
  - `pickup`: `unfulfilled → ready_for_pickup → completed`
  - `local_delivery`: `unfulfilled → out_for_delivery → completed`
  - `express`: `unfulfilled → shipped → completed`；转 `shipped` 时必须提供或已有 `trackingNo`
- 未支付订单不能进入制作/履约流转（`INVALID_TRANSITION`）。
- 支付状态不通过后台流转接口直接设置：由支付结果处理（`unpaid → paid`）或超时后到账异常路径（`unpaid → refunding → refunded`）驱动。

## 支付与退款（本轮为适配接口 + 开发模拟）

- 适配接口：`app/integrations/payments.py` 定义 `PaymentAdapter`（创建支付、解析/验签通知、退款）、`MockPaymentAdapter`、`WeChatPayAdapter`（占位，缺少凭据）。
- 支付成功处理 `handle_payment_success(provider, event_id, order_no, amount_cents, provider_transaction_id)`：
  - 按 `(provider, event_id)` 与 `(provider, provider_transaction_id)` 双重幂等，不会重复推进状态、重复确认容量/库存或重复退款；
  - 正常未过期订单：写入 `payments`（succeeded），预占转正式占用，`paymentStatus=paid`，写事件；
  - 订单已取消或预占已过期后到账：不改回容量/库存，写入 `payments`（refund_pending）与唯一 `refunds`（pending），订单 `paymentStatus=refunding`，写 `payment_after_close` 事件；重复到达不产生第二笔退款；
  - 开发/测试环境 `complete_mock_refund` / 管理端退款接口将退款置为成功、订单 `paymentStatus=refunded`，重复调用返回 `already_refunded`。
- 生产环境 `ENVIRONMENT=production` 时所有模拟支付/模拟退款入口不可用（403）。

## 过期预占

- 未支付订单 `reservation_expires_at = 下单时间 + ORDER_RESERVATION_MINUTES`（默认 15 分钟）。
- 读取时段余量时会加回已过期但尚未被 worker 释放的 held 占用（即已过期占用不被视为占用）。
- 创建订单事务内会懒清理目标资源上的过期预占；`python -m app.worker expire-orders` 批量清理全部超时未支付订单并写入 `order_expired` 事件，重复执行幂等。
