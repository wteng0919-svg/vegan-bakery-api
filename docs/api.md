# 接口说明（`/api/v1`）

- 所有对外 JSON 字段为 camelCase（如 `skuId`、`priceCents`、`paymentStatus`、`fulfillmentInfo`、`clientRequestId`、`imageUrl`、`closedNote`）。
- 所有金额为整数「分」；所有时间为带 `Z` 的 UTC ISO 时间戳；业务日期（时段、发货日）按 `TIMEZONE`（默认 `Asia/Shanghai`）。
- Swagger：`/docs`；OpenAPI：`/openapi.json`。
- 媒体图片对外路径：`/media/products/<随机文件名>`（不在 `/api/v1` 下，无需登录；详见“商品图片与媒体访问”）。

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
| `NOT_FOUND` | 404 | 商品/订单/后台资源/图片不存在（含他人订单，避免枚举） |
| `VALIDATION_ERROR` | 422 | 请求参数/表单校验失败，`field` 对齐前端表单字段或后台字段（如 `slug`、`code`、`fulfillments`、`channels`、`feeCents`、`provinces`、`discountCents`、`file` 等） |
| `CONFLICT` | 409 | 唯一约束冲突（重复商品 slug、重复 SKU 编码、重复分类/片区 id 等）或并发冲突 |
| `FILE_TOO_LARGE` | 413 | 上传图片超过 `MEDIA_MAX_UPLOAD_BYTES`（默认 5MB），`field: file` |
| `CART_EMPTY` | 422 | 购物袋为空 |
| `FULFILLMENT_INVALID` | 422 | 通道与履约方式不匹配 |
| `ITEM_UNAVAILABLE` | 409 | 商品/SKU 已下架、库存未配置；创建时库存不足 |
| `ITEM_CHANNEL_MISMATCH` | 422 | 商品不属于当前销售通道 |
| `ITEM_FULFILLMENT_MISMATCH` | 422 | SKU 不支持所选履约方式 |
| `QUANTITY_LIMIT` | 422 | 数量非法或超过每单限购 |
| `CUSTOMIZATION_INVALID` | 422 | 定制项必填/字数/选项非法 |
| `REGION_REQUIRED` / `REGION_INVALID` | 422 | 同城配送片区缺失/无效或已停用 |
| `SLOT_REQUIRED` / `SLOT_INVALID` | 422 | 时段未选择/已失效（不在可预约窗口或未知格式） |
| `SLOT_UNAVAILABLE` | 409 | 时段已满/过期/关闭或余量不足 |
| `ORDER_CANCELLED` | 409 | 订单已取消，不能支付/重复取消 |
| `CANNOT_CANCEL` | 409 | 已支付订单不支持在线取消 |
| `ALREADY_PAID` | 409 | 当前支付状态不支持模拟支付 |
| `UNAUTHORIZED` | 401 | 缺少/无效/过期的 Bearer 令牌；顾客令牌调用后台接口同样 401 |
| `FORBIDDEN` | 403 | 无权限；生产环境下模拟支付不可用 |
| `INVALID_TRANSITION` | 409 | 后台非法订单状态流转 |
| `METHOD_NOT_ALLOWED` | 405 | HTTP 方法不支持 |
| `INTERNAL_ERROR` | 500 | 内部/数据库异常（不返回 SQL、堆栈、连接串等细节） |

## 认证

- 顾客：`POST /api/v1/auth/guest` → 返回 `{ customerId, token, tokenType: "Bearer", expiresAt }`；之后 `Authorization: Bearer <token>`。顾客只能访问自己的订单。
- 管理员：独立 `admin_users` 表，`POST /api/v1/admin/auth/login` → 返回管理员类型令牌；所有 `/api/v1/admin/**` 接口（含图片上传与经营设置）都不接受顾客令牌/无令牌，返回 401 `UNAUTHORIZED`。

