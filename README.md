# road-extraction-agent-skill

一个面向底图道路提取的 Agent Skill 原型。它不是让大模型逐像素画路，而是把 Agent 的判断能力放在方法选择、参数调整、白线语义复核和修复验收上，把精确计算交给确定性工具。

## 三个核心模块

1. **地图风格识别**：识别高德路网图、高德标准图、浅色矢量图、深色矢量图、卫星图或未知风格，并推荐提取方法。
2. **白线语义复核**：从 GeoTIFF 和候选 GeoJSON 生成上下文裁剪、叠加图和批量联系表，由 Agent 判断道路、步行道、建筑描边、停车位边线或未知地物。
3. **自动诊断修复**：计算覆盖率、端点连通率、连通分量和孤立段，生成断口修复提案；只有明确批准的修复才会应用。

## 快速开始

```bash
pip install -r requirements.txt
pip install -e .

python -m road_agent.cli style --image map.tif --output outputs/style.json
python -m road_agent.cli review-build --image map.tif --lines candidates.geojson --output-dir outputs/review
python -m road_agent.cli diagnose --image map.tif --lines reviewed.geojson --output-dir outputs/diagnostics
python -m road_agent.cli audit-verify --audit outputs/audit.jsonl
```

完整 Agent 操作规范见 [SKILL.md](SKILL.md)。

## 审计日志

每次参数调整、语义复核、修复提案、批准和应用都会写入 `audit.jsonl`。日志采用 SHA-256 哈希链，任何后续修改都会导致校验失败。

字段和事件类型见 [references/audit-schema.md](references/audit-schema.md)。

## 测试

```bash
python -m pytest -q
```

## 适用边界

适合社区/街区尺度的底图初筛、语义复核和可追溯修复。不适合导航、施工、权属认定或未经人工验证的高精度测绘。
