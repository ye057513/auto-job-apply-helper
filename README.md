---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: d48d3afc7cef54a5b039f6025d272871_d720d97f995411f1a98a525400f8a581
    ReservedCode1: rdwSMXSxxYIkKleq2xakiXMeP1GlWoHp3W9yG7yVhHfzGYH2C5STYD5DokOWXFQxh7uyivndSDW66MayIZIjFu04pKBltKYvKtaAbMGD4pAJnFH97buY/KKbpuCGDaGcGuN5NCCmFLpAUfm4SRYmfCsS3oiYcMednqwUhyHQvx8B8s3DMqXRL1IasMk=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: d48d3afc7cef54a5b039f6025d272871_d720d97f995411f1a98a525400f8a581
    ReservedCode2: rdwSMXSxxYIkKleq2xakiXMeP1GlWoHp3W9yG7yVhHfzGYH2C5STYD5DokOWXFQxh7uyivndSDW66MayIZIjFu04pKBltKYvKtaAbMGD4pAJnFH97buY/KKbpuCGDaGcGuN5NCCmFLpAUfm4SRYmfCsS3oiYcMednqwUhyHQvx8B8s3DMqXRL1IasMk=
---

# 求职投递助手（job-application-assistant）

投递前查验目标公司风险，生成定制打招呼语，维护投递台账。

## 功能

1. **公司查验**：硬性风险（失信/经营异常/诉讼/处罚）+ 软性口碑（离职率/加班/薪资兑现）综合评分。
2. **打招呼语生成**：根据匹配到的简历与岗位，生成定制化打招呼内容。
3. **投递台账**：每次投递生成 Markdown 报告 + 写入 Excel 总台账。

## 使用方式

对 Marvis 说：

- 「投递 XX公司 的 XX岗位」
- 「帮我查一下 XX公司 能不能投」
- 「XX公司 怎么样，我想投 XX岗位」

技能会自动完成：匹配简历 → 查验公司 → 评分建议 → 生成打招呼语 → 落盘报告与台账。

## 目录结构

```
job-application-assistant/
├── SKILL.md              # 技能主指令
├── meta.json             # 技能元数据
├── README.md             # 本文件
├── docs/specs/           # 设计文档
├── scripts/
│   ├── resume_matcher.py # 简历匹配
│   ├── ledger.py         # 台账读写
│   └── report_gen.py     # 报告生成
└── data/
    ├── resume_index.json # 简历索引
    ├── 投递台账.xlsx     # 总台账
    └── reports/          # 投递报告
```

## 脚本手动使用

```bash
# 重建简历索引并匹配岗位
python scripts/resume_matcher.py --position "Java开发" --rebuild

# 查看简历库
python scripts/resume_matcher.py --list

# 新增投递记录
python scripts/ledger.py add --company "XX公司" --position "Java开发" --score 85 --advice "建议投递" --greeting "..."

# 回填投递结果
python scripts/ledger.py update --company "XX公司" --position "Java开发" --result "已面试"

# 查看台账
python scripts/ledger.py list

# 生成报告
python scripts/report_gen.py --company "XX公司" --position "Java开发" --score 85 --greeting "..."
```

## 依赖

- Python 3.8+
- openpyxl（台账 Excel 读写，首次运行自动安装）
*（内容由AI生成，仅供参考）*