## 公共接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health/live` | 进程存活（不访问数据库） |
| GET | `/api/v1/health` | 健康检查，包含 `database.connected`；数据库不可用时返回 503 `status: degraded` |
| GET | `/api/v1/products?channel=local\|express&category=all\|<categoryId>` | 当前通道已上架且存在可售 SKU 的商品；SKU 已按通道履约方式过滤；下架商品、停用分类、下架 SKU 不返回。`category` 除 `all` 外接受当前启用分类 id（种子为 `cake`/`dessert`/`bakery`，也支持后台新建分类）；未知/停用分类返回 422 `VALIDATION_ERROR` |
| GET | `/api/v1/products/{slug}` | 商品详情；不存在、下架、分类停用或没有可售 SKU 返回 404 `NOT_FOUND`（`field: slug`） |
| GET | `/api/v1/categories` | 启用分类列表：`[{ value, label, description }]`，按 `sortOrder`/id 排序；停用分类不返回 |
| GET | `/api/v1/availability/slots?fulfillment=...&skuIds=...&from=YYYY-MM-DD&to=YYYY-MM-DD&regionId=...` | 真实可预约时段：`id/date/start/end/label/capacity/remaining/status/reason`；`status ∈ open/full/closed/expired`。`skuIds` 支持重复参数或逗号分隔；默认未来 7 天，单次区间最多 31 天 |
| GET | `/api/v1/checkout/options` | 公共结算配置（无需登录）：门店、启用配送片区、全国快递、启用满减、预约窗口/预占时长/时区、取消说明；与 Quote/下单使用同一份数据库/环境配置。详见下文 |
| POST | `/api/v1/checkout/quote` | 结算试算（不占容量、不建单）。请求体为 `CheckoutDraft`（`channel/fulfillment/items[{skuId,quantity,customizations}]/slotId/regionId/contact/address/agreementAccepted`），返回 `Quote`。请求中额外的金额、状态字段一律忽略 |

### 商品对象（公共端）

```jsonc
{
  "id": "p-berry",                         // 或后台生成的 p-xxxxxxxxxxxx
  "slug": "berry-good-times",              // 唯一、稳定、创建后不可修改
  "name": "莓好时光",
  "category": "cake",                      // 分类 id（保持旧字段兼容）
  "categoryName": "鲜作蛋糕",               // 新增：分类名称
  "tagline": "…",
  "description": "…",
  "story": "…",
  "ingredients": ["…"],
  "allergens": ["…"],
  "storage": "…",
  "shelfLife": "…",
  "leadTimeDays": 2,
  "badge": "人气生日款",
  "channels": ["local"],
  "imageKey": "berry",                     // 保留旧字段；旧四款保持原值，新商品可为 ""
  "imageUrl": "/media/products/a1b2….png",  // 新增可选：当前主图 URL（无图时省略）
  "images": [                              // 新增：启用展示图片，按 sortOrder/id 确定排序
    { "id": 1, "url": "/media/products/a1b2….png", "altText": "…", "sortOrder": 1, "isPrimary": true }
  ],
  "highlights": ["…"],
  "demoNote": "…",
  "skus": [
    {
      "id": "berry-6in",
      "code": "SY-BERRY-6",
      "specLabel": "6 英寸 · 约 4–6 人分享",
      "priceCents": 23800,
      "imageKey": "berry",
      "imageUrl": "/media/products/a1b2….png", // 新增可选：商品主图 URL
      "fulfillments": ["pickup", "local_delivery"],
      "maxPerOrder": 2,
      "customizations": [
        {
          "id": "plaque",
          "type": "text",                  // 仅支持 text | choice
          "label": "生日牌文字",
          "group": "cake",                 // cake | gift | service | note
          "helpText": "…",
          "required": false,
          "maxLength": 12,
          "placeholder": "…",
          "defaultValue": "",
          "choices": [                     // choice 类型才有；text 不返回该字段
            { "value": "classic", "label": "原色细蜡烛 · 6 支", "priceDeltaCents": 0, "hint": null }
          ]
        }
      ]
      // 公共接口不返回 isActive/trackInventory/sortOrder 等后台字段
    }
  ]
  // 公共接口也不返回 isActive
}
```

- 旧字段 `imageKey`、`category`、`skus[].imageKey`、`skus[].customizations` 全部保留，现有顾客端可继续读取。
- 新商品未上传图片时 `imageUrl` 省略、`images` 为 `[]`、`imageKey` 为 `""`。

### 结算 QuoteLine（新增 `imageUrl`）

