---
AIGC:
    Label: "1"
    ContentProducer: 001191440300708461136T1XGW3
    ProduceID: d48d3afc7cef54a5b039f6025d272871_fab703bd9d3311f184de525400f8a581
    ReservedCode1: 2OOmA+Qio/klDCfC5grqu48MNCJqxIqK/nGAG0qfjAAR9HSG01Q24ymgnvI+R+4AD5b3GfdaksW+tNDtSUaC/TvwTmFH851U7t0e0MeHF1QgYmdmhbbCyAmyFHz1gUvJVY4y5dL96pazoY7GoHNnrrbZkRmU8sZeRfPf2tgb9DfC6x5qFm0+gVnR2L4=
    ContentPropagator: 001191440300708461136T1XGW3
    PropagateID: d48d3afc7cef54a5b039f6025d272871_fab703bd9d3311f184de525400f8a581
    ReservedCode2: 2OOmA+Qio/klDCfC5grqu48MNCJqxIqK/nGAG0qfjAAR9HSG01Q24ymgnvI+R+4AD5b3GfdaksW+tNDtSUaC/TvwTmFH851U7t0e0MeHF1QgYmdmhbbCyAmyFHz1gUvJVY4y5dL96pazoY7GoHNnrrbZkRmU8sZeRfPf2tgb9DfC6x5qFm0+gVnR2L4=
---

# 追加跟进功能设计（2026-08-21）

## 背景

用户投递打招呼后，部分岗位多日未回复。需对这类岗位生成一条礼貌跟进消息，
提醒对方看到投递，同时不显得催促、不重复自我介绍。

## 定位

- 跟进消息 = 轻量提醒型：对方已看过打招呼，**不重复自我介绍**（学校/专业/技能清单不再列）；
- **不强求回复、不给压力**，明确给对方留余地（如"若您方便""不方便就忽略""不打扰了"）；
- 紧扣岗位名，可轻点一句对岗位/公司/ JD 技术点的兴趣；
- 风格默认「真诚轻量」。

## 方案

### 后端 server.py

新增接口 `POST /api/followup`

- 参数：`company`（选填）、`position`（必填）、`requirements`（选填，JD 文本）
- 返回：`{ ok, company, position, followup, followups[], count }`
- 实现：
  - `llm_followup_candidates(company, position, requirements, resume_info)`：LLM 生成，
    并发 2 个请求各 2 条 → 4 条（复用 `_llm_chat` / `_resume_brief` / 简历匹配）；
  - `build_followup_candidates(...)`：LLM 优先，失败降级本地模板兜底 4 条；
- 简历匹配沿用 `resume_matcher.match_resume(position, rebuild=False)`。

### 脚本猫脚本 job-greeting-scriptcat.user.js

- 新增第 3 个悬浮按钮「追加跟进」（橙色 #fb8c00），位于「生成回复」下方；
- `onFollowupBtnClick`：从岗位页 `extractJobInfo()` 取 company/position/requirements →
  `callFollowup()`（POST /api/followup）→ `renderFollowupResult()`；
- 渲染面板复用现有 `showPanel`：候选列表 + 上一条/换一条/复制跟进/关闭。

### 手机端 mobile.html

- 新增第 4 个 Tab「跟进」（位于「针对性回复」与「图片生成」之间）；
- 输入：岗位名（必填）/公司名（选填）/JD（选填），橙色「生成礼貌跟进」按钮；
- 结果：风格切换（上一条/换一条/复制）+ 使用建议提示。

## 待确认（默认已定）

- 跟进风格：默认「真诚轻量」，不强求；✅ 采用
- 脚本猫入口：先只放岗位详情页，手动点击，不自动注入聊天页；✅ 采用

## 测试结果（2026-08-21）

- 实测 `POST /api/followup` 返回 4 条 LLM 生成跟进，符合定位；
- 服务已用「启动服务.bat」正式重启，日志写 scripts/server.log；
- 脚本猫脚本 JS 语法校验通过（node --check）。
*（内容由AI生成，仅供参考）*
