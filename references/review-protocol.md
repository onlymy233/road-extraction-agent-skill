# 白线语义复核协议

## 裁剪生成

`review-build` 读取带地理坐标的 GeoTIFF 和候选线 GeoJSON，为每条候选线生成：

- 原始上下文裁剪；
- 候选线高亮叠加裁剪；
- 端点标记；
- 批次联系表。

默认裁剪大小为 256 px，每张联系表最多 12 个候选。Agent 应先看联系表，再对可疑候选打开单图放大。

## 审查原则

1. 看连续性，不只看宽度；
2. 看与建筑、巷道、停车位和边界的关系；
3. 看是否连接真实路网；
4. 看是否存在围墙、栏杆、河流等阻断；
5. 证据不足时输出 `unknown + review`，不要强行判断。

## 输出格式

每行一个 JSON 对象：

```json
{
  "candidate_id": "cand_line_0001",
  "label": "walkway",
  "action": "keep",
  "confidence": 0.93,
  "reason": "连续内部通道，两侧有建筑且连接宅间路网"
}
```

## 标签

- `real_road`
- `walkway`
- `building_outline`
- `parking_edge`
- `barrier`
- `unknown`

## 动作

- `keep`
- `drop`
- `review`

## 置信度门禁

- `>= 0.75`：可直接保留或删除；
- `< 0.75`：必须使用 `review`；
- `unknown`：必须使用 `review`。

## 批量执行

1. 运行 `review-build`；
2. 按 `batch_001.png`、`batch_002.png` 顺序审查；
3. 将结果写入 `review_decisions.jsonl`；
4. 运行 `review-apply`；
5. 检查 `audit.jsonl` 中是否每条决策都有 `semantic_review_applied`。