`POST /api/v1/checkout/quote` 返回的 `lines[]` 在原有字段基础上新增可选 `imageUrl`（当前商品主图 URL，无图为 `null`）：

```jsonc
{
  "skuId": "…",
  "productSlug": "…",
  "productName": "…",
  "skuLabel": "…",
  "imageKey": "berry",                    // 旧字段保留
  "imageUrl": "/media/products/a1b2….png", // 新增；用于结算页展示
  "quantity": 1,
  "basePriceCents": 23800,
  "unitPriceCents": 24100,
  "lineTotalCents": 24100,
  "customizations": [{ "optionId", "label", "value", "displayValue", "priceDeltaCents" }],
  "customSummary": ["…"]
}
```

### 公共结算配置 `GET /api/v1/checkout/options`

无需登录。金额全部为整数分；不返回管理员备注、数据库主键、成本或内部字段（配送片区 `capacityReduction` 不返回）。

```jsonc
{
  "store": {
    "id": "xian-demo-store",
    "name": "素屿·暖焙 西安演示店",
    "address": "西安市 · 演示街区 1 号（虚构地址，非真实门店）",
    "hours": "10:00–19:00（演示）",
    "phone": "029-0000 0000（演示占位）",
    "closedNote": "每周一店休（演示）"
  },
  "deliveryRegions": [
    {
      "id": "near", "name": "演示片区 · 近程", "shortName": "近程演示片区",
      "description": "…", "feeCents": 600, "sortOrder": 1
    }
  ],
  "express": {
    "shippingFeeCents": 1200,
    "shippingLabel": "全国快递模拟运费",
    "shipNote": "所选日期为预计发货日，不是到达日期；不承诺固定到达时间（演示）。",
    "provinces": ["北京市", "…", "新疆维吾尔自治区"]
  },
  "promotions": [
    { "channel": "local", "label": "西安鲜作满 ¥268 减 ¥20", "thresholdCents": 26800, "discountCents": 2000 },
    { "channel": "express", "label": "全国寄送满 ¥120 减 ¥10", "thresholdCents": 12000, "discountCents": 1000 }
  ],
  "booking": { "windowDays": 7, "reservationMinutes": 15, "timezone": "Asia/Shanghai" },
  "cancellation": { "short": "…", "full": "…" }
}
```

数据来源与一致性：

