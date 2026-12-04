# 尽调报告内容规范（事实核查版）

默认 direct-mcp 只发布可追溯事实、上游原始口径和数据缺口；不发布未经验证的自定义综合分、专项雷达或由数量直接推导的强弱结论。

## 一、章节与字段

1. 查询对象与口径：主体确认状态、匹配方式、覆盖域、时间、局限。
2. 数据总览：工商/投资/专利/招聘/司法/经营事实指标，每项带口径提示。
3. 核心分析：工商、股东、对外投资、诉讼结构、风险维度、开庭明细、经营、专利、招聘；空章节跳过。
4. 代表性记录：只复述同报告事实，不重新计算。
5. 特征与洞察：证据字段 + 解释 + 核验边界。
6. 数据口径与来源。

## 二、内容整理（原始值 → 标签 → 证据）

| 原始字段 | 规范展示 | 证据位置 | 禁止 |
| --- | --- | --- | --- |
| `caTotal` / `法院公告数` | 法院公告总数 | `dd_litigation` | 改写成“案件/公告总数” |
| `caLianTotal` / `立案公告数` | 立案公告总数 | dd_litigation | 与开庭公告相加 |
| `caKaitingTotal` / `开庭公告数` | 开庭公告总数 | dd_litigation / metrics | 冒充去重案件数 |
| `jdTotal` / `裁判文书数` | 裁判文书总数 | dd_litigation | 与公告数合并 |
| `enforcementTotal` / `被执行人记录数` | 被执行人总数 | dd_litigation / verdict | 与限制高消费混用 |
| `edTotal` / `失信被执行人数` | 失信被执行人总数 | dd_litigation / verdict | 缺省写 0 |
| `limitedTotal` / `限制高消费数` | 限制高消费总数 | dd_litigation / verdict / insights | 写到“被执行人”行，或用明细样本条数替代总数 |
| `risk_score` + `risk_level` | 原值 + “接口未说明阈值/方向” | metrics / 代表记录 | 反推低风险、编造等级冲突 |
| `patentCount` + 发明申请/授权 | 分列并写清占比分母 | dd_patent / insights | 把申请与授权合并为有效专利 |
| `recruitingCurrentCount` / `LastThreeMonthCount` | 同值时合并观察并注明窗口不可区分 | dd_recruitment | 当作两个独立扩张信号 |

- 英文 key 转中文标签；金额、比例、日期保留上游精度；未知写“未返回”，不得写成 `0`。
- 明细展示条数与上游总量分别写清；样本/单页不得称全量。
- 诉讼章节、司法洞察与结论阻断项统一使用同一套上游分类汇总：缓存报告的中文字段与实时英文字段等价，明细样本条数不得替代总数，显式 `0` 保留为 `0`。

## 三、语义审校门禁

1. **相关性**：投资广度只表示关联暴露面；开庭/执行记录不等于主体败诉或违约；招聘只表示公开活动。
2. **主题归类**：诉讼类别、风险维度、专利类型必须按上游分类，不得把不同类别合并成“司法风险总数”或“创新实力”。
3. **同义合并**：仅在上游明确别名或字段含义一致时合并；不确定时保留原名并标“待核验”。
4. **主体口径**：名称与统一社会信用代码未同时确认时，全部记录只作“具名检索线索”，不归属、不评级。
5. **时间口径**：开庭/裁判/执行/招聘窗口分别标注；历史记录不得表述为当前状态。
6. **冲突处理**：上游等级、总量、明细不一致时并列展示并写“未能对账”，不推断原因、不擅自择一。
7. **置信度**：展示样本、单页预算、未纳入条数必须披露；不得把样本分布写成全量。
8. **保留风险**：未查询的司法/合规维度保留为缺口；负面/执行/失信记录不删除、不被投资或专利数量抵消。

## 四、AI 审校交付门禁（草稿 → final）

`compose_report.py` / `compose_fusion_report.py` 的正常生成与 `--dry-run` 都只产出数据草稿：JSON 标记 `data_source.semantic_review.status=pending`，同时生成的 HTML/Markdown 带“数据草稿（待AI语义审校）”提示，不能作为最终交付。`apply_content_review`、`organize_report` 等确定性整理只做规则清洗，不是语义审校，不能替代当前 AI 的实际阅读。

