# 审计日志结构

## 存储形式

- 文件：`audit.jsonl`
- 每行一个 JSON 对象
- 只追加，不覆盖
- 使用 SHA-256 哈希链：`hash_i = SHA256(canonical_json(event_i with hash=null))`
- `prev_hash_i = hash_{i-1}`，首个事件为 `null`

## 事件字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `event_id` | string | 事件唯一 ID |
| `timestamp` | string | UTC ISO 时间 |
| `run_id` | string | 工作流运行 ID |
| `agent` | string | 决策主体 |
| `event_type` | string | 事件类型 |
| `entity_type` | string/null | 参数、路段、修复候选等 |
| `entity_id` | string/null | 实体稳定 ID |
| `action` | string/null | 动作 |
| `before` | any | 变更前状态 |
| `after` | any | 变更后状态 |
| `parameters` | object | 参数和候选约束 |
| `evidence` | object | 原因、截图、指标等证据 |
| `confidence` | number/null | 决策置信度 |
| `requires_human` | boolean | 是否需要人工 |
| `approved_by` | string/null | 批准人 |
| `parent_event_id` | string/null | 关联事件 |
| `prev_hash` | string/null | 前一事件哈希 |
| `hash` | string | 当前事件哈希 |

## 事件类型

- `run_started`
- `style_detected`
- `parameter_proposed`
- `parameter_applied`
- `crop_batch_created`
- `semantic_review_applied`
- `diagnostic_generated`
- `repair_proposed`
- `repair_approved`
- `gap_connection_decided`
- `repair_applied`
- `run_completed`

## 参数调整追溯要求

每次参数调整必须记录：

- 参数名；
- 旧值和新值；
- 调整原因；
- 证据来源；
- 置信度；
- 是否已批准；
- 批准人。

## 断口连接追溯要求

每次断口连接必须记录：

- 修复候选 ID；
- 连接、拒绝或转人工；
- 原几何和连接后几何；
- 距离、角度、道路像素证据比例；
- 目标线路和端点；
- 置信度；
- 批准人。

## 校验命令

```bash
python -m road_agent.cli audit-verify --audit outputs/audit.jsonl
```

只有 `valid: true` 的运行才能交付。
