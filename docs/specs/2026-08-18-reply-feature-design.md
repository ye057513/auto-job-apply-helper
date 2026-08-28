---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: d48d3afc7cef54a5b039f6025d272871_15b9aa6d9ac911f19467525400287e28
    ReservedCode1: f+P0xYSgpBjvH0Ar85UHy1hnXbyG1w4Ksrga+GOjnOhfkjz4ejpxm4tfJw+KGBmMghXMCh8bhEFxgShJ/fqhVJM1UsqRVqyJ78uLKdeHGmE0ZdtDc/IXJ9dhVsB4J72zowzm+3osWIht14CwyFqZ5PVLYmwh8NMhWISQl0fwxG0WjxCcZC5Dcq6LtE0=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: d48d3afc7cef54a5b039f6025d272871_15b9aa6d9ac911f19467525400287e28
    ReservedCode2: f+P0xYSgpBjvH0Ar85UHy1hnXbyG1w4Ksrga+GOjnOhfkjz4ejpxm4tfJw+KGBmMghXMCh8bhEFxgShJ/fqhVJM1UsqRVqyJ78uLKdeHGmE0ZdtDc/IXJ9dhVsB4J72zowzm+3osWIht14CwyFqZ5PVLYmwh8NMhWISQl0fwxG0WjxCcZC5Dcq6LtE0=
---

# 招聘对话"针对性回复"功能设计文档

- 日期：2026-08-18
- 模块：求职投递助手（job-application-assistant）
- 状态：已确认

## 1. 背景与目标

现有脚本猫脚本（job-greeting-scriptcat.user.js）已支持在招聘页面一键生成招呼语。本功能新增「回复能力」：在聊天窗口，根据「岗位 + 对方最近一条消息」，自动生成针对性的回复，供用户复制发送。

目标：缩短与招聘方对话的响应时间，提升回复质量与说服力。

## 2. 核心决策

| 维度 | 决策 | 说明 |
|------|------|------|
| 交互方式 | 自动抓取对方最近消息 | 点击按钮自动读取，抓取失败时手动输入兜底 |
| 按钮形式 | 独立「生成回复」按钮 | 蓝色，与绿色「生成招呼语」并排，互不干扰 |
| 生成逻辑 | 分类处理 + 简历填充 | 识别消息类型，套用对应模板并填充简历真实信息 |
| 台账记录 | 不记录 | 回复为高频临时动作，保持台账干净（仅招呼语记录投递） |

## 3. 架构

沿用现有「脚本猫脚本 + 本地 Python 服务」桥接架构，新增一条独立链路，不改动现有招呼语流程。

```
脚本端（job-greeting-scriptcat.user.js）
  ├── 绿色「生成招呼语」按钮 → POST /api/generate（现有，不动）
  └── 蓝色「生成回复」按钮   → POST /api/reply（新增）
        │  自动抓取对方最近消息 → 兜底手动输入
        ▼
本地服务（server.py，端口 8765）
  ├── /api/generate（现有，不动）
  └── /api/reply（新增）
        ├── classify_reply(text)  分类识别对方消息类型
        └── build_reply(...)      按类型模板 + 简历填充生成回复
```

## 4. 服务端设计（server.py）

### 4.1 新接口 `POST /api/reply`

入参 JSON：
```json
{
  "company": "公司名",
  "position": "岗位名",
  "reply_to": "对方最近一条消息原文"
}
```

响应 JSON：
```json
{
  "ok": true,
  "type": "self_intro | salary | onboard | skill | interview | generic",
  "reply_to": "对方消息原文",
  "reply": "生成的针对性回复"
}
```

校验：`reply_to` 为空时返回 400；服务异常返回 500，与现有 `/api/generate` 错误约定一致。

### 4.2 分类识别 `classify_reply(text)`

按关键词优先级匹配，返回消息类型：

| 类型 type | 触发关键词 | 回复策略 |
|-----------|-----------|----------|
| self_intro | 介绍、说说自己、了解你、自我介绍 | 技能 + 项目 + 亮点一条龙 |
| salary | 薪资、工资、薪酬、待遇、期望、多少钱 | 意向 4000–6000 元/月，表达可谈 |
| onboard | 到岗、入职、什么时候能上班、多久能来 | 可尽快到岗（一周内） |
| skill | 会什么、技术、技能、项目、做过、经验、框架 | 罗列核心技能 + 相关项目 |
| interview | 面试、面谈、约个时间、方便、聊聊 | 确认意愿 + 配合对方时间 |
| generic | 其余兜底 | 礼貌积极回应 + 主动提问 |

