---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: d48d3afc7cef54a5b039f6025d272871_d5f66294995411f19467525400287e28
    ReservedCode1: tFcbDVxyK3THIH8mAFtBYNNX2Gf0MIejSu8Wcrqzr1EOvnuTNvbop5m6sGnJDbUEkB54piZDz9DkR6rfDc3KVTJCU+Eku2/fIhqQhO5eGTm4z1NTPUv1jPnkBPUj/EtiOHHAWVaRTKpdEw5ag7U/O6GoP4nMuZKMCP+MUEuVCzdqU3Ql/Q8DhdPiTZY=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: d48d3afc7cef54a5b039f6025d272871_d5f66294995411f19467525400287e28
    ReservedCode2: tFcbDVxyK3THIH8mAFtBYNNX2Gf0MIejSu8Wcrqzr1EOvnuTNvbop5m6sGnJDbUEkB54piZDz9DkR6rfDc3KVTJCU+Eku2/fIhqQhO5eGTm4z1NTPUv1jPnkBPUj/EtiOHHAWVaRTKpdEw5ag7U/O6GoP4nMuZKMCP+MUEuVCzdqU3Ql/Q8DhdPiTZY=
---

# 求职投递助手（job-application-assistant）

## 技能定位

用户在 BOSS直聘 等平台投递岗位前，本技能自动完成：
1. **查验目标公司**：硬性风险（失信/经营异常/诉讼/处罚）+ 软性口碑（离职率/加班/薪资兑现），综合评分给出投递建议。
2. **生成打招呼语**：根据匹配到的简历与投递岗位，生成定制化打招呼内容，提升 offer 获取率。
3. **维护投递台账**：每次投递生成 Markdown 报告并写入 Excel 总台账，便于复盘追踪。

## 触发方式

用户说出类似「投递 XX公司 的 XX岗位」「帮我查一下 XX公司 能不能投」「XX公司 怎么样」等意图时，加载本技能执行。

## 技能根目录

```
SKILL_ROOT = C:\Users\admin\AppData\Roaming\Tencent\Marvis\User\oAN1i2ceoM0vu22J0_ZM3Lb2YmCU\skills\custom\job-application-assistant
```

- 脚本目录：`{SKILL_ROOT}\scripts`
- 数据目录：`{SKILL_ROOT}\data`
- 报告目录：`{SKILL_ROOT}\data\reports`
- 台账文件：`{SKILL_ROOT}\data\投递台账.xlsx`
- 简历索引：`{SKILL_ROOT}\data\resume_index.json`

## 完整执行流程

### 第 1 步：解析目标

从用户输入中提取：
- **公司名**（必填）
- **岗位名**（必填）
- 若用户只给了公司名没给岗位，先询问岗位名。

### 第 2 步：匹配简历

运行简历匹配脚本，按岗位名从桌面简历库中自动匹配对应简历：

```
python {SKILL_ROOT}\scripts\resume_matcher.py --position "岗位名" --rebuild
```

- 脚本会扫描 `C:\Users\admin\Desktop` 下的简历文件（`*简历*.docx` / `*简历*.pdf`），建立索引。
- 匹配规则：岗位名与简历文件名中的岗位关键词做模糊匹配（如"Java开发"→《左惠君_Java开发工程师_简历.docx》）。
- 匹配成功 → 记录简历版本路径，供生成打招呼语时提取亮点。
- 匹配失败 → 列出简历库中相近的简历，询问用户指定用哪份。

### 第 3 步：查验公司（Marvis 联网执行）

对目标公司做两轮检索，**必须基于真实检索结果，严禁编造**：

**3.1 硬性风险（权重 60%）**
- 检索关键词示例：`{公司名} 失信被执行人`、`{公司名} 经营异常`、`{公司名} 法律诉讼`、`{公司名} 行政处罚`、`{公司名} 天眼查`、`{公司名} 企查查`
- 数据源：国家企业信用信息公示系统、企查查、天眼查、爱企查等公开信用信息。
- 记录信号：失信被执行人（一票否决）、经营异常、严重法律诉讼、行政处罚、吊销/注销风险。