- `store`：当前启用的默认门店（与下单快照取同一门店 `ORDER BY id LIMIT 1`）；`closedNote` 来自 `stores.closed_note`。
- `deliveryRegions`：`delivery_regions` 中 `is_active=1` 的片区，按 `sort_order, id` 排序；停用片区不返回，且 Quote 返回 `REGION_INVALID`、新订单不可使用。
- `express`：`fulfillment_methods` 的 `express` 行（`shipping_fee_cents/shipping_label/ship_note`）+ `shipping_provinces` 中启用省份按 `sort_order, id` 排序；下单省份校验读取同一启用集合。
- `promotions`：`promotion_rules` 中启用的规则（每通道最多一条），本地在前、快递在后；停用规则不返回且新 Quote 不再优惠。
- `booking`：**只读项**，来自当前运行配置/常量，后台不提供修改：`windowDays=7`（时段查询与报价默认窗口）、`reservationMinutes=ORDER_RESERVATION_MINUTES`（实际订单预占时长）、`timezone=TIMEZONE`（业务日期时区）。
- `cancellation`：`app_settings` 的 `cancel_policy_short` / `cancel_policy_full`；新订单把 `full` 保存到 `orders.cancel_policy` 快照，旧订单不变。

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
  "items": [
    {
      "skuId": "…", "productSlug": "…", "productName": "…", "skuLabel": "…",
      "imageKey": "berry",                    // 旧字段保留
      "imageUrl": "/media/products/a1b2….png", // 新增可选：下单时主图 URL 快照（旧订单无此字段/NULL，按 imageKey 展示）
      "quantity": 1,
      "basePriceCents": 23800, "unitPriceCents": 24100, "lineTotalCents": 24100,
      "customizations": [{ "optionId", "label", "value", "displayValue", "priceDeltaCents" }],
      "customSummary": []
    }
  ],
  "amounts": { "itemsSubtotalCents", "customizationTotalCents", "shippingFeeCents",
               "shippingLabel", "discountCents", "discountLabel", "totalCents" },
  "contact": { "name", "phone" },
  "fulfillmentInfo": { "channel", "fulfillment", "label", "slotId", "date", "dateLabel", "timeLabel",
                       "regionId?", "regionName?", "storeName?", "storeAddress?",
                       "addressText?", "shipNote?" },
  "cancelPolicy": "…",                        // 下单时取消说明全文快照
  "createdAt": "2026-…Z",
  "updatedAt": "2026-…Z",
  "paidAt": "…Z",                             // 可选
  "cancelledAt": "…Z",                        // 可选
  "clientRequestId": "…",                     // 可选
  "reservationExpiresAt": "…Z",               // 未支付预占到期时间
  "cancelReason": "customer|expired",         // 可选
  "shippedAt": "…Z", "completedAt": "…Z",     // 可选
  "trackingCompany": "…", "trackingNo": "…"   // 发货后可选
}
```

- 订单保存商品名、规格、单价、定制内容、`imageKey`/`imageUrl`、联系人、地址、门店/时段文案、金额、运费/满减与取消说明快照；后续修改商品、定制模板、图片、门店/片区/快递/满减/取消说明不影响历史订单。
- 旧订单 `imageUrl` 为空时继续用 `imageKey` 展示；移除商品展示图片不会物理删除文件，因此旧订单的图片 URL 仍可访问。

## 管理后台接口（需管理员令牌）

### 认证与商品生命周期

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/admin/auth/login` | 管理员登录（独立于顾客认证） |
| GET | `/api/v1/admin/me` | 当前管理员 |
| GET | `/api/v1/admin/categories` | 后台分类列表（含停用分类），返回 `id/name/description/sortOrder/isActive/productCount`，按 `sortOrder,id` 排序 |
| POST | `/api/v1/admin/categories` | 新建分类（201）。请求体 `{ id?, name, description?, sortOrder?, isActive? }`；`id` 不填自动生成 `cat-xxxxxxxx`，格式 `^[a-z0-9][a-z0-9_-]{0,31}$`；重复 id 返回 409 `CONFLICT` |
| PATCH | `/api/v1/admin/categories/{categoryId}` | 修改分类 `name/description/sortOrder/isActive`（只更新传入字段）；不支持删除/修改 id；停用后公共分类、商品列表/详情隐藏该分类商品，后台与历史数据保留 |
| GET | `/api/v1/admin/products` | 后台商品列表（含下架商品/下架 SKU），在公共字段基础上返回 `categoryName/categoryIsActive/sortOrder/isActive`、`images[]`（含 `contentType/width/height/sizeBytes`）、各 SKU 的 `isActive/trackInventory/sortOrder/imageUrl` 与完整定制项定义 |
| POST | `/api/v1/admin/products` | 新建商品（201），**默认保存为下架草稿**（忽略/不接受直接上架，需后续 PATCH 启用），见下方请求体 |
| PATCH | `/api/v1/admin/products/{productId}` | 修改商品非 SKU 内容，只更新传入字段：`name/tagline/description/story/ingredients/allergens/storage/shelfLife/leadTimeDays/badge/highlights/categoryId/sortOrder/channels/isActive/demoNote`。传 `slug` 会被 422 拒绝（slug 创建后不可修改）。`channels` 变更会使现有启用 SKU 不兼容时返回 422；`isActive: true` 要求所属分类启用且至少有一个启用 SKU、履约方式与销售通道兼容。传 `badge: null` 可清空徽标 |
| POST | `/api/v1/admin/products/{productId}/skus` | 新增 SKU（201，返回更新后的完整后台商品），见下方请求体 |
| PATCH | `/api/v1/admin/skus/{skuId}` | 修改 SKU：`code/specLabel/priceCents/maxPerOrder/fulfillments/isActive/trackInventory/sortOrder/stockQuantity`（只更新传入字段，返回所属完整后台商品） |
| GET | `/api/v1/admin/skus/{skuId}/customizations` | 读取 SKU 当前启用的有序定制项定义（结构与公共端一致） |
| PUT | `/api/v1/admin/skus/{skuId}/customizations` | 整组校验并保存完整有序定制项列表，见下文 |