关键词匹配均为包含判断（忽略大小写）。多条命中的情况下，按上表优先级取最先命中者。

### 4.3 回复生成 `build_reply(reply_to, position, resume_info, chat_type)`

复用现有 `extract_resume_info(resume_path)` 提取简历真实信息（技能 / 项目 / 亮点 / 学历 / 毕业年份 / 姓名）。

各类型模板要点：
- **self_intro**：姓名 + 专业 + 毕业年份 + 核心技能（前 5）+ 项目（前 2）+ 亮点（中共党员 / 英语四级）
- **salary**：表达岗位意向，期望区间 4000–6000 元/月，末尾补充"具体可面议，更看重成长空间"
- **onboard**：应届生随时可到岗，明确一周内可入职
- **skill**：对应岗位相关技能 + 项目实战佐证，呼应岗位名
- **interview**：感谢邀约，确认意愿，主动给出方便的时间并请对方安排
- **generic**：礼貌回应该内容，体现积极态度，末尾抛一个岗位相关问题

所有回复结尾控制长度（约 60–120 字），语气礼貌、诚恳、简洁。

### 4.4 复用与不动

- 岗位名 / 公司名由脚本端抓取传入，服务端不再自行解析页面。
- 简历匹配：沿用 `resume_matcher.match_resume(position)` 选择当前岗位最匹配简历，与招呼语流程一致。
- 不改动 `/api/generate`、`ledger`、`report_gen` 逻辑。

## 5. 脚本端设计（job-greeting-scriptcat.user.js）

### 5.1 新按钮

右上角新增蓝色「生成回复」按钮，与绿色「生成招呼语」上下排列（绿色下方）。样式沿用现有悬浮按钮规范，颜色 `#1e88e5`，id `job-reply-btn`。

### 5.2 点击流程

1. 调用 `extractChatMessage()` 抓取聊天窗口对方最近一条消息
2. 抓取失败（空 / 无聊天窗口）→ 弹窗内显示文本输入框，用户手动粘贴对方消息，点「生成」
3. 调 `POST /api/reply`，入参含 company / position / reply_to
4. 弹窗展示：「对方消息」原文 + 「针对性回复」内容，一键复制按钮 + 关闭按钮

### 5.3 对方消息抓取 `extractChatMessage()`

多级选择器策略，从聊天消息列表中筛选「非本人」发出的最近一条：

- BOSS直聘聊天窗口候选选择器（按优先级）：
  - `.chat-message-item[class*="other"]` 等带"对方"标识的容器
  - 消息项中不含自己头像/昵称的节点
  - 兜底：读取消息列表最后一个非空文本
- 通用兜底：找不到任何候选 → 返回空，走手动输入

> 说明：BOSS直聘 聊天窗口 DOM 以实测为准；实现时用浏览器在真实聊天页验证选择器，验证失败即回退到手动输入，保证功能可用。

### 5.4 弹窗展示

复用现有 `showPanel` / `escapeHtml`，新渲染函数 `renderReplyResult(res)`：
- 顶部：「对方」标签 + 对方消息原文（灰底）
- 中部：「针对性回复」标题 + 回复正文（蓝底 `#e3f2fd`）
- 底部：复制按钮 + 关闭按钮

### 5.5 版本与元数据

- 版本号升级至 `1.2.0`
- 文件仍为脚本猫兼容的 `.user.js`，元数据与现有版本一致（@match / @grant / @connect 不变）

## 6. 边界与错误处理

| 场景 | 处理 |
|------|------|
| 非聊天页面点击回复按钮 | 提示"未检测到聊天窗口，请手动输入对方消息"，弹窗显示输入框 |
| 本地服务未启动 | 显示"请确认已启动本地服务（双击启动服务.bat）"，与现有逻辑一致 |
| 对方消息为空 | 400 提示，弹窗显示手动输入框 |
| 服务端异常 | 500 提示错误信息 |
| 简历匹配失败 | 回复降级为通用模板（不含具体技能/项目） |

## 7. 测试方案

1. 服务端单测：python_executor 直调 `classify_reply` / `build_reply`，覆盖 6 种类型 + 空输入
2. 接口测试：curl 或 python 请求 `/api/reply` 验证 200 / 400 / 500
3. 脚本注入测试：浏览器打开 BOSS直聘 聊天页，确认蓝色按钮出现
4. 端到端：真实聊天页点击按钮 → 生成回复 → 复制

## 8. 非目标（YAGNI）

- 不做自动发送（仅生成 + 复制）
- 不做多轮上下文记忆
- 不写台账
- 不新增站点支持范围
*（内容由AI生成，仅供参考）*