**3.2 软性口碑（权重 40%）**
- 检索关键词示例：`{公司名} 员工评价`、`{公司名} 离职率`、`{公司名} 加班`、`{公司名} 拖欠工资`、`{公司名} 看准网`、`{公司名} 脉脉`
- 数据源：BOSS直聘公司评价、看准网、脉脉、知乎、贴吧等员工口碑信息。
- 记录信号：离职率高、加班严重、薪资拖欠、领导风格差、负面评价集中。

**3.3 信息不足处理**
- 若两轮检索均无有效信息 → 如实告知用户「未检索到该公司的公开风险信息」，按中性建议（60 分基准）处理，不臆造。
- 若只查到部分信息 → 基于已有信息评分，并注明信息覆盖度。

### 第 4 步：综合评分与投递建议

按以下标准评分（满分 100）：

| 维度 | 权重 | 评分依据 |
|------|------|----------|
| 硬性风险 | 60% | 无风险=60；有经营异常/诉讼/处罚=30~50；失信被执行人=0（一票否决） |
| 软性口碑 | 40% | 口碑良好=40；一般=25~35；差（离职高/拖欠工资/负面集中）=0~20 |

- 综合分 ≥ 75 → **建议投递**
- 60 ~ 75 → **谨慎投递**（附风险提示）
- < 60 → **不建议投递**（说明原因）

一票否决：命中「失信被执行人」或「严重拖欠工资」直接判为不建议投递。

### 第 5 步：生成打招呼语

基于匹配到的简历内容 + 岗位要求，生成定制打招呼语：

**5.1 岗位类型判断**
- 技术岗（Java / Android / 全栈 / AI / 前端 / 后端 / 算法等）：突出技术栈 + 项目数据。
- 非技术岗（测试 / 运维 / 实施 / 售前 / 数据标注 / 政府信息化等）：突出综合素质 + 相关经验。

**5.2 打招呼语结构**（约 100 字内，适配 BOSS 直聘）
1. 身份亮明：姓名 + 求职意向岗位。
2. 岗位匹配点：点出与岗位要求匹配的技能/经验。
3. 亮点：1 个最有说服力的项目或数据（如非遗数字化平台、AI 应用、技术栈）。
4. 行动引导：表达沟通意愿。

**5.3 内容来源约束**
- 打招呼语中的技能、项目、数据必须来自匹配到的简历真实内容，严禁编造。
- 若简历内容不足以支撑，如实说明并基于已有信息生成。

### 第 6 步：落盘（报告 + 台账）

**6.1 生成投递报告**

```
python {SKILL_ROOT}\scripts\report_gen.py --company "公司名" --position "岗位名" --score 85 --advice "建议投递" --greeting "打招呼语内容" --risk "硬性风险摘要" --reputation "软性口碑摘要" --resume "简历路径"
```

报告保存为 `{SKILL_ROOT}\data\reports\{日期}_{公司名}_{岗位名}.md`。

**6.2 更新台账**

```
python {SKILL_ROOT}\scripts\ledger.py --company "公司名" --position "岗位名" --score 85 --advice "建议投递" --greeting "打招呼语内容" --resume "简历版本"
```

台账文件 `{SKILL_ROOT}\data\投递台账.xlsx` 不存在时自动创建。

## 输出呈现

向用户展示：
1. **投递建议**：综合分 + 建议 + 关键风险点（硬性/软性分别说明）。
2. **打招呼语**：可直接复制到 BOSS 直聘的完整文本。
3. **报告与台账路径**：告知已保存位置。

## 注意事项

- 公司查验必须基于真实检索结果，查不到就如实说明，严禁编造风险或口碑。
- 打招呼语内容必须基于简历真实内容，严禁编造技能、项目或数据。
- 台账为长期累积数据，写入时保持格式一致，不覆盖历史记录。
- 用户后续回填投递结果（面试/offer/拒绝）时，用 ledger.py 更新对应行。
*（内容由AI生成，仅供参考）*