#### 新建商品 `POST /api/v1/admin/products`

```jsonc
{
  "name": "季节限定烘焙",                  // 必填 1..128
  "slug": "seasonal-cake",                // 可选；^[a-z0-9]+(?:-[a-z0-9]+)*$；不填自动生成 product-<8位随机>
  "categoryId": "cake",                   // 必填（也接受别名 category），分类必须存在
  "tagline": "…", "description": "…",     // description 必填 1..10000
  "story": "…",
  "ingredients": ["…"], "allergens": ["…"], "highlights": ["…"], // 字符串数组（每项非空）
  "storage": "…", "shelfLife": "…",
  "leadTimeDays": 2,                      // 0..30
  "badge": "新品",                        // 可选，null/空清除
  "channels": ["local"],                  // 必填非空且不重复：local / express
  "sortOrder": 10,
  "demoNote": null,
  "skus": [                               // 可选 0..20 个初始 SKU；草稿允许暂时没有 SKU
    {
      "specLabel": "6 英寸",              // 必填 1..128
      "code": "SY-SEASON-6",              // 必填唯一，^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$
      "priceCents": 8800,                 // 必填非负整数分
      "maxPerOrder": 2,                   // 1..99，默认 1
      "fulfillments": ["pickup", "local_delivery"], // 必填非空，需与 channels 兼容
      "isActive": true,                   // 默认 true
      "trackInventory": false,            // 默认 false
      "initialStock": 0,                  // 非负整数；仅 trackInventory=true 时可 >0；同事务创建 inventory 记录
      "sortOrder": 1                      // 可选，默认顺序追加
    }
  ]
}
```

- 新商品 `imageKey` 为空字符串 `""`，不强制造旧枚举；图片通过图片上传接口维护。
- 响应为完整后台商品对象（包含 `isActive:false`、生成的 `id`、`slug`、SKU 与定制项）。

#### SKU 新增与编辑

`POST /api/v1/admin/products/{productId}/skus` 请求体字段同上方初始 SKU（`specLabel/code/priceCents/maxPerOrder/fulfillments/isActive/trackInventory/initialStock/sortOrder`）；`id` 自动生成 `sku-<随机>`。若 `trackInventory=true`，同一事务创建 `inventory(sku_id, stock_quantity=initialStock, reserved=0, sold=0)`；事务失败不会留下 SKU 或库存记录。

`PATCH /api/v1/admin/skus/{skuId}`：

- `code` 更新时保持全局唯一，冲突返回 409 `CONFLICT`（`field: code`）。
- `fulfillments` 非空且不与商品销售通道兼容时返回 422（如 local 商品仅允许 `pickup`/`local_delivery`，express 商品仅允许 `express`）。
- `trackInventory` 从 false 切到 true 时若无库存记录会以 `stockQuantity`（未传则 0）创建；`stockQuantity` 非负且不能小于 `reserved + sold`；未启用库存管理时传 `stockQuantity` 返回 422。
- 允许通过 `isActive:false` 停用 SKU（即使它是商品唯一 SKU；此时公共目录不再返回该商品，但后台仍可见，符合旧行为）；无法通过接口制造 SKU 履约方式与商品销售通道不兼容的状态。

**事务与约束**：分类/商品/SKU 新建与编辑均在数据库事务内完成，校验失败不留下半成品；分类、商品、SKU 均不提供物理删除，历史订单外键快照不受影响。并发重复 slug/SKU 编码会由唯一约束与冲突映射保证只成功一条。

#### 定制项 `PUT /api/v1/admin/skus/{skuId}/customizations`

请求体是该 SKU 的**完整有序定制项数组**（第二个元素排在第二个，以此类推；传空数组表示停用全部定制项）：

