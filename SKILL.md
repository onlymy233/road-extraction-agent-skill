---
name: road-extraction-agent
description: 将图片/GeoTIFF 道路提取流程封装为可审计的 Agent 工作流。覆盖地图风格识别、白线语义复核、自动诊断与修复决策。Invoke when the user asks for 道路提取 Agent、底图白线识别、路网语义复核、断口连接审计或道路提取工作流设计。
---

# 道路提取 Agent 工作流

把“底图 → 候选路网 → 语义复核 → 诊断修复 → 可追溯交付”组织成一个 Agent Skill。

核心原则：

> Agent 负责判断目标、方法、参数和歧义；确定性工具负责图像处理、骨架化、几何计算和导出；高风险决策必须人工批准并写入审计日志。

## 何时使用

- 从高德等矢量底图提取社区/街区道路；
- 需要判断白色线状地物是道路、步行道、建筑描边还是停车位边线；
- 需要审查自动提取结果并决定是否连接断口；
- 要求每次参数调整和断口连接都可追溯；
- 需要把现有 `road_supplement_v5.py` 之类的脚本包装成 Agent 工作流。

## 输入清单

| 输入 | 必需 | 说明 |
|---|---|---|
| 底图 | 是 | 优先带地理坐标的 GeoTIFF；普通 PNG 只能做风格识别，不能做空间裁剪和距离修复 |
| 候选道路 | 是 | GeoJSON LineString，至少包含稳定 `FID` |
| 研究目标 | 是 | 车行路网、步行路网或综合路网 |
| 研究区面 | 建议 | 用于裁剪和边界约束 |
| 审核人 | 是 | 参数批准、断口批准和最终验收人 |

## 工作流

### 1. 地图风格识别

```bash
python -m road_agent.cli style \
  --image path/to/map.tif \
  --output outputs/style.json
```

Agent 读取 `style.json`，判断：

- 地图风格是否为 `amap_roadnet`、`amap_standard`、`light_vector`、`dark_vector`、`satellite` 或 `unknown`；
- 推荐方法是颜色阈值、自适应/ML 还是人工；
- 是否需要先验证阈值；
- 是否允许运行现有高德专用提取脚本。

禁止在 `unknown`、`satellite` 或 `dark_vector` 下直接套用高德白色阈值。

### 2. 参数提案与批准

风格识别只负责推荐，不负责直接生效。Agent 必须把参数变化写成审计事件：

```bash
python -m road_agent.cli run --config examples/config.json
```

参数批准逻辑：

- 低风险且用户已授权：可记录 `approved_by` 后应用；
- 高风险或风格不确定：先输出提案，要求人工确认；
- 每次调整必须记录旧值、新值、原因、证据和置信度。

### 3. 白线语义复核

#### 3.1 生成候选裁剪和批量审查图

```bash
python -m road_agent.cli review-build \
  --image path/to/map.tif \
  --lines path/to/candidates.geojson \
  --output-dir outputs/review \
  --crop-size 256 \
  --batch-size 12 \
  --audit outputs/audit.jsonl
```

输出：

- `crops/<id>_original.png`：原始上下文；
- `crops/<id>_overlay.png`：候选线高亮叠加；
- `contact_sheets/batch_XXX.png`：每页最多 12 个候选；
- `review_batch.jsonl`：候选元数据；
- `manifest.json`：批次信息。

#### 3.2 Agent 批量审查

Agent 必须逐页查看 `contact_sheets`，必要时打开单张 `overlay` 放大。每个候选输出一行 JSONL：

```json
{"candidate_id":"cand_line_0001","label":"walkway","action":"keep","confidence":0.93,"reason":"连续内部通道，两侧有建筑且连接宅间路网"}
```

标签：

- `real_road`：真实车行道路；
- `walkway`：步行道/宅间路；
- `building_outline`：建筑轮廓；
- `parking_edge`：停车位或铺装边线；
- `barrier`：围墙、护栏等；
- `unknown`：证据不足。

动作：

- `keep`：保留；
- `drop`：删除；
- `review`：保留但转人工。

置信度低于 0.75 时必须使用 `review`。不得仅凭宽度判断。

#### 3.3 应用审查结果

```bash
python -m road_agent.cli review-apply \
  --lines path/to/candidates.geojson \
  --decisions outputs/review_decisions.jsonl \
  --output outputs/reviewed_lines.geojson \
  --audit outputs/audit.jsonl \
  --approved-by agent
```

### 4. 自动诊断与修复提案

```bash
python -m road_agent.cli diagnose \
  --image path/to/map.tif \
  --lines outputs/reviewed_lines.geojson \
  --output-dir outputs/diagnostics \
  --audit outputs/audit.jsonl
```

诊断指标：

- 路面覆盖率；
- 端点连通率；
- 连通分量数；
- 孤立线数量；
- 悬挂端点数量；
- 参数调整建议。

修复提案：

- `snap_endpoint`：端点距离目标线路 ≤7 m；
- `bridge_gap`：距离 ≤20 m、方向夹角 ≤28°、沿途道路像素证据 ≥70%；
- `drop_isolated_short`：孤立短段 <15 m；
- `manual_review`：不满足自动修复约束。

所有提案写入 `repair_plan.json` 和审计日志。

### 5. 批准并应用修复

```bash
python -m road_agent.cli repair-apply \
  --lines outputs/reviewed_lines.geojson \
  --plan outputs/diagnostics/repair_plan.json \
  --output outputs/repaired_lines.geojson \
  --approve repair_0002 \
  --approve repair_0005 \
  --approved-by human \
  --audit outputs/audit.jsonl
```

规则：

- 不传 `--approve` 不应用任何修复；
- `manual_review` 不能自动应用；
- 每个断口决策记录 `gap_connection_decided`；
- 应用后记录 `repair_applied`，包含前后几何。

### 6. 审计验证

```bash
python -m road_agent.cli audit-verify --audit outputs/audit.jsonl
```

必须返回 `valid: true` 才能交付。

## Agent 决策边界

### Agent 应决策

- 地图风格与提取方法；
- 阈值和形态学参数；
- 白线语义；
- 是否保留平行步道；
- 断口是否连接、连接哪个候选；
- 是否需要局部重跑或转人工；
- 输出口径与低置信度清单。

### 固定工具应执行

- 像素与经纬度转换；
- 颜色掩膜；
- 形态学；
- 骨架化；
- 图遍历；
- 距离/角度/缓冲区计算；
- 几何裁剪与简化；
- 文件导出；
- 指标统计。

## 质量门禁

- 地图风格未知时禁止运行高德专用阈值；
- 语义审查置信度 <0.75 必须转人工；
- 断口连接必须同时满足距离、方向和底图证据；
- 参数调整和断口连接必须有审计事件；
- 审计哈希链验证失败时禁止交付；
- 自动结果不得声明为实测道路红线。

## 已知限制

- 当前语义复核由 Agent 查看裁剪图完成，不包含云端视觉模型调用；
- 风格识别是基于颜色统计的规则原型，不是训练好的分类模型；
- 诊断覆盖率依赖底图颜色掩膜，卫星图需要替换为 ML 分割结果；
- 自动修复只覆盖端点吸附、断口桥接和孤立短段删除，不替代完整人工精修。