```bash
python scripts/review_report.py --input output/draft.json --request output/review-request.json
# 当前 AI 阅读 output/review-request.json 的 report 后写 output/ai-review.json
python scripts/review_report.py --input output/draft.json --review output/ai-review.json \
  --output output/final/report.json --report-output output/final/report.html
```

`--request` 只读草稿并生成审校请求，不调用 MCP、外部模型 API 或新增查询；`--review` 应用当前 AI 的逐项判断，写出最终 JSON，并由同一 JSON 渲染 HTML/Markdown（需要 PDF 时加 `--pdf-output`）。两个命令都只允许写入本 Skill 的 `output/` 目录，且不能覆盖原草稿或审校文件。

### 审校响应 JSON

请求包含 `source_sha256`、`report`、`visible_section_keys`、`instructions`、`response_fields`。响应必须是 JSON 对象：

```json
{
  "source_sha256": "<与请求完全一致>",
  "summary": [
    {"text": "逐句摘要中的一句", "sources": ["/core_analysis/..."], "kind": "fact"}
  ],
  "normalizations": [
    {"sources": ["/core_analysis/..."], "category": "语义类别", "normalized": "规范表达", "evidence": "原文摘录", "reason": "归类理由"}
  ],
  "insights": [
    {"feature": "特征", "evidence": "证据摘录", "interpretation": "有依据的解读", "sources": ["/metrics/0"]}
  ]
}
```

- `source_sha256` 必须与请求一致；对不上表示草稿已变化，须重新生成请求，不能沿用旧判断。
- `sources` 使用本报告 JSON Pointer，只能指向实际存在的 `/subject/…`、`/core_analysis/…`、`/metrics/…`、`/caliber/…`、`/data_source/…`、`/analysis_request/…`。`/core_analysis/sections` 与 `/data_source/semantic_review` 只是章节定义/状态，不能作为事实依据；旧 `abstract`/`summary`/`insights` 也不能当事实依据。
- 每项至少一个来源，且不能重复同一路径；同一来源可支持多条判断。不能引用其他企业、其他案例、其他记录或常识来补本记录。
- `summary` 写 3–5 句有信息量的逐句摘要，其 `kind` 只能是 `fact`（有数据的事实）、`interpretation`（可回溯的解释）或 `limitation`（覆盖、口径、未查询限制）。没有数据依据时只能写 `limitation`，不能生成事实或业务解释。
- `normalizations` 是独立视图，不改写原始字段：`normalized` 做语义归类和别名合并，`category` 写类别，`reason` 写逐项理由。`evidence` 必填，由当前 AI 选择简洁可读的原文摘录作为“原文依据”列，并由同项 `sources` 支撑，完整原值仍保留在 draft/request 与来源 SHA 记录中。必须保留来源中的否定、最高、至少、至多、试用期、转正后、仅限、部分、疑似、待定、已失效等限定；不同主体、互斥金额或比例不能合并；没有实际归类需要时可为空。
- `insights` 的 `feature`、`evidence` 和 `interpretation` 都必须由同一 `sources` 支撑；`evidence` 是实际 AI 写的简洁可读证据摘录，保留来源数字、单位与限定；不推断上下游关系、低风险、经营能力或行业地位。
- 文本中的每个数字（含千分位、百分号与原始小数位）必须逐字出现在所引 values 中；`normalized`、`category`、`reason`、`evidence` 和洞察文本同样适用。不得发明派生数字或改变精度；需要派生指标时先在脚本中计算并写入报告，再引用。
- 只使用本次数据；不调用 MCP、外部模型 API，也不新增查询。审校文件是 `output/ai-review.json`，不是最终报告。
- 应用后 `data_source.semantic_review.status=reviewed`，并记录 `source_sha256`、原 `generated_at`、审校时间与判断证据；原查询时间和原件不变。`summary` 写入 `abstract`/`summary`/`executive_summary`，`normalizations` 写入 `core_analysis.ai_normalization`（独立表格），`insights` 写入 `insights`；原始字段不改写。

### 展示与交付核对