```jsonc
[
  {
    "id": "plaque",                       // 必填，SKU 内唯一，^[a-z][a-z0-9_-]{0,63}$
    "type": "text",                       // 仅 "text" | "choice"
    "label": "生日牌文字",                 // 1..128
    "group": "cake",                      // 仅 "cake" | "gift" | "service" | "note"
    "helpText": "最多 12 个字",            // 可选 <=255
    "required": false,
    "maxLength": 12,                      // text 可选 1..255；choice 不允许
    "placeholder": "例如：小满 生日快乐",   // text 可选 <=255；choice 不允许
    "defaultValue": "",                   // text 长度受 maxLength 限制；choice 必须是某个合法 value
    "choices": [                          // 仅 choice 类型必填（1..50）；text 不允许非空 choices
      { "value": "classic", "label": "原色细蜡烛 · 6 支", "priceDeltaCents": 0, "hint": null }
    ]
  }
]
```

校验规则与行为：

- 同一 SKU 下 option `id` 唯一；同一 choice 选项下 `value` 唯一（`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`）；label 非空；单个 SKU 最多 20 个定制项。
- `type` / `group` / `id` / `value` 使用枚举或正则与长度约束，`extra="forbid"` 拒绝未知字段/任意对象/超长文本。
- `priceDeltaCents` 为非负整数分（上限 1,000,000）；choice 的 `defaultValue` 必须是其某个 `value`。
- text 的 `defaultValue` 长度不能超过 `maxLength`；`required` 语义与顾客端一致（文本必填/字数上限、选项合法性与价差由 Quote/下单继续校验）。
- 已存在的同 `id` 定制项原位更新（保留行/对外 id）；被移除的模板项软停用（`is_active=false`），不物理删除；随后重新加回同 id 会复用并恢复。
- 历史订单保存的是下单时快照（`order_line_customizations` / `custom_summary`），修改模板不会改变旧订单；Quote/新订单立即使用新模板。

### 商品图片与媒体访问

所有写操作要求管理员令牌；无令牌/顾客令牌返回 401 `UNAUTHORIZED`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/admin/products/{productId}/images` | 当前展示图片列表（按 `sortOrder,id` 确定排序）：`[{ id, url, altText, sortOrder, isPrimary, contentType, width, height, sizeBytes }]` |
| POST | `/api/v1/admin/products/{productId}/images` | 上传图片（201，`multipart/form-data`）。字段：`file` 必填；`altText` 可选（<=255）；`isPrimary` 可选布尔。首张图片自动成为主图；显式 `isPrimary=true` 会切换主图（原主图置为非主图）。每个商品任何时刻最多一张主图 |
| PUT | `/api/v1/admin/products/{productId}/images/order` | 整组重排：请求体 `{ "imageIds": [3, 1, 2] }`，必须且只能包含当前全部展示图片、不重复；成功后 `sortOrder` 归一化为 1..n，返回最新列表 |
| PATCH | `/api/v1/admin/products/{productId}/images/{imageId}` | 修改 `altText` / `sortOrder` / `isPrimary`（只更新传入字段）。将当前主图设为 `false` 时会按 `sortOrder,id` 自动提升下一张展示图为主图；仅剩一张图片时取消主图返回 422 |
| DELETE | `/api/v1/admin/products/{productId}/images/{imageId}` | 从商品展示移除（返回更新后的后台商品对象）。只置 `is_active=false` 且不删除磁盘文件；若移除的是主图会自动选出新主图；历史订单图片 URL 仍可访问 |

上传校验与处理：

- 支持 JPEG/JPG、PNG、WebP；使用 Pillow 按**真实内容**识别（不信任客户端 `Content-Type` 和文件名）。SVG、HTML、脚本、未知二进制、内容与扩展名不一致、扩展名不受支持的伪装文件均返回 422 `VALIDATION_ERROR`（`field: file`）。
- 文件名包含路径分隔符、`..`、以 `.` 开头等路径穿越风险时返回 422；磁盘文件从不使用原始文件名，而是 `products/<32位随机hex>.<jpg|png|webp>`。
- 单文件上限 `MEDIA_MAX_UPLOAD_BYTES`（默认 5MB），超限返回 413 `FILE_TOO_LARGE`（`field: file`）；按上限分块读取，不信任 `Content-Length`。
- 纠正 EXIF 方向；最长边缩放至不超过 1600px；重编码为网页友好版本（JPEG quality 85 渐进式、PNG 优化、WebP quality 85）；校验最大像素/边长避免解压炸弹。
- 数据库 `product_images` 只保存相对 `MEDIA_ROOT` 的路径 `products/<file>` 与元数据（`alt_text/sort_order/is_primary/is_active/content_type/width/height/size_bytes`），不保存绝对磁盘路径、原始文件名或密钥。
- 文件实际保存位置：`MEDIA_ROOT/products/`，默认 `/home/Ethan/vegan-bakery-api/uploads/products/`；服务重启后仍可读取。
- 对外 URL 稳定为 `{MEDIA_URL_PREFIX}/products/<文件名>`，默认 `/media/products/<文件名>`；商品 `imageUrl`、`images[].url`、QuoteLine/OrderLine `imageUrl` 均使用该相对路径，不包含主机名或 Windows 路径。

媒体只读访问：

- 本地开发由 FastAPI 提供 `GET/HEAD {MEDIA_URL_PREFIX}/{file_path}`（默认 `/media/products/<文件名>`），无需登录；只允许匹配 `products/<安全文件名>.(jpg|jpeg|png|webp)` 且解析后必须位于 `MEDIA_ROOT` 内，路径穿越/不存在返回 404 `NOT_FOUND`。
- 响应头：正确 `Content-Type: image/jpeg|image/png|image/webp`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox`、`Cache-Control: public, max-age=31536000, immutable`（随机文件名内容不可变）。
- 生产部署时 Nginx 可直接托管同一 `/media/` 路径到 `MEDIA_ROOT`（需同样保留上述安全响应头），无需改动数据库和接口中的相对 URL；本轮未修改 Nginx/systemd。
- 移除商品图片不物理删除文件；物理清理需后续专门实现引用检查与清理任务。订单快照保存完整相对 URL，因此移除后旧订单仍能显示图片。

