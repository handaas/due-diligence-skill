# 投资与合规尽职调查（`due-diligence-skill`）

面向投资机构、风控与法务团队，聚合目标企业的工商股权、7 类独立司法涉诉、行政处罚、经营异常、欠税、动产抵押与知产出质记录，输出网页尽调看板、A4 PDF 报告、带封面与统计图的 Word 尽调备忘录、Excel 尽调底稿与 DDRL 清单、文字速报及 `data.json`。

## 一句话安装

```bash
pip install -r due-diligence-skill/requirements.txt

# （可选）配置远端各业务域 MCP 服务地址与令牌；未配置时自动连接本地 handaas-mcp-server
export ENTERPRISE_MCP_URL="https://mcp.handaas.com/enterprise/enterprise_bigdata"
export ENTERPRISE_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `*_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，请勿写入 URL、代码仓库、日志或对话记录中，如发生泄露请立即轮换。

## 使用方法

### 1. 离线样例快速验证（不消耗接口额度）

```bash
python3 due-diligence-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir due-diligence-skill/output/v2/dry_demo \
  --build
```

### 2. 真实企业尽职调查（含 PDF 与 Word 备忘录）

```bash
python3 due-diligence-skill/scripts/collect_data.py \
  --enterprise "<目标企业全称>" \
  --max-pages 1 \
  --output-dir due-diligence-skill/output/v2/dd_case \
  --build --pdf
```

### 3. 交付质量检查

```bash
python3 due-diligence-skill/scripts/verify_gate.py \
  --dir due-diligence-skill/output/v2/dd_case
```

## 输出文件

- `尽调风控归档看板_<企业>.html` / `.pdf`：含红旗预警、7 类司法分布图与股权结构图。
- `尽调风险备忘录与红旗报告_<企业>.docx`：含单页封面、执行摘要、嵌入式高清统计图与 DDRL 清单。
- `尽调核查清单与DDRL台账_<企业>.xlsx`：含 6 张分维度核查与补充资料请求清单工作表。
- `尽调红旗速报_<企业>.md`：精简风险摘要与核心计数。
- `data.json`：结构化分析数据包。
