---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: d48d3afc7cef54a5b039f6025d272871_d8f282f2995411f19467525400287e28
    ReservedCode1: dat2NgtHOMud/90ek+3sSpALvQ/kB/YEsFUozTTdQS7urHNBDl/W0Dzi+pyuxkv3XaaZA7HRC+UA6eOthZJ0IS20x23VBZrR+qpAa52J7j+ZdWdCs6uxyVkaFhOds86cHD2N4l1hEihOz8iDnrHIsim6Sp3bfL/ctGOxTBBoG1vBssKH1hhjidQ5JNs=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: d48d3afc7cef54a5b039f6025d272871_d8f282f2995411f19467525400287e28
    ReservedCode2: dat2NgtHOMud/90ek+3sSpALvQ/kB/YEsFUozTTdQS7urHNBDl/W0Dzi+pyuxkv3XaaZA7HRC+UA6eOthZJ0IS20x23VBZrR+qpAa52J7j+ZdWdCs6uxyVkaFhOds86cHD2N4l1hEihOz8iDnrHIsim6Sp3bfL/ctGOxTBBoG1vBssKH1hhjidQ5JNs=
---

# 求职投递助手（job-application-assistant）设计文档

- 日期：2026-08-16
- 状态：已确认
- 用户：左惠君

## 1. 背景与目标

用户在 BOSS直聘 投递岗位时，需要：
1. 根据简历和投递岗位生成定制打招呼内容，提升 offer 获取率与面试机会。
2. 投递前查验目标公司是否存在失信、频繁辞职等不利于应聘者的情况，给出是否投递的建议。

## 2. 已确认需求

| 维度 | 决策 |
|------|------|
| 投递平台 | BOSS直聘 |
| 公司查验 | 硬性风险（企业信用）+ 软性口碑（员工评价）综合评估 |
| 触发方式 | 投递前手动触发，全流程自动 |
| 打招呼语风格 | 混合型，按岗位自动选择侧重点 |
| 简历匹配 | 自动匹配桌面简历库 |
| 输出 | 投递报告 + 总台账（Excel） |

## 3. 实现方案

采用「指令 + 脚本辅助」型技能（方案 B）：
- SKILL.md 定义完整流程，Marvis 负责需要智能判断的部分（联网查公司、生成打招呼语）。
- Python 脚本负责稳定可靠的部分（简历匹配、台账读写、报告生成）。

## 4. 目录结构

```
skills/custom/job-application-assistant/
├── SKILL.md              # 技能主指令：定义完整流程
├── meta.json             # 技能元数据（名称/描述/触发词）
├── README.md             # 使用说明
├── scripts/
│   ├── resume_matcher.py # 简历库索引 + 岗位匹配
│   ├── ledger.py         # 投递台账读写（Excel）
│   └── report_gen.py     # 投递报告生成（Markdown）
└── data/
    ├── resume_index.json # 简历库索引（自动生成）
    ├── 投递台账.xlsx     # 总台账
    └── reports/          # 每次投递的独立报告
```

## 5. 核心流程

用户输入「投递 XX公司 的 XX岗位」→ 技能自动执行：

1. **匹配简历**：`resume_matcher.py` 扫描桌面简历库，按岗位名自动匹配对应简历。
2. **查验公司**（Marvis 联网）：
   - 硬性风险：失信被执行人、经营异常、法律诉讼、行政处罚（国家企业信用信息公示系统 / 企查查 / 天眼查）。
   - 软性口碑：离职率、加班文化、薪资兑现、领导风格（BOSS直聘评价 / 看准网 / 脉脉）。
3. **综合评分** → 给出投递建议。
4. **生成打招呼语**：混合型，按岗位自动选侧重点，控制在 BOSS 直聘字数限制内。
5. **落盘**：生成投递报告 + 更新总台账。

## 6. 评分与建议标准

| 维度 | 权重 | 关键信号 |
|------|------|----------|
| 硬性风险 | 60% | 失信被执行人（一票否决）、经营异常、严重诉讼、行政处罚 |
| 软性口碑 | 40% | 离职率高、加班严重、薪资拖欠、负面评价集中 |

- 综合分 ≥ 75 → **建议投递**
- 60 ~ 75 → **谨慎投递**（附风险提示）
- < 60 → **不建议投递**（说明原因）

## 7. 打招呼语生成规则

- 技术岗（Java/Android/全栈/AI）：突出技术栈 + 项目数据（如非遗平台、AI 应用）。
- 非技术岗（测试/运维/实施）：突出综合素质 + 相关经验。
- 结构：身份亮明 + 岗位匹配点 + 1 个亮点 + 行动引导，约 100 字内。

## 8. 台账字段

公司名 | 岗位 | 投递日期 | 简历版本 | 硬性风险 | 软性口碑 | 综合分 | 投递建议 | 打招呼语 | 后续结果（待回填）

## 9. 错误处理

- 查不到公司信息 → 如实提示信息不足，按中性建议处理。
- 简历匹配不到 → 询问用户指定简历。
- 台账/索引不存在 → 自动创建。

## 10. 测试

- 用真实公司测试查验流程。
- 用真实简历测试匹配。
- 用真实投递流程走通全链路。
*（内容由AI生成，仅供参考）*