### 经营设置（管理员令牌）

所有接口均只作用于当前数据库中的实际生效配置；修改后新 Quote/新订单/新时段/`/checkout/options` 立即生效，旧订单快照不变。请求体均 `extra="forbid"`，字段只更新传入项（PATCH 语义）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/admin/settings/store` | 查看默认启用门店：`{ id, name, address, hours, phone, closedNote, cityLabel }` |
| PATCH | `/api/v1/admin/settings/store` | 修改 `name/address/hours/phone/closedNote/cityLabel`；`name/address` 非空且长度受限；门店 `id`/`code` 不可修改以保持历史快照有效；无启用门店返回 404 |
| GET | `/api/v1/admin/settings/delivery-regions` | 全部配送片区（含停用）：`[{ id, name, shortName, description, feeCents, capacityReduction, sortOrder, isActive }]`，按 `sortOrder,id` 排序 |
| POST | `/api/v1/admin/settings/delivery-regions` | 新建片区（201）。`{ id, name, shortName, description?, feeCents, capacityReduction?, sortOrder?, isActive? }`；`id` 格式 `^[a-z0-9][a-z0-9_-]{0,31}$` 且重复返回 409 `CONFLICT`；创建后不可修改 id |
| PATCH | `/api/v1/admin/settings/delivery-regions/{regionId}` | 修改 `name/shortName/description/feeCents/capacityReduction/sortOrder/isActive`。`feeCents >= 0`（非负整数分）、`capacityReduction` 0..1000、`sortOrder >= 0`；停用后 `/checkout/options` 不再返回，新 Quote 返回 `REGION_INVALID`、新订单被拒绝，历史订单片区快照保留；未知 id 返回 404 |
| GET | `/api/v1/admin/settings/express` | 查看全国快递：`{ shippingFeeCents, shippingLabel, feeNote, shipNote, provinces, availableProvinces }`；`provinces` 为当前启用省份（有序），`availableProvinces` 为系统支持的全部省份（有序） |
| PATCH | `/api/v1/admin/settings/express` | 修改 `shippingFeeCents`（非负整数分）、`shippingLabel`（非空文本说明）、`feeNote`、`shipNote`、`provinces`（字符串数组，必须都是系统已支持省份且不重复；数组顺序即公共配置展示顺序，未列出的省份停用）。未知省份/重复省份返回 422（`field: provinces`）；修改后新 Quote 运费/文案、新订单寄送提示与省份校验立即使用新值 |
| GET | `/api/v1/admin/settings/promotions` | 查看各通道满减规则（含停用）：`[{ channel, label, thresholdCents, discountCents, isActive }]`（local、express 各一条） |
| PATCH | `/api/v1/admin/settings/promotions/{channel}` | 修改 `label/thresholdCents/discountCents/isActive`；`channel` 仅 `local`/`express`（未知返回 422 `field: channel`）；门槛与优惠为非负整数分且 `discountCents <= thresholdCents`（否则 422 `field: discountCents`），确保不产生负应付；停用后公共配置不返回且 Quote 优惠为 0；旧订单金额不变 |
| GET | `/api/v1/admin/settings/cancellation` | 查看公共取消说明：`{ short, full }` |
| PATCH | `/api/v1/admin/settings/cancellation` | 修改 `short`（1..200 字）/`full`（1..2000 字）；空/超长返回 422；修改后 `/checkout/options` 立即返回新文案，新订单把新 `full` 保存为 `cancelPolicy` 快照，旧订单保持原说明 |

说明：

- 普通顾客令牌、无令牌调用以上设置接口均返回 401；未知/无效参数返回 422 `VALIDATION_ERROR`，唯一冲突返回 409 `CONFLICT`，引用的记录不存在返回 404 `NOT_FOUND`，均使用统一错误结构。
- `booking`（预约窗口 7 天、预占时长 `ORDER_RESERVATION_MINUTES`、时区 `TIMEZONE`）仍由环境/代码决定，仅作为只读项在 `/checkout/options` 返回；本轮不提供表面可改但不生效的设置。
- `store.closedNote` 与 `cancellation` 的初始演示文案保存在数据库/迁移回填中，与现有演示门店及下单快照一致。

### 容量 / 库存 / 订单后台接口（兼容保留）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| PUT | `/api/v1/admin/capacities/slots` | 按日期区间批量设置时段容量/关闭状态（不能低于已预占+已确认） |
| GET | `/api/v1/admin/capacities/slots?dateFrom=&dateTo=&fulfillment=` | 查看时段容量 |
| PUT | `/api/v1/admin/capacities/sku-daily` | 按日期区间批量设置某 SKU 日产能（新建 SKU 后需配置对应履约方式的日产能方可预约） |
| GET | `/api/v1/admin/capacities/sku-daily?dateFrom=&dateTo=&skuId=` | 查看 SKU 日产能 |
| PUT | `/api/v1/admin/inventory/{skuId}` | 设置可售库存（不能低于已预占+已售出） |
| GET | `/api/v1/admin/inventory/{skuId}` | 查看库存 |
| GET | `/api/v1/admin/orders` | 后台订单列表（可按 `channel/fulfillment/paymentStatus/productionStatus/fulfillmentStatus` 过滤，`limit/offset` 分页，含 `events` 与订单行 `imageUrl` 快照） |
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

- 未支付订单 `reservation_expires_at = 下单时间 + ORDER_RESERVATION_MINUTES`（默认 15 分钟），与 `/checkout/options` 的 `booking.reservationMinutes` 使用同一配置。
- 读取时段余量时会加回已过期但尚未被 worker 释放的 held 占用（即已过期占用不被视为占用）。
- 创建订单事务内会懒清理目标资源上的过期预占；`python -m app.worker expire-orders` 批量清理全部超时未支付订单并写入 `order_expired` 事件，重复执行幂等。

## 兼容性说明（旧前端字段保留）

- 公共/后台商品继续返回 `imageKey`（旧四款为 `berry`/`chocolate`/`lemon`/`loaf`；新商品为 `""`）与 `skus[].imageKey`；新增 `imageUrl`/`images` 为可选字段。
- 公共/后台商品继续返回 `category`（分类 id 字符串）与旧分类 `value/label/description`；新增 `categoryName` 等后台字段。
- QuoteLine/OrderLine 继续返回 `imageKey`；新增可选 `imageUrl`（旧订单为空时按 `imageKey` 展示）。
- 原有认证、商品列表/详情、分类、时段、Quote、订单创建/查询/取消/模拟支付、容量/库存、后台订单/退款路由与响应字段保持兼容。
