# 标准砝码询单词典接口与数据说明

计量站库管查询计量站标准砝码询单时，使用 `POST /api/match-weights`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "配 镜面码",
  "facts": {
    "nominal_g": "10",
    "grade": "F2",
    "max_error_mg": 0.2,
    "materials": [
      "inox",
      "brass"
    ]
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/match-weights/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

批量询单在检索与业务裁决之外还启用配码推荐：每单从合规候选中选出一枚首选砝码并签发。可选布尔字段 `rush` 标记加急单（缺省 `false`，非布尔值返回 `BOOLEAN_REQUIRED`）。

| 字段 | JSON 类型 | 示例 | 说明 |
|---|---|---|---|
| `rush` | 布尔 | `true` | 加急单优先于普通单选取候选。 |

## 配码推荐

配码只在通过业务裁决的合规候选上进行：证书已失效或合成误差（`|bias| + uncertainty`）超过该单 `max_error_mg` 的候选不会进入任何订单的候选池。候选召回不受展示预算 `limit` 截断，秩融合保留全部有检索证据的候选，因此后排合规件同样参与配码，`limit` 只约束回执 `rows` 的渲染条数。

整批按「加急优先、候选少者优先、批次位置兜底」的顺序逐单签发。每个订单从候选序列（公差余量由大到小）中取第一枚尚未被占用的砝码；同一砝码在一批内只能签发给一单，落败订单依次回退到其后合规候选。加急单因此优先拿到公差余量大的前排候选，而候选稀缺的普通单在同等紧迫度下先被服务，尽量配成。没有任何可签发砝码的订单记为未配成。

批量响应在原 `decisions` 之外增加 `allocation` 汇总，每条 `decisions` 回执也带 `allocation` 字段：

```json
{
  "summary": {"orders": 3, "assigned": 2, "unassigned": 1, "rush_orders": 1,
               "rush_assigned": 1, "weights_issued": 2, "conflicts": 2},
  "assignments": [
    {"request": "rush-1", "rush": true, "weight": "desk-a", "candidate_rank": 1,
     "tolerance_margin_mg": "0.08", "reason": "CERTIFIED"}
  ],
  "unassigned_requests": ["normal-3"],
  "contested_weights": [
    {"request": "normal-2", "weight": "desk-a", "held_by": "rush-1", "candidate_rank": 1}
  ]
}
```

未配成订单的回执 `allocation` 仍显式给出，`weight` 为 `null` 且 `reason` 为 `NO_COMPLIANT_WEIGHT_AVAILABLE`。`GET /api/state` 的 `traffic.allocation` 按实际签发结果汇总订单数、签发砝码数（含去重数）、未配成订单数与加急单配成数，而不是按仅仅展示过的候选记账。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `nominal_g` | 字符串 | `"10"` |
| `grade` | 字符串 | `"F2"` |
| `max_error_mg` | 数值 | `0.2` |
| `materials` | 字符串数组 | `["inox", "brass"]` |

查询也接受 ` 等级=值`，可直接提供 `grade`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `calibration_coverage` 展示本版业务目录。运行状态的 `traffic.certificate_freshness` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `按字段加权的 BM25F` 文本检索和 `prefix` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