- 空板块连标题和目录一起隐藏，但隐藏只为展示：不能从 `quality_report` 的分母抹去未覆盖维度，也不能因此提高覆盖率。真实 `0`/`False` 原样保留；缺失 `-` 与未查询不等于 0；失败或未查询只在口径限制中简述，不补数据、不推断“无风险”。
- AI 标准化与摘要是解释视图，不新增数据来源，也不改变原始字段或源数据覆盖率。
- 最终 JSON 是草稿加实际审校后的新副本；最终 HTML/Markdown 必须从该 JSON 渲染，并核对章节、目录、图表和空板块。只有请求文件、草稿或手工润色件不算完成。

## 五、离线复核

`compose_direct.apply_content_review(report, calls=None)` 对冻结报告做纯本地整理：用既有 `calls.json` 的 `numeric_evidence` 恢复开庭/法院公告/立案/裁判文书/被执行/失信/限高分类，修正风险等级措辞与指标提示，不调用 MCP，不改证据文件。未保留的上游字段不得臆造，缺口语义写入 `caliber.limit`。

正常生成 `compose_direct.build_direct_payload`（`compose_fusion_report.py` 默认直连模式）在返回前调用同一函数；`calls=None` 时自动读取 `data["calls"]` / `_meta["calls"]` 中已有的调用证据并传入，不发起二次查询。主体未确认（`subject.resolved=false`）时即使存在同案调用证据也不把记录归属该主体或写入阻断项。整理只重算章节填充数并保留构建时声明的章节总数，缺失维度不会被折叠成 100% 覆盖。诉讼分类汇总由 `cross_analysis._litigation_summary` 统一读取：实时英文字段与缓存中文字段（`法院公告数` / `立案公告数` / `开庭公告数` / `裁判文书数` / `被执行人记录数` / `失信被执行人数` / `限制高消费数`）同口径，分类不合并、样本不冒总量、`0` 不被丢弃。

审校复核：完整保留有来源的摘要句子及采集层“数据缺口／主体解析受阻”提示；重审不得引用 `/core_analysis/ai_normalization` 等既有 AI 视图作为原始证据。HTML 与 Markdown 应使用一致的样本数量、趋势顺序及数据列，单元格中的竖线和换行不得破坏表格结构。

<!-- DOMAIN_DELIVERABLES_REFOUT_DOC -->
## 领域原生交付物契约

除统一骨架报告外，`compose_*.py` 在 `prepare_draft()` 后与 `review_report.py` 在 `apply_review()` 后均会在同目录触发领域交付物渲染，并将元数据写入顶层 `deliverables` 列表（每项含 `kind` / `path` / `title`）：

- **`尽调风险备忘录与红旗报告_<主体>.docx`**（`deliverables[].kind = "`docx`"`）：6 章尽调红旗备忘录（红旗风险提示 / 工商与股权结构 / 七类司法独立统计 / 合规与抵质押线索 / DDRL 核验请求表 / 跨维矛盾核销与关联方深度穿透），通过 OOXML Schema 校验。
- **`尽调核查清单与DDRL台账_<主体>.xlsx`**（`deliverables[].kind = "`xlsx`"`）：6-Sheet 核查台账（尽调红旗与核验总览 / 主体身份与股权投资 / 7类司法诉讼独立统计 / 合规风险与资产抵质押 / DDRL核验请求清单 / 跨维矛盾核销与关联方穿透），含核验状态下拉框。
- **`尽调风险与证据核验档案_<主体>.html`**（`deliverables[].kind = "`archive_html`"`）：纯离线交互核验档案（7 类司法柱图 + L3/L4 跨维矛盾与关联穿透表 + DDRL 筛选 + CSV 导出 + 静态 `<svg>` 保底），零外部 CDN。

- **开关与依赖**：需安装 `openpyxl`、`python-docx`（及本机 Node.js 用于静态 SVG 预渲染）；支持 `--no-deliverables` 抑制交付件写入；`--probe-top 10` / `--no-deep-probe` 控制 L4 子公司传导与标讯/渠道对手方穿透。
- **离线与空值保底**：所有 Office 产物需通过 OOXML Schema 校验；所有 HTML 交付物零外部 CDN，稀疏/空数据回退渲染真实证据覆盖率仪表盘 `<svg>`，不编造业务数值。
- **领域防幻觉底线**：7 类司法维度严格独立分列计数，不作总和合并；缺失字段与未查询维度保留“待核验”，绝不推断为无风险。
