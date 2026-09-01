# -*- coding: utf-8 -*-
"""
server.py - 浏览器一键生成招呼语 · 本地服务
接收油猴脚本 POST 的岗位信息，执行完整投递流程：
简历匹配 → 公司查验 → 招呼语生成 → 写台账 → 生成报告 → 返回结果

启动：python server.py  （默认端口 8765）
"""
import json
import os
import re
import secrets
import socket
import sys
import urllib.parse
import urllib.request
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(SKILL_ROOT, "scripts")
sys.path.insert(0, SCRIPTS_DIR)

import resume_matcher
import ledger
import report_gen
import image_ocr
import mcp_bridge

PORT = 8765

# ---------- 线程锁（ThreadingHTTPServer 下保护共享资源） ----------
_ledger_lock = threading.Lock()
_ocr_lock = threading.Lock()

# ---------- 个人信息配置（从 data/profile.json 读取，去硬编码） ----------
PROFILE_PATH = os.path.join(SKILL_ROOT, "data", "profile.json")


def _load_profile():
    """加载个人默认信息。解析失败时输出警告并返回空字典，调用方用空串兜底。"""
    try:
        with open(PROFILE_PATH, "r", encoding="utf-8") as f:
            p = json.load(f)
            if not p.get("name"):
                sys.stderr.write("[WARN] profile.json: name 未配置，招呼语将缺少姓名。请编辑 data/profile.json 填入。\n")
            return p
    except FileNotFoundError:
        sys.stderr.write("[WARN] profile.json 不存在（%s），个人兜底信息为空。请创建该文件并填入 name/major/grad_year。\n" % PROFILE_PATH)
        return {}
    except json.JSONDecodeError as e:
        sys.stderr.write("[ERROR] profile.json 解析失败：%s。请检查 JSON 格式。\n" % e)
        return {}
    except Exception as e:
        sys.stderr.write("[ERROR] profile.json 加载异常：%s\n" % e)
        return {}


_PROFILE = _load_profile()

# ---------- 安全配置（默认仅监听本机回环，避免局域网/跨站暴露） ----------
# 默认只绑定 127.0.0.1：同机油猴脚本经 GM_xmlhttpRequest 不受 CORS 限制，
# 同源 mobile.html 亦无需 CORS；局域网其他设备无法直连本服务。
# 需要手机经 WiFi 访问时，设置环境变量 ALLOW_LAN=1 改绑 0.0.0.0（此时强制要求令牌）。
def _env_truthy(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


ALLOW_LAN = _env_truthy("ALLOW_LAN")
HOST = "0.0.0.0" if ALLOW_LAN else "127.0.0.1"

AUTH_TOKEN_PATH = os.path.join(SKILL_ROOT, "data", ".auth_token")


def _load_or_create_token():
    """加载本地鉴权令牌：优先环境变量 JOB_TOKEN，其次 data/.auth_token，没有则随机生成。

    默认（仅回环、未开 REQUIRE_AUTH）不启用鉴权，也不创建文件；
    开启 ALLOW_LAN 时强制要求令牌；未显式设置 JOB_TOKEN 则自动生成并写盘。
    """
    env_tok = os.environ.get("JOB_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if not (ALLOW_LAN or _env_truthy("REQUIRE_AUTH")):
        return ""  # 回环可信，无需令牌，不落盘
    os.makedirs(os.path.dirname(AUTH_TOKEN_PATH), exist_ok=True)
    try:
        with open(AUTH_TOKEN_PATH, "r", encoding="utf-8") as f:
            t = f.read().strip()
        if t:
            return t
    except Exception:
        pass
    tok = secrets.token_urlsafe(24)
    try:
        with open(AUTH_TOKEN_PATH, "w", encoding="utf-8") as f:
            f.write(tok)
        try:
            os.chmod(AUTH_TOKEN_PATH, 0o600)  # POSIX 收紧权限；Windows 下无副作用
        except Exception:
            pass
    except Exception:
        pass
    return tok


AUTH_TOKEN = _load_or_create_token()
# 是否强制鉴权：开启 LAN 必须鉴权；也可用 REQUIRE_AUTH=1 单独开启
REQUIRE_AUTH = ALLOW_LAN or _env_truthy("REQUIRE_AUTH")


def _check_auth(handler):
    """校验请求是否携带有效令牌。未开启 REQUIRE_AUTH 时一律放行（回环可信）。"""
    if not REQUIRE_AUTH:
        return True
    auth = handler.headers.get("Authorization", "")
    if auth.startswith("Bearer ") and secrets.compare_digest(auth[7:].strip(), AUTH_TOKEN):
        return True
    # 兼容 mobile.html 同源 fetch：读取 HttpOnly cookie
    for part in handler.headers.get("Cookie", "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == "job_token" and v and secrets.compare_digest(v, AUTH_TOKEN):
            return True
    return False

# 简历技能噪音词（方向词/冗余表述），提取技能时剔除，避免招呼语堆砌无意义技术词
SKILL_NOISE = {
    "前端", "后端", "动画", "数据处理", "Web前端", "HTML + CSS", "html", "主修课程",
}

# ---- 岗位方向判定词表：判断公司需要前端/后端/全栈/Android/测试等哪类人 ----
# 前端技术词（小写匹配，注意 javascript 要排在 java 前单独处理）
FRONTEND_WORDS = ["html", "css", "javascript", "typescript", "vue", "react",
                  "ajax", "jquery", "echarts", "bootstrap", "webpack", "小程序",
                  "h5", "node", "页面", "网页"]
# 后端技术词（小写匹配）
BACKEND_WORDS = ["spring", "springboot", "mybatis", "mysql", "redis", "maven",
                 "linux", "docker", "kubernetes", "k8s", "微服务", "sql",
                 "python", "flask", "django", "nginx", "数据库", "服务端",
                 "后端", "接口", "中间件", "jvm", "git", "java"]
# 岗位方向中文名（用于提示与展示）
DIRECTION_CN = {
    "frontend": "前端开发",
    "backend": "后端开发",
    "fullstack": "全栈开发",
    "android": "Android/移动端开发",
    "testing": "软件测试",
    "ai_tool": "AI工具应用",
    "unknown": "通用开发",
}


def get_lan_ips():
    """返回本机局域网 IPv4 地址列表（供手机访问）。"""
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ips.add(info[4][0])
    except Exception:
        pass
    return sorted(ips)

# 负面风险关键词（公司查验用）
RISK_KEYWORDS = [
    "失信", "被执行", "经营异常", "欠薪", "劳动仲裁", "处罚",
    "诉讼", "破产", "吊销", "限制高消费", "列入经营异常",
]
# 负面口碑关键词
REPUTATION_KEYWORDS = [
    "拖欠工资", "克扣工资", "无偿加班", "画饼", "压榨",
    "不交社保", "裁员", "劝退",
]


def detect_direction(position, requirements):
    """从岗位名称与 JD 技术要求判断岗位方向（前端/后端/全栈/Android/测试）。

    优先级：岗位名关键词 > JD 技术词投票。用于决定招呼语重点展示哪类简历技术，
    避免前端岗堆后端技术、后端岗堆前端技术。
    """
    p = (position or "").lower()
    tl = (requirements or "").lower()
    # 1) 岗位名直判（最可信）
    if any(w in p for w in ["全栈", "前后端"]):
        return "fullstack"
    if any(w in p for w in ["android", "安卓"]):
        return "android"
    if any(w in p for w in ["测试", "qa", "测试开发", "自动化测试", "功能测试"]):
        return "testing"
    if any(w in p for w in ["前端", "web前端", "web 前端", "小程序"]):
        return "frontend"
    if any(w in p for w in ["后端", "服务端", "java", "spring"]):
        return "backend"
    # 2) JD 技术词投票：javascript 只算前端分，java 需排除 javascript
    fe_score = sum(1 for w in FRONTEND_WORDS if w in tl)
    be_score = 0
    for w in BACKEND_WORDS:
        if w == "java":
            if re.search(r"(?<![a-z])java(?!script)", tl):
                be_score += 1
        elif w in tl:
            be_score += 1
    if fe_score and be_score:
        return "fullstack"
    if be_score:
        return "backend"
    if fe_score:
        return "frontend"
    # AI 工具应用岗识别
    if any(w in p for w in ["ai工程师", "ai助理", "ai应用", "智能体", "agent"]):
        return "ai_tool"
    return "unknown"


def group_skills(skills):
    """把简历技能分为前端组/后端组/其他组，供按岗位方向针对性展示。"""
    fe, be, other = [], [], []
    for s in skills:
        sl = s.lower()
        if "javascript" in sl or any(w in sl for w in FRONTEND_WORDS):
            fe.append(s)
        elif "java" in sl or any(w in sl for w in BACKEND_WORDS):
            be.append(s)
        else:
            other.append(s)
    return fe, be, other


def _docx_text_zip(path):
    """不依赖 python-docx：从 .docx(zip) 的 document.xml 提取纯文本（段落按行分隔）。"""
    try:
        import zipfile
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(path) as z:
            xml_data = z.read("word/document.xml")
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        root = ET.fromstring(xml_data)
        paras = []
        for p in root.iter("{%s}p" % ns):
            texts = [t.text or "" for t in p.iter("{%s}t" % ns)]
            line = "".join(texts).strip()
            if line:
                paras.append(line)
        return "\n".join(paras)
    except Exception:
        return ""


def extract_resume_info(resume_path):
    """从简历 docx 提取结构化信息。"""
    info = {
        "name": _PROFILE.get("name", ""),
        "major": _PROFILE.get("major", ""),
        "grad_year": _PROFILE.get("grad_year", ""),
        "skills": [],
        "projects": [],
        "highlights": [],
        "project_details": [],
    }
    try:
        import docx
        d = docx.Document(resume_path)
        text = "\n".join(p.text for p in d.paragraphs if p.text.strip())
    except Exception:
        text = _docx_text_zip(resume_path)

    # 专业
    m = re.search(r"(\d{4}\.\d{2}-\d{4}\.\d{2})\s*\n?\s*([^\n]+)\n?\s*([^\n]*?)\s*\|?\s*本科", text)
    if m:
        info["major"] = m.group(3).strip() or m.group(2).strip()
    # 毕业年份（取教育经历结束年份）
    m = re.search(r"\d{4}\.\d{2}-(\d{4})\.\d{2}", text)
    if m:
        info["grad_year"] = m.group(1)
    # 技能（相关技能段）
    m = re.search(r"相关技能\s*\n?\s*([^\n]+)", text)
    if m:
        skills = [s.strip() for s in m.group(1).split("、") if s.strip()]
        # 清洗：剔除方向词/占位噪音与重复项，避免招呼语堆砌无意义技术词
        seen = set()
        cleaned = []
        for s in skills:
            if s in SKILL_NOISE or s in seen:
                continue
            seen.add(s)
            cleaned.append(s)
        info["skills"] = cleaned
    # 项目（项目经历段，提取"项目名(类型，年份)"模式）
    m = re.search(r"项目经历\s*\n(.*?)(?:相关技能|荣誉证书|$)", text, re.S)
    if m:
        # 过滤"起始时间-结束时间"占位符行，避免污染项目名
        proj_block = "\n".join(
            ln for ln in m.group(1).split("\n")
            if "起始时间" not in ln and "结束时间" not in ln
        )
        for pm in re.finditer(r"([\u4e00-\u9fa5A-Za-z0-9]+?)\s*[（(](?:个人项目|毕业设计|团队项目|课程设计)[^）)]*[）)]", proj_block):
            name = pm.group(1).strip()
            if name and name not in info["projects"]:
                info["projects"].append(name)
        # 兜底：直接找含"项目"的短行
        if not info["projects"]:
            for line in proj_block.split("\n"):
                line = line.strip()
                if "项目" in line and len(line) < 40 and "(" not in line and "（" not in line:
                    info["projects"].append(line)
    # 亮点
    if "中共党员" in text:
        info["highlights"].append("中共党员")
    if "CET-4" in text or "英语四级" in text:
        info["highlights"].append("大学英语四级")

    # 软性能力证据（严格取自简历真实内容，供软性能力类招呼语/回复引用，严禁编造）
    soft_evidence = {
        "学习能力": [], "沟通协作": [], "责任心": [],
        "抗压能力": [], "积极主动": [], "细致严谨": [], "独立自主": [],
    }
    if "华为ICT三等奖" in text:
        soft_evidence["学习能力"].append("华为ICT大赛三等奖")
    if "数学建模三等奖" in text:
        soft_evidence["学习能力"].append("数学建模竞赛三等奖")
    if "计算机设计三等奖" in text:
        soft_evidence["学习能力"].append("计算机设计大赛三等奖")
    if "校级A级大创" in text:
        soft_evidence["学习能力"].append("校级A级大创项目")
    if "CET-4" in text or "英语四级" in text:
        soft_evidence["学习能力"].append("大学英语四级")
    if "优秀团干部" in text:
        soft_evidence["沟通协作"].append("优秀团干部")
    if "优秀团员" in text:
        soft_evidence["沟通协作"].append("优秀团员")
    if "中共党员" in text:
        soft_evidence["责任心"].append("中共党员")
    if "毕业设计" in text:
        soft_evidence["沟通协作"].append("毕业设计团队协作")
    if "个人项目" in text:
        soft_evidence["独立自主"].append("多个个人项目从0到1独立完成")
    if "团队项目" in text:
        soft_evidence["沟通协作"].append("团队项目协作经验")
    # 每个能力最多保留 3 条证据
    for k in soft_evidence:
        soft_evidence[k] = soft_evidence[k][:3]
    info["soft_evidence"] = soft_evidence

    # 项目量化细节（仅提取简历中真实出现的数字成果，供模板增强用，严禁编造）
    detail_patterns = [
        r"识别准确率[^\n。；;]{0,30}?[%％]\d+[^\n。；;]{0,20}",
        r"漏报率[^\n。；;]{0,30}",
        r"JWT 认证[^\n。；;]{0,30}",
        r"\d+\s*张数据库表",
        r"单文件\s*\d+\s*MB",
        r"覆盖\s*\d+\s*个非遗",
        r"\d+\+\s*异常样本",
        r"\d+\s*个非遗项目",
        r"待审/通过/拒绝三级审核",
    ]
    details = []
    for pat in detail_patterns:
        for mm in re.finditer(pat, text):
            s = mm.group(0).strip()
            if s and s not in details:
                details.append(s)
    info["project_details"] = details[:6]

    # 技能兜底：相关技能段未命中时，从主修课程提取
    if not info["skills"]:
        m = re.search(r"主修课程[:：]?\s*([^\n]+)", text)
        if m:
            info["skills"] = [s.strip() for s in re.split(r"[、,，]", m.group(1)) if s.strip()][:8]

    # 去重
    info["projects"] = list(dict.fromkeys(info["projects"]))[:3]
    return info


# ---------- 岗位内容分析（招呼语专属化） ----------
TECH_KEYWORDS = [
    "Java", "Spring Boot", "Spring", "MyBatis", "Spring Cloud", "微服务",
    "Python", "MySQL", "Redis", "JavaScript", "TypeScript", "Vue", "React",
    "HTML", "CSS", "Android", "Kotlin", "微信小程序", "小程序", "HarmonyOS",
    "Linux", "Docker", "Kubernetes", "Kafka", "RabbitMQ", "Elasticsearch",
    "Nginx", "Git", "Maven", "JUnit", "Selenium", "Appium", "Postman",
    "JMeter", "接口测试", "自动化测试", "单元测试", "压力测试", "测试用例",
    "数据分析", "机器学习", "深度学习", "大模型", "RAG", "Prompt",
    "大屏", "WebSocket", "JWT", "SSM",
    "AI工具", "AI应用", "Prompt", "大模型应用", "智能体", "Agent",
]
# 宽泛业务/方向词：仅命中这些不算"岗位明确技术栈"。
# 例如"负责公司软件小程序的前端维护"只算业务方向（小程序前端），未列出具体技术/框架，
# 此时应切换为"展示简历自有技术"策略，而非抄 JD 空话。真正的语言/框架/测试技术不在此列。
WEAK_TECH_WORDS = {"小程序", "微信小程序", "大屏", "WebSocket", "JWT", "接口", "API"}
# 系统学过的基础技术（课程/自学打下基础的，可称"系统学过、基础扎实"，
# 绝不可被说成"不会/没碰过"）。岗位提到这些但简历技能段没列时，归入
# base_known 而非 missed，招呼语只做积极表述，不表达学习意愿的"不会"。
BASE_TECH = {
    # 语言与基础
    "Java", "Python", "C", "C++", "JavaScript", "TypeScript",
    "HTML", "CSS", "SQL", "Linux",
    # 计算机基础课
    "算法", "数据结构", "操作系统", "计算机网络", "数据库",
    # Java 生态（系统学过 Java，框架算同生态基础）
    "Spring Boot", "Spring Cloud", "MyBatis-Plus", "SSM", "微服务",
    # AI / 数据方向（部分系统学习过，简历技能段未单列）
    "人工智能", "机器学习", "深度学习", "数据分析", "数据挖掘",
    "大模型", "LLM", "NLP", "自然语言处理", "计算机视觉",
    "RAG", "Prompt", "PyTorch", "TensorFlow",
}
DUTY_KEYWORDS = [
    "开发", "测试", "维护", "优化", "设计", "运维", "运营", "数据分析",
    "前端", "后端", "全栈", "算法", "人工智能", "研发", "架构", "接口",
]
REQ_KEYWORDS = ["本科", "大专", "硕士", "应届", "经验", "实习", "全职", "双休"]

# 软性能力（软技能）词库：name → 岗位描述/对方消息中的触发词
SOFT_KEYWORDS = [
    ("学习能力", ["学习能力", "快速学习", "学习能力强", "学习新技术", "学习新知识", "上手快", "好学", "求知", "自学", "主动学习"]),
    ("沟通协作", ["沟通能力", "沟通", "表达", "协作", "团队合作", "团队", "合作", "配合", "跨部门", "协调"]),
    ("责任心", ["责任心", "有责任心", "负责", "担当", "踏实", "敬业", "靠谱", "可靠"]),
    ("抗压能力", ["抗压", "压力", "高强度", "加班", "承受", "心理素质"]),
    ("积极主动", ["主动", "积极", "自驱", "自驱力", "内驱", "上进", "热情"]),
    ("细致严谨", ["细致", "严谨", "认真", "细心", "耐心", "注重细节", "细节"]),
    ("独立自主", ["独立", "自主", "独立开发", "独当一面", "自我驱动"]),
]


# ---------- 亮点动态显隐（按 JD 关键词门控） ----------
# 简历真实亮点是否在招呼语中展示，由对方 JD 是否提到对应关键词决定：
# 例如 JD 明确写"党员优先/政治面貌"，才启用党员身份亮点；没提就不显示，
# 避免把与岗位无关的信息硬塞进招呼语。所有亮点均来自简历原文，未激活不编造。
HIGHLIGHT_GATE = {
    "党员": {
        "labels": ["中共党员"],
        "trigger": ["党员", "政治面貌", "中共", "党组织", "党性", "党员优先", "预备党员"],
    },
    "竞赛": {
        "labels": ["华为ICT三等奖", "数学建模三等奖", "计算机设计三等奖", "校级A级大创"],
        "trigger": ["竞赛", "获奖", "奖项", "比赛", "荣誉", "大赛", "奖学金"],
    },
    "英语": {
        "labels": ["大学英语四级"],
        "trigger": ["英语", "英文", "CET", "四级", "六级", "读写", "外语"],
    },
    "团干部": {
        "labels": ["优秀团干部", "优秀团员"],
        "trigger": ["团干部", "学生干部", "学生会", "组织协调", "班委", "社团"],
    },
}


def _active_highlights(requirements):
    """扫描 JD 文本，返回按关键词激活的亮点门控标签列表（如 ['党员','竞赛']）。

    命中即激活对应亮点，未命中不启用。避免把简历亮点无差别硬塞给所有岗位。
    """
    text = (requirements or "") or ""
    active = []
    for gate, cfg in HIGHLIGHT_GATE.items():
        if any(k in text for k in cfg["trigger"]):
            active.append(gate)
    return active


def _filter_evidence(evidence, active_highlights):
    """按激活的亮点门控过滤软性能力证据：未激活的亮点证据不参与生成，杜绝硬塞。

    映射：党员→责任心证据中的党员项；竞赛/英语/团干部→学习能力/沟通协作证据中的对应项。
    采用子串匹配，兼容简历原文带括号后缀（如"大学英语四级(CET-4)"）。
    """
    if not evidence:
        return evidence
    active = set(active_highlights)
    ev = {k: list(v) for k, v in evidence.items()}
    # 党员证据（中共党员）只在 JD 提党员时保留
    if "党员" not in active:
        ev["责任心"] = [x for x in ev.get("责任心", []) if "中共党员" not in x]
    # 竞赛类证据只在 JD 提竞赛/荣誉时保留
    if "竞赛" not in active:
        comp_labels = ["华为ICT三等奖", "数学建模三等奖", "计算机设计三等奖", "校级A级大创"]
        ev["学习能力"] = [x for x in ev.get("学习能力", [])
                          if not any(c in x for c in comp_labels)]
    # 英语四级证据只在 JD 提英语时保留
    if "英语" not in active:
        ev["学习能力"] = [x for x in ev.get("学习能力", [])
                          if "大学英语四级" not in x]
    # 团干部/团员证据只在 JD 提学生干部时保留
    if "团干部" not in active:
        ev["沟通协作"] = [x for x in ev.get("沟通协作", [])
                          if not any(c in x for c in ("优秀团干部", "优秀团员"))]
    return {k: v for k, v in ev.items() if v}


def _filter_highlights(highlights, active_highlights):
    """按激活的亮点门控过滤简历亮点列表：未激活的亮点原文一律不展示。

    例：JD 未提党员 → 简历 highlights 里的"中共党员"被过滤掉，招呼语不出现。
    子串匹配，兼容"大学英语四级(CET-4)"这类带括号原文。
    """
    if not highlights:
        return []
    active = set(active_highlights)
    blocked = []
    for gate, cfg in HIGHLIGHT_GATE.items():
        if gate not in active:
            blocked.extend(cfg["labels"])
    return [h for h in highlights if not any(b in h for b in blocked)]


def _soft_labels_in(text):
    """返回文本中命中的软性能力标签列表（按词库顺序去重）。"""
    t = text or ""
    return [label for label, kws in SOFT_KEYWORDS if any(k in t for k in kws)]


def extract_jd_snippets(requirements):
    """从岗位 JD 原文抽取可直接引用的具体句子：职责句/要求句/软性要求句。

    仅做切句+词库分类，保留原文（单句截断 60 字），不改写、不补全，
    供招呼语/回复"点名具体内容"直接引用，杜绝编造与空泛套话。
    """
    text = (requirements or "").strip()
    if not text:
        return {"duty_sents": [], "req_sents": [], "soft_sents": []}
    raw = re.split(r"[。；;\n]+", text)
    sents = []
    for s in raw:
        s = s.strip().strip("，,、")
        if len(s) >= 6:
            sents.append(s)
    duty_sents, req_sents, soft_sents = [], [], []
    soft_trigger = [k for _, kws in SOFT_KEYWORDS for k in kws]
    # 薪资/福利类噪声：如 "100-120元/天"、"8-13K"、"月薪15K" 等，不应被当作职责/要求引用
    _SALARY_PATTERNS = re.compile(
        r"(\d{1,3}\s*[-~～至]\s*\d{1,3}\s*(?:元/天|元/月|元/时|元/小时|K|k|万/年|W|w))"
        r"|(\d{1,3}\s*K)"
        r"|月薪|薪资|工资|待遇|报酬|补贴",
        re.I
    )
    for s in sents:
        if _SALARY_PATTERNS.search(s):
            continue
        has_duty = any(w in s for w in DUTY_KEYWORDS)
        has_req = any(w in s for w in REQ_KEYWORDS + TECH_KEYWORDS)
        has_soft = any(k in s for k in soft_trigger)
        if has_duty and len(duty_sents) < 3:
            duty_sents.append(s[:60])
        elif has_req and len(req_sents) < 3:
            req_sents.append(s[:60])
        elif has_soft and len(soft_sents) < 3:
            soft_sents.append(s[:60])
    return {"duty_sents": duty_sents, "req_sents": req_sents, "soft_sents": soft_sents}


def analyze_job(requirements, resume_info):
    """从岗位描述中提取技术栈/职责/硬性要求/软性能力，并与简历比对。

    返回：
      matched   简历技能 ∩ 岗位文本（可放心强调"我会"）
      job_techs 岗位描述里出现的技术关键词
      missed    岗位提到、但简历技能里没有的（只能表达学习意愿，不编造"会"）
      duties    职责方向词
      reqs      硬性要求词
      soft_job      岗位要求的软性能力（如"学习能力/沟通协作"）
      soft_matched  岗位要求且简历有证据的软性能力（可声称并给出证据）
      soft_missed   岗位要求但简历无直接证据的（表达重视与意愿，不编造）
      has_jd    是否有岗位描述文本
    """
    text = requirements or ""
    tl = text.lower()
    skills = [s for s in resume_info.get("skills", []) if s]

    # 简历技能 ∩ 岗位文本
    matched = [s for s in skills if s.lower() in tl]

    # 岗位技术关键词（词边界扫描，避免子串误匹配）
    job_techs = []
    for kw in TECH_KEYWORDS:
        pat = r"(?<![A-Za-z])" + re.escape(kw) + r"(?![A-Za-z])"
        if re.search(pat, text, re.I) and kw not in job_techs:
            job_techs.append(kw)

    # 明确技术栈：剔除宽泛业务/方向词后仍非空，才算岗位列出了具体技术/框架；
    # 否则视为"无明确技术"，招呼语应展示简历自有技术而非抄 JD 空话。
    tech_explicit = [t for t in job_techs if t not in WEAK_TECH_WORDS]

    skill_lower = {s.lower() for s in skills}
    # missed：岗位提到但简历没有的技术。若该词是某已掌握技能的短语前缀
    # （如 Spring ⊂ Spring Boot），视为已覆盖，不再列为"未掌握"；但 Java 与
    # JavaScript 这类只有共享前缀、后接字符不同的不误删。
    # base_known：系统学过的基础技术（BASE_TECH），可称"基础扎实"，
    # 绝不能与"不会"混为一谈，单独返回供招呼语做积极表述。
    missed = []
    base_known = []
    for t in job_techs:
        if t.lower() in skill_lower:
            continue
        covered = False
        for s in skills:
            sl = s.lower()
            if sl.startswith(t.lower()) and len(t) < len(s) and sl[len(t)] in (" ", "-", "(", "（"):
                covered = True
                break
        if covered:
            continue
        if t in BASE_TECH:
            base_known.append(t)
        else:
            missed.append(t)

    duties = [w for w in DUTY_KEYWORDS if w in text]
    reqs = [w for w in REQ_KEYWORDS if w in text]

    # 软性能力
    soft_job = _soft_labels_in(text)
    evidence = resume_info.get("soft_evidence", {})
    soft_matched = [s for s in soft_job if evidence.get(s)]
    soft_missed = [s for s in soft_job if not evidence.get(s)]

    snippets = extract_jd_snippets(text)

    return {
        "matched": matched[:6],
        "job_techs": job_techs[:12],
        "tech_explicit": tech_explicit[:8],
        "missed": missed[:6],
        "base_known": base_known[:6],
        "duties": duties[:5],
        "reqs": reqs[:5],
        "soft_job": soft_job[:6],
        "soft_matched": soft_matched[:4],
        "soft_missed": soft_missed[:4],
        "has_jd": bool(text.strip()),
        "duty_sents": snippets["duty_sents"],
        "req_sents": snippets["req_sents"],
        "soft_sents": snippets["soft_sents"],
        # 亮点门控：按 JD 关键词激活的真实亮点标签（如 ['党员']），未激活不展示
        "active_highlights": _active_highlights(text),
    }

def is_ai_tool_role(requirements):
    """判断岗位是否以 AI 工具应用/研发为核心方向。"""
    if not requirements:
        return False
    text = requirements or ""
    ai_core_signals = [
        "AI工具" in text or "ai工具" in text.lower(),
        "Prompt" in text or "提示词" in text,
        "大模型" in text or "LLM" in text,
        "AI应用" in text or "人工智能应用" in text,
    ]
    ai_duty_signals = [
        "AI工具探索" in text or "AI工具应用" in text or "AI工具开发" in text,
        "AI使用场景" in text or "AI应用场景" in text,
        "AI工具引入" in text or "AI工具评测" in text,
    ]
    position_signals = [
        "AI工程师" in text,
        "AI助理" in text,
        "AI应用" in text,
        "智能体" in text,
    ]
    ai_count = sum(1 for s in ai_core_signals if s) + sum(1 for s in ai_duty_signals if s) + sum(1 for s in position_signals if s)
    return ai_count >= 2


def extract_ai_skills(requirements, resume_info):
    """从 JD 提取 AI 相关技能要求，从简历提取已掌握的 AI 技能，返回匹配结果。"""
    if not requirements:
        return [], [], []
    text = requirements or ""
    resume_skills = [s.lower() for s in resume_info.get("skills", []) if s]
    ai_skill_kws = [
        "AI工具", "Prompt", "大模型", "RAG", "Agent", "智能体",
        "机器学习", "深度学习", "NLP", "自然语言处理",
        "AI应用", "AI开发", "AI工程",
    ]
    ai_job_skills = []
    for kw in ai_skill_kws:
        if kw in text:
            ai_job_skills.append(kw)
    ai_matched = []
    for skill in resume_info.get("skills", []):
        sk = skill.lower()
        for jkw in ai_job_skills:
            jkw_lower = jkw.lower()
            if jkw_lower in sk or sk in jkw_lower:
                if skill not in ai_matched:
                    ai_matched.append(skill)
                break
    ai_matched_lower = [s.lower() for s in ai_matched]
    ai_missed = [s for s in ai_job_skills if not any(m.lower() in s.lower() or s.lower() in m.lower() for m in ai_matched_lower)]
    return ai_job_skills, ai_matched, ai_missed





def _soft_claim(soft_matched, soft_missed, evidence):
    """生成软性能力表述段：岗位要求 + 简历证据(有)→声称并给出证据；无证据→表达重视与意愿，不编造。"""
    parts = []
    for s in soft_matched:
        ev = "、".join(evidence.get(s, [])[:2])
        if s == "学习能力" and ev:
            parts.append(f"岗位要求学习能力强，我大学期间获{ev}，习惯快速自学新技术")
        elif s == "沟通协作" and ev:
            parts.append(f"岗位要求沟通协作，我有{ev}的协作经历")
        elif ev:
            parts.append(f"岗位要求的{s}，我有{ev}的经历")
        else:
            parts.append(f"岗位要求的{s}，这也是我的优势")
    for s in soft_missed:
        if s == "抗压能力":
            parts.append("抗压方面我心态稳定，能接受项目赶进度的高强度节奏")
        elif s == "沟通协作":
            parts.append("沟通协作方面我会积极融入团队、及时同步进度")
        elif s == "学习能力":
            parts.append("学习能力方面我会持续保持，快速吸收新知识")
        else:
            parts.append(f"{s}方面我会在工作中持续加强")
    return "；".join(parts)


# ---------- 大模型招呼语生成（方案C：LLM 为主 + 本地规则兜底） ----------
LLM_CONFIG_PATH = os.path.join(SCRIPTS_DIR, "llm_config.json")


def _load_llm_config():
    """读取 LLM 配置；api_key 优先取环境变量 LLM_API_KEY，其次 llm_config.json。

    安全：避免把云端 API Key 以明文长期留在磁盘配置文件里。
    本地模型（如 ollama，api_key="ollama"）无安全顾虑，仍可继续用配置文件。
    """
    env_key = os.environ.get("LLM_API_KEY", "").strip()
    if env_key:
        cfg = {"api_key": env_key}
        env_base = os.environ.get("LLM_BASE_URL", "").strip()
        env_model = os.environ.get("LLM_MODEL", "").strip()
        if env_base:
            cfg["base_url"] = env_base
        if env_model:
            cfg["model"] = env_model
        return cfg
    try:
        with open(LLM_CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg.get("api_key"):
            return cfg
    except Exception:
        pass
    return {}


def _llm_chat(messages, temperature=1.1, max_tokens=1600, timeout=30):
    """调用 OpenAI 兼容 /chat/completions，返回 content 字符串；失败返回 None。"""
    cfg = _load_llm_config()
    if not cfg.get("api_key"):
        return None
    base_url = (cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
    url = base_url + "/chat/completions"
    payload = {
        "model": cfg.get("model", "deepseek-chat"),
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + cfg["api_key"],
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return body["choices"][0]["message"]["content"]
    except Exception:
        return None


def _resume_brief(resume_info, active_highlights=None, direction=None):
    """把简历结构化信息压成给 LLM 的简短摘要。active_highlights 为亮点门控标签，未激活亮点不注入。

    direction：岗位方向（frontend/backend/fullstack/android/testing/unknown），
    用于按方向分组注入技能，让 LLM 针对性地展示该方向的技术。
    """
    active_highlights = active_highlights or []
    skills = "、".join(resume_info.get("skills", [])[:15]) or "（简历未提取到）"
    fe, be, other = group_skills(resume_info.get("skills", []))
    fe_str = "、".join(fe[:10]) or "（无）"
    be_str = "、".join(be[:10]) or "（无）"
    projects = "；".join(resume_info.get("projects", [])[:3]) or "（无）"
    details = "；".join(resume_info.get("project_details", [])[:6]) or ""
    highlights = _filter_highlights(resume_info.get("highlights", []), active_highlights)
    soft = {}
    for k, v in _filter_evidence(resume_info.get("soft_evidence", {}), active_highlights).items():
        if v:
            soft[k] = "、".join(v)
    soft_str = "；".join(f"{k}: {v}" for k, v in soft.items()) or "（无）"
    return {
        "姓名": resume_info.get("name", ""),
        "专业": resume_info.get("major", ""),
        "毕业年份": resume_info.get("grad_year", ""),
        "技能": skills,
        "前端技能": fe_str,
        "后端技能": be_str,
        "项目": projects,
        "量化成果": details,
        "亮点": "、".join(highlights),
        "软性能力证据": soft_str,
        "期望薪资": "4000-6000 元/月",
    }


def llm_generate_greetings(position, requirements, resume_info):
    """用大模型生成最多 6 条自然、针对性的招呼语；无 Key/失败返回 None（本地兜底）。

    性能优化：单次请求生成 6 条约 15s，改为并发 2 个请求各生成 3 条，
    总耗时接近单请求的一半。任一批失败时用另一批兜底。
    """
    if not _load_llm_config().get("api_key"):
        return None
    an = analyze_job(requirements, resume_info)
    # 岗位方向判定：从岗位名/JD 技术分析公司需要哪类人（前端/后端/全栈/测试…）
    direction = detect_direction(position, requirements)
    direction_cn = DIRECTION_CN.get(direction, "通用开发")
    # AI 工具应用岗：定制特殊提示
    _llm_ai_tool_role = is_ai_tool_role(requirements)
    _llm_ai_matched, _llm_ai_missed = [], []
    if _llm_ai_tool_role:
        _, _llm_ai_matched, _llm_ai_missed = extract_ai_skills(requirements, resume_info)
    # 岗位是否列出明确技术栈：无明确技术时 LLM 以简历真实技术为展示主体（仍由 AI 生成）
    no_explicit = not an.get("tech_explicit")
    brief = _resume_brief(resume_info, an["active_highlights"], direction=direction)
    jd_text = (requirements or "").strip() or "（无岗位描述）"

    def _build_messages(batch_hint):
        # 技术策略提示：无明确技术 → 简历技能为展示主体并绑定岗位职责方向；有明确技术 → 直接点名岗位技术要求
        tech_strategy = (
            "岗位未列出明确技术栈——请以简历技能为展示主体，结合职责方向点名技术，并对应到具体工作场景，保持针对性"
            if no_explicit else
            "岗位技术明确——直接点名岗位技术要求，并结合简历技能证明掌握"
        )
        if no_explicit:
            # 方向定制规则：无明确技术时，按岗位方向决定优先展示哪类简历技术
            direction_rule = {
                "frontend": "岗位方向为前端开发，公司需要能写页面/做交互的人：优先展示前端技能组"
                            "（HTML/CSS/JavaScript 等），以'能做页面、能维护前端'为主体；"
                            "若 JD 明确提到'后期可转后端/兼顾后端'，可再点名 Java/Spring/MySQL 展示双栈意愿，否则后端技术只作补充。",
                "backend": "岗位方向为后端开发，公司需要能写服务端/接口的人：优先展示后端技能组"
                           "（Java/Spring/MySQL 等），以'能做后端开发'为主体；前端技术只作辅助。",
                "fullstack": "岗位方向为全栈，公司需要前后端都能上手的人：应同时点名前端与后端技术，突出双栈能力。",
                "testing": "岗位方向为软件测试，公司需要能做测试/质量保障的人：结合职责方向挑选相关技术展示测试与开发理解力。",
                "android": "岗位方向为移动端开发，公司需要能做 Android 应用的人：结合职责方向挑选相关技术展示。",
            }.get(direction, "岗位方向为" + direction_cn + "，按该方向挑选最相关的简历技能展示。")
            rule7 = (
                "7)【无明确技术·展示自有技术】岗位 JD 未列出具体技术栈/框架（只提方向词如'前端维护'"
                "即视为无明确技术）。此时严禁复述岗位描述或公司介绍原文（如公司成立时间、业务介绍、"
                "'已完成软件建设''商业逻辑建设'这类句子），它们不是你的匹配点、照抄会像机器人回复；"
                "改为：点名岗位职责方向（如'前端维护''后端开发'），并从下方'简历真实信息·技能'中挑选"
                "与该方向最相关的技术主动展示（如'我掌握Java、Spring Boot''前端我能用HTML/JavaScript写页面'），"
                "每条至少点名一个岗位职责/方向词并对应展示至少两项简历技能；技术名词只能来自"
                "'简历真实信息·技能'字段，严禁凭空出现；三条之间侧重不同的技术组合。"
                + direction_rule +
                "技能挑选要轮换且兼顾整体：不要每次都只报技能列表的前几项，应结合职责方向挑选不同子集；"
                "严禁同一句技术陈述或同一句式在同一/多条消息里重复出现。"
            )
        else:
            rule7 = (
                "7)【针对性·最高要求】每条招呼语必须点名岗位 JD 中的至少一条具体内容——具体职责原文、"
                "具体要求原文或具体软性要求原文，可直接引用（加引号）或换说法复述，如'您岗位里写的负责XX模块开发'"
                "'您要求掌握XX''您提到XX能力'；岗位名、职责、技术要求、软性要求四类具体点，每条至少覆盖其中两类，"
                "三条之间侧重不同；严禁写成'贵司岗位要求相关技术/相关职责/具备一定能力'这类不点名的空话。"
            )
        sys_msg = (
            "你是一名求职顾问，为应届生撰写发给招聘方 HR 的求职招呼语。要求："
            "1) 基于岗位描述和简历真实信息突出匹配点，自然口语化，像真人主动打招呼，"
            "严禁固定模板腔（不要每句都以'您好我是XX专业XX届应届生'开头，要变化句式与角度）；"
            "2) 一次只输出 3 条风格各异、互不相同的招呼语，每条 50~90 字；严禁某一条超过 100 字；"
            "3) 严禁编造（最高优先级）：所有具体事实——项目名称、奖项名称、数字、职务头衔、"
            "技术框架的使用细节、时间地点——必须以简历信息为唯一依据，简历中没有的一律不得出现；"
            "不确定就写笼统表述（如'做过相关项目''获过竞赛奖项'），绝不虚构任何细节；"
            "以下都是简历原文没有、必须杜绝的编造示例：把'华为ICT大赛三等奖'夸大成'国赛获奖'、"
            "把'优秀团干部'写成'党支书/大创组长'、编造'Flask接口''10+张表''微服务架构部署'"
            "'连续三周12小时开发''日均UV过千'等简历里不存在的技术细节或数字；"
            "技能列表里有某技术，也只表示'学过/会用'，不得编造它用在哪个项目的具体场景；"
            "4) 简历技能里没有的技术不得写'熟练/精通/做过/实战'，最多写'系统学过基础'或'愿意快速学习'；"
            "5) 岗位点名且简历有证据的软性能力，可引用真实奖项/经历佐证；"
            "6) 只输出招呼语正文，每条一行，不要编号、不要引号、不要多余解释；"
            "{rule7}"
            "8)【亮点门控·必须遵守】简历中的亮点（党员身份、竞赛获奖、英语四级、团干部经历等）"
            "只有在岗位 JD 原文明确提到时才允许在招呼语中出现；JD 没提到就一律不得写。"
            "当前岗位已激活的亮点：{active}。不在列表中的亮点（如党员/竞赛/四级/团干部）严禁提及，"
            "JD 未提到的亮点宁可不用，也绝不硬塞，避免与岗位无关的信息喧宾夺主。"
            "9)【技术词白名单·最高优先】招呼语中出现的所有技术名词，只能来自两个来源之一："
            "① 岗位 JD 原文列出的技术；② 下方'简历真实信息'里'技能'字段列出的技术。"
            "除此之外的任何技术名词一律禁止出现——即使你觉得相关也不行，"
            "例如简历与 JD 都未出现时，严禁写'深度学习''数据分析''机器学习''课程实验''AI 开发方向'等词。"
            "10)【岗位方向锁定】必须严格围绕'岗位名称'本身撰写（如：后端开发就是后端开发），"
            "JD 中个别生僻词（如 Agent 框架、无线调优算法）只是该岗位的一项业务背景，"
            "绝不代表岗位是 AI/算法方向，严禁据此把招呼语写偏成 AI/深度学习/算法方向。"
            "{resume_warn}"
        ).format(
            rule7=rule7,
            active=("、".join(an["active_highlights"]) if an["active_highlights"] else "无（任何亮点都不得出现）"),
            resume_warn=(
                "11)【简历缺失·严禁编造】本岗位未匹配到简历信息，'技能/项目/量化成果'为空，"
                "招呼语严禁编造任何技术栈、项目、奖项或经历，只能围绕岗位 JD 原文内容与通用求职表达撰写。"
                if not resume_info.get("skills") else ""
            ),
        )
        user_msg = (
            f"岗位名称：{position or '（未提供）'}\n"
            f"岗位描述（JD）：\n{jd_text}\n\n"
            f"岗位方向判定：{direction_cn}——公司需要的是{direction_cn}方向的人，"
            f"招呼语应优先展示/点名该方向的技术与能力。"
            + (f"【AI工具应用岗】JD 核心要求是 AI 工具探索、Prompt 技巧、AI 应用落地，"
               f"招呼语应重点展示 AI 工具相关能力。简历中匹配的 AI 技能：{('、'.join(_llm_ai_matched) or '无')}；"
               f"JD 提到但简历未列的 AI 技能：{('、'.join(_llm_ai_missed) or '无')}。" if _llm_ai_tool_role else "")
            + f"\n\n"
            f"岗位技术分析：\n"
            f"- 已掌握（可放心强调）: {('、'.join(an['matched']) or '无')}\n"
            f"- 系统学过基础（可称基础扎实）: {('、'.join(an['base_known']) or '无')}\n"
            f"- 未掌握（只可表达学习意愿）: {('、'.join(an['missed']) or '无')}\n"
            f"- 职责方向: {('、'.join(an['duties']) or '无')}\n"
            f"- 技术策略: {tech_strategy}\n"
            f"- 岗位软性要求且有证据: {('、'.join(an['soft_matched']) or '无')}；"
            f"无直接证据: {('、'.join(an['soft_missed']) or '无')}\n\n"
            f"岗位职责原文（点名时可直接引用/复述）：\n{('；'.join(an['duty_sents']) or '（未识别到）')}\n"
            f"岗位要求原文（硬性/技术，可直接引用/复述）：\n{('；'.join(an['req_sents']) or '（未识别到）')}\n"
            f"岗位软性要求原文（可直接引用/复述）：\n{('；'.join(an['soft_sents']) or '（未识别到）')}\n\n"
            f"简历真实信息：\n{json.dumps(brief, ensure_ascii=False, indent=1)}\n"
        )
        if batch_hint:
            user_msg = batch_hint + "\n" + user_msg
        return [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]

    def _call(batch_hint):
        text = _llm_chat(_build_messages(batch_hint), max_tokens=1000, timeout=25)
        if not text:
            return []
        out = []
        for line in text.splitlines():
            line = line.strip().strip('"“”').lstrip("-• ").strip()
            if len(line) >= 20 and line not in out:
                out.append(line)
        return out[:3]

    if no_explicit:
        # 无明确技术：按岗位方向定制提示，前端岗突出前端技术、后端岗突出后端技术
        fe, be, _ = group_skills(resume_info.get("skills", []))
        fe_show = "、".join(fe[:4]) or "HTML/CSS/JavaScript"
        be_show = "、".join(be[:4]) or "Java/Spring/MySQL"
        if direction == "frontend":
            hints = [
                f"本批以简历前端技术为展示主体：点名{fe_show}等前端技术，结合岗位职责方向说明能直接承担的"
                "页面/交互开发工作，体现针对性；一句话内技术不要超过4项，技能组合与上/下批错开。",
                f"本批把前端技术落到具体工作场景：挑2~3项最相关的前端技术，说明你能直接负责的日常前端开发工作，"
                "突出'技术+岗位对口'；技能组合与前一批不同，避免重复句式。",
            ]
        elif direction == "backend":
            hints = [
                f"本批以简历后端技术为展示主体：点名{be_show}等后端技术，结合岗位职责方向说明能直接承担的"
                "后端/服务端开发工作，体现针对性；一句话内技术不要超过4项，技能组合与上/下批错开。",
                f"本批把后端技术落到具体工作场景：挑2~3项最相关的后端技术，说明你能直接负责的日常后端开发工作，"
                "突出'技术+岗位对口'；技能组合与前一批不同，避免重复句式。",
            ]
        elif direction == "fullstack":
            hints = [
                f"本批展示前后端双栈能力：同时点名前端{fe_show}与后端{be_show}的代表技术，"
                "说明前后端联调与独立开发都能上手；技术不超过5项。",
                f"本批侧重'全栈能独立拿下一个功能'：从前端页面到后端接口各挑1~2项技术点到，"
                "结合项目说明能完整跑通；技能组合与前一批不同。",
            ]
        else:
            hints = [
                f"本批以简历真实技术栈为展示主体：结合岗位职责方向，点名最相关技术"
                f"（前端{fe_show}、后端{be_show}），说明你到了能直接上手做什么，体现针对性；"
                "一句话内技术不要超过4项，技能组合与上/下批错开。",
                f"本批把简历技术落到具体工作场景：挑2~3项最相关的技术，结合岗位职责方向说明你能直接承担的"
                "日常开发工作，突出'技术+岗位对口'；技能组合与前一批不同，避免重复句式。",
            ]
    else:
        hints = [
            "本批请从项目实战角度切入，突出动手能力、项目成果与量化数据。",
            "本批请从学习能力与求职诚意角度切入，突出专业匹配、软性素质与成长意愿。",
        ]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        results = [f.result() for f in [ex.submit(_call, h) for h in hints]]

    cands = []
    for r in results:
        for line in r:
            if line not in cands:
                cands.append(line)
        if len(cands) >= 6:
            break
    return cands[:6] or None


def llm_followup_candidates(company, position, requirements, resume_info):
    """用大模型生成最多 4 条礼貌跟进消息；无 Key/失败返回 None（本地兜底）。

    跟进定位：轻量提醒型——不重复自我介绍（对方已看过打招呼），
    不强求回应、不给压力，真诚表达仍感兴趣并留出回旋空间。
    并发 2 个请求各生成 2 条，缩短等待。
    """
    if not _load_llm_config().get("api_key"):
        return None
    brief = _resume_brief(resume_info)
    jd_text = (requirements or "").strip() or "（无岗位描述）"

    def _build_messages(batch_hint):
        sys_msg = (
            "你是求职顾问，帮应届生写一条温和、礼貌的跟进消息。场景："
            "求职者前几天已向某岗位投递并发送过打招呼消息，但对方一直未回复，现在想轻量跟进一次。要求："
            "1) 真诚、轻量、得体，像真人礼貌催办，不卑不亢；"
            "2) 对方已看过打招呼消息，严禁以'我是XXX'开头自我介绍，不要重复学校/专业/姓名；"
            "   直接切入主题：简单说明仍对该岗位感兴趣，或询问是否有进一步沟通的机会；"
            "3) 不强求回复、不给压力，明确给对方留余地（如'若您方便''不方便就忽略''不打扰了'）；"
            "4) 紧扣岗位名，可简短提一句对岗位的兴趣，若有 JD 要点可轻点一句匹配兴趣；"
            "5) 每条 30~70 字，口语自然，句式各异；一次只输出 2 条，每条一行，不要编号/引号/解释。"
            '温和追问风格：用"方便时回复""不急着回复""随时告诉我"等措辞给对方留空间，'
            '避免"请尽快""期待您的回复"这类催促感强的表达。'
            '禁止出现的句式："我是XXX"、"我叫XXX"、"我是XX学校的学生"等自我介绍开头。'
        )
        user_msg = (
            f"公司：{company or '（未提供）'}\n"
            f"岗位名称：{position or '（未提供）'}\n"
            f"岗位描述（JD）：\n{jd_text}\n\n"
            f"简历要点：\n{json.dumps(brief, ensure_ascii=False, indent=1)}\n"
        )
        if batch_hint:
            user_msg = batch_hint + "\n" + user_msg
        return [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]

    def _call(batch_hint):
        text = _llm_chat(_build_messages(batch_hint), max_tokens=600, timeout=25)
        if not text:
            return []
        out = []
        for line in text.splitlines():
            line = line.strip().strip('"“”').lstrip("-• ").strip()
            if 10 <= len(line) <= 140 and line not in out:
                out.append(line)
        return out[:2]

    hints = [
        "本批走真诚直接路线：简短表明仍在关注该岗位、询问是否有沟通机会。",
        "本批走谦逊礼貌路线：强调理解对方忙碌、随时配合、不便可忽略。",
    ]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        results = [f.result() for f in [ex.submit(_call, h) for h in hints]]

    cands = []
    for r in results:
        for line in r:
            if line not in cands:
                cands.append(line)
        if len(cands) >= 4:
            break
    return cands[:4] or None


def build_followup_candidates(company, position, requirements, resume_info):
    """跟进消息候选：LLM 优先，本地模板兜底，返回 4 条。"""
    llm = llm_followup_candidates(company, position, requirements, resume_info)
    if llm:
        return llm

    name = resume_info.get("name") or "同学"
    pos = position or "该岗位"
    comp = company or "贵司"
    jd_hint = ""
    if requirements and len(requirements.strip()) > 6:
        an = analyze_job(requirements, resume_info)
        if an["matched"]:
            jd_hint = "，恰好在%s方面有积累" % "、".join(an["matched"][:2])
    return [
        f"您好，跟进一下之前在{comp}投递的{pos}岗位，我仍对这个机会很感兴趣。若您方便，希望能了解一下目前是否还有沟通的机会，打扰了。",
        f"老师您好，之前给贵司投递过{pos}岗位{jd_hint}。理解您比较忙，不急着回复；如果后续需要补充材料，随时告诉我，谢谢您。",
        f"您好，跟进一下之前投递的{pos}岗位。我仍然非常感兴趣，也做好了随时配合的准备。您不方便的话直接忽略就好，祝工作顺利。",
        f"您好，之前向{comp}投递了{pos}岗位。如果这个岗位后续有进展，希望有机会进一步沟通；若已暂不合适也没关系，感谢您的时间。",
    ]


def build_greeting_candidates(position, resume_info, requirements=""):
    """基于岗位详情随机组装生成多条专属招呼语候选。

    核心思路：不再套固定格式模板。把招呼语拆成独立语义段落（开场/技术匹配/
    差异学习/职责契合/项目佐证/数据成果/软性能力/结尾），每类段落有多个措辞
    变体，按岗位详情随机挑选、随机组合、随机决定段落数量，每次生成都不同。
    有岗位描述 → 随机组装 6 条互不相同的候选；无岗位描述 → 3 条通用候选。
    """
    # 方案C：大模型优先生成（自然随机、不套模板）；无 Key/失败时降级本地规则引擎
    llm_cands = llm_generate_greetings(position, requirements, resume_info)
    if llm_cands:
        return llm_cands

    import random
    rng = random.Random()
    an = analyze_job(requirements, resume_info)
    # 构造招呼语展示字段（等价于原 _reply_ctx，从简历结构化信息派生）
    _skills = resume_info.get("skills") or []
    _projects = resume_info.get("projects") or []
    _highlights = resume_info.get("highlights") or []
    _details = resume_info.get("project_details") or []
    # 简历缺失（未匹配到/提取失败）时，用 profile.json 默认值兜底，杜绝"同学/计算机"这类占位错漏
    name = resume_info.get("name") or _PROFILE.get("name", "")
    major = resume_info.get("major") or _PROFILE.get("major", "")
    year = resume_info.get("grad_year") or _PROFILE.get("grad_year", "")
    skill_str = "、".join(_skills) if _skills else _PROFILE.get("fallback_skills", "")
    proj_str = "、".join(_projects) if _projects else ""
    top_proj = _projects[0] if _projects else ""
    hl_str = "、".join(_filter_highlights(_highlights, an["active_highlights"])) if _highlights else ""
    dt_str = "、".join(_details) if _details else ""
    evidence = _filter_evidence(resume_info.get("soft_evidence", {}), an["active_highlights"])

    matched = an["matched"]; missed = an["missed"]; duties = an["duties"]
    job_techs = an["job_techs"]; soft_matched = an["soft_matched"]; soft_missed = an["soft_missed"]
    base_known = an.get("base_known", [])
    # 基于门控过滤后的证据重算软性匹配：证据被过滤的（如党员）不再算"有证据"
    soft_job = an.get("soft_job", [])
    soft_matched = [s for s in soft_job if evidence.get(s)]
    soft_missed = [s for s in soft_job if not evidence.get(s)]

    if not an["has_jd"]:
        # 无岗位描述 → 通用候选（多风格）
        return [
            f"您好，我是{name}，{major}专业{year}届应届生，求职{position}。"
            f"熟练掌握{skill_str}等技术栈，有{proj_str}等项目实战经验，"
            f"熟悉前后端联调与接口开发。{hl_str}，期待与您沟通。",
            f"您好，我是{name}，{year}届应届生。做过{proj_str}，能独立完成从设计到落地的完整流程，"
            f"技术栈覆盖{skill_str}。到岗时间灵活，很希望有机会加入贵司。",
            f"您好，我是{name}。作为应届生，我的优势是学习能力强、上手快、时间灵活；"
            f"技术上掌握{skill_str}，有{proj_str}的实战打底。期待在{position}岗位上快速成长。",
        ]

    m_str = "、".join(matched[:5]) if matched else ""
    miss_str = "、".join(missed[:3]) if missed else ""
    bk_str = "、".join(base_known[:3]) if base_known else ""
    jt_str = "、".join(job_techs[:6]) if job_techs else "相关技术"
    duty_str = "、".join(duties[:3]) if duties else "开发"
    # 岗位方向判定：从岗位名/JD 技术要求分析公司需要哪类人（前端/后端/全栈/测试…）
    direction = detect_direction(position, requirements)
    direction_cn = DIRECTION_CN.get(direction, "通用开发")
    # AI 工具应用岗识别
    _ai_tool_role = is_ai_tool_role(requirements)
    _ai_job_skills, _ai_matched, _ai_missed = ([], [], [])
    if _ai_tool_role:
        _ai_job_skills, _ai_matched, _ai_missed = extract_ai_skills(requirements, resume_info)

    # 无明确技术栈判定：岗位只提方向词（如"前端维护"）未列具体技术/框架
    no_explicit = not an.get("tech_explicit")
    # 无明确技术 → 主动展示简历自有技术（而非抄 JD 空话/公司介绍），
    # 并按岗位方向优先展示对应技术组：前端岗先报前端技术、后端岗先报后端技术
    tech_show_pool = []
    if no_explicit and skill_str:
        fe, be, _ = group_skills(_skills)
        if direction == "frontend" and fe:
            show_techs = "、".join(fe[:5])
        elif direction == "backend" and be:
            show_techs = "、".join(be[:5])
        elif direction == "fullstack":
            show_techs = "、".join((fe + be)[:5])
        else:
            show_techs = "、".join(_skills[:5])
        tech_show_pool = [
            f"贵司这个{direction_cn}岗位没细列技术栈，我先报下我掌握的：{show_techs}，和{duty_str}方向能对上",
            f"我这边{direction_cn}方向的技术底子是{show_techs}，做{duty_str}这类工作直接能上手",
            f"技术上我拿得出手的是{show_techs}，正好匹配{direction_cn}岗位{duty_str}方向的日常开发",
            f"我掌握的{show_techs}，足够支撑{direction_cn}岗位{duty_str}方向的开发需求",
        ]
    soft_seg = _soft_claim(soft_matched, soft_missed, evidence)
    soft_job_str = "、".join(soft_matched[:2] + soft_missed[:1]) or "综合素质"

    # ---- 段落词库：每类段落多个措辞变体，松散的差异化自然表达 ----
    open_pool = [
        f"您好，我是{name}，{major}专业{year}届应届生",
        f"老师您好，我是{name}，{year}届应届生，学的是{major}",
        f"您好，我是{name}，{major}专业{year}届毕业生，向您自荐{position}",
        f"我是{name}，{year}届应届生，专业{major}",
    ]

    tech_match_pool = []   # 岗位点名技术 = 简历已掌握
    if matched:
        tech_match_pool = [
            f"贵司岗位点名要的{m_str}，正好是我项目里实际用过的",
            f"看到岗位要求{m_str}，这几项我都有实战打底，不是只会理论",
            f"岗位要求里提到的{m_str}，我在校项目里都跑过、也都写熟了",
            f"您这边需要的{m_str}，恰好是我简历里最拿得出手的一批",
        ]

    # AI 技能专属池（AI 工具应用岗时高优先级展示）
    ai_skill_pool = []
    if _ai_matched and _ai_tool_role:
        ai_str = "、".join(_ai_matched[:4])
        ai_skill_pool = [
            f"您岗位要求的 AI 工具应用方向，我正好有相关经验：{ai_str}，上手很快",
            f"岗位要求对 AI 工具感兴趣，我平时也一直在研究{ai_str}这类技术",
            f"岗位提到的 AI 工具应用，我这边{ai_str}都有实际使用经验，不是只停留在概念",
        ]
    elif _ai_missed and _ai_tool_role and skill_str:
        ai_miss_str = "、".join(_ai_missed[:2])
        ai_skill_pool = [
            f"岗位要求的 AI 工具应用方向，我目前对{ai_miss_str}接触不多，"
            f"但以我的学习速度，结合{skill_str}的底子能快速跟上",
        ]

    tech_learn_pool = []   # 差异学习段：分两档
    # 档1：岗位提到且简历技能段未列、但系统学过的基础技术（base_known）
    #      → 只做积极表述"系统学过、基础扎实"，绝不说"不会/没碰过"
    if bk_str:
        tech_learn_pool = [
            f"岗位用到的{bk_str}，我在学校系统学过、基础是扎实的，具体到项目细节能很快上手",
            f"您这边要求的{bk_str}，正好是我系统学过的那部分，实战细节上手会很快",
            f"{bk_str}这几个方向我课程里都系统学过，不是零基础，进项目补细节很快",
        ]
    # 档2：真没学过的（missed）→ 极软表述，不出现"不会/没深度用过"字样，
    #      强调学习能力，且仅低概率出现，避免频繁给 HR"不会"的观感
    if missed and skill_str:
        tech_learn_pool += [
            f"岗位涉及的{miss_str}我接触得少，不过以我的学习速度，加上{skill_str}的底子，补起来很快",
            f"像{miss_str}这类我目前了解还不深，但学习能力强、肯钻研，上手不是问题",
        ]

    duty_pool = []         # 职责契合
    if duties:
        if top_proj:
            duty_pool.append(f"贵司这岗位主要做{duty_str}，我在{top_proj}里做的就是这类活")
        if proj_str:
            duty_pool.append(f"岗位职责里的{duty_str}，正好对应我{proj_str}的经历，方向很对口")
            duty_pool.append(f"看到岗位是{duty_str}方向，和我做过的事基本能对上")

    # AI 职责专属池（AI 工具应用岗时高优先级）
    ai_duty_pool = []
    if _ai_tool_role and proj_str:
        ai_duty_pool = [
            f"您岗位要做 AI 工具的应用落地，我在{proj_str}中也有类似探索经验",
            f"岗位要求的 AI 工具应用方向，我在{proj_str}里就实践过类似思路",
            f"您岗位的核心是 AI 工具应用，我之前在{proj_str}中就尝试过把 AI 工具融入工作流",
        ]
    # 通用 AI 职责池（非专属 AI 岗，但有 AI 技能匹配时）
    if _ai_matched and not _ai_tool_role:
        ai_str = "、".join(_ai_matched[:3])
        ai_duty_pool = [
            f"岗位要求的 AI 工具应用能力，我有{ai_str}的使用经验可以匹配",
        ]

    proj_pool = []
    if proj_str:
        proj_pool = [
            f"我做过{proj_str}，都是从头到尾完整跑通、能讲清楚细节的",
            f"简历里有{proj_str}，是真落地的东西，不是只停留在课堂",
            f"在校我做过{proj_str}，一个功能从设计到上线都能独立拿下来",
        ]

    data_pool = []         # 量化成果
    if dt_str:
        data_pool = [
            f"其中有拿得出手的结果，比如{dt_str}",
            f"做过的项目里也有实打实的数据，像{dt_str}",
            f"项目做到过{dt_str}，这些量化结果都能说明我不是纸上谈兵",
        ]

    soft_pool = []         # 软性能力（严谨逻辑在 _soft_claim 里，这里换外壳句式）
    if soft_seg:
        soft_pool = [
            f"岗位看重的{soft_job_str}，我也提前做了准备：{soft_seg}",
            f"您这边特别提到{soft_job_str}，这点我可以展开讲：{soft_seg}",
            f"再说软性要求，岗位提到的{soft_job_str}，我有实据支撑：{soft_seg}",
        ]

    # ---- JD 原文具体引用池：直接点名岗位职责/要求/软性要求原文，杜绝空泛套话 ----
    # 公司介绍类句子（成立时间/注册资本/业务介绍等）和薪资类噪声，不是岗位匹配点，严禁引用照抄
    def _is_nonsensical_for_citation(s):
        return any(w in s for w in ("成立于", "注册资本", "从事", "经营范围", "公司简介",
                                    "创立", "主营", "业务范围", "坐落", "位于", "集团旗下")) \
            or re.search(
                r"(\d{1,3}\s*[-~～至]\s*\d{1,3}\s*(?:元/天|元/月|元/时|元/小时|K|k|万/年|W|w))"
                r"|(\d{1,3}\s*K)|月薪|薪资|工资|待遇|报酬",
                s, re.I
            )
    duty_detail_pool = []
    if an.get("duty_sents"):
        for s in an["duty_sents"][:2]:
            if _is_nonsensical_for_citation(s):
                continue
            duty_detail_pool.append(f"您岗位职责里写的'{s}'，这类活我在项目里做过类似的")
            duty_detail_pool.append(f"看到岗位职责明确写'{s}'，跟我做过的实践对得上")
    req_detail_pool = []
    if an.get("req_sents"):
        for s in an["req_sents"][:2]:
            if _is_nonsensical_for_citation(s):
                continue
            s2 = s[2:] if s.startswith("要求") else s
            req_detail_pool.append(f"您要求'{s2}'，这个我能满足")
            req_detail_pool.append(f"贵司提到'{s2}'，我的技术底子可以覆盖")
    soft_detail_pool = []
    if an.get("soft_sents"):
        for s in an["soft_sents"][:2]:
            if _is_nonsensical_for_citation(s):
                continue
            soft_detail_pool.append(f"您特别提到'{s}'，这一点我确实有准备")

    close_pool = [
        f"很希望能有机会和您进一步聊聊",
        f"期待您的回复，也欢迎随时沟通",
        f"希望能争取到这个面试机会，谢谢您",
        f"期待与您进一步沟通，需要的话随时可以约面试",
        f"希望有机会加入贵司，为团队出一份力",
    ]

    def _pick(pool):
        return rng.choice(pool) if pool else ""

    def _assemble():
        segs = [_pick(open_pool)]
        detail_hit = False
        # 无明确技术 → 展示简历自有技术（高概率）；有明确技术 → 岗位点名技术=已掌握
        if no_explicit:
            if tech_show_pool and rng.random() < 0.9:
                segs.append(_pick(tech_show_pool))
        elif tech_match_pool and rng.random() < 0.9:
            segs.append(_pick(tech_match_pool))
        # AI 技能段：AI 工具应用岗时高优先级（0.95），其他情况低优先级（0.4）
        ai_priority = 0.95 if _ai_tool_role else 0.4
        if ai_skill_pool and rng.random() < ai_priority:
            segs.append(_pick(ai_skill_pool)); detail_hit = True
        # 差异学习段：base_known（系统学过→积极展示基础）概率略高；
        # 仅真未掌握时压低到 0.3，避免频繁给"不会"的观感
        if tech_learn_pool and rng.random() < (0.5 if base_known else 0.3):
            segs.append(_pick(tech_learn_pool))
        # AI 职责段：AI 工具应用岗时高优先级（0.85），其他情况并入职责段
        if ai_duty_pool:
            if _ai_tool_role and rng.random() < 0.85:
                segs.append(_pick(ai_duty_pool)); detail_hit = True
            elif not _ai_tool_role and duty_pool and rng.random() < 0.5:
                segs.append(_pick(duty_pool))
        elif duty_pool and rng.random() < 0.5:
            segs.append(_pick(duty_pool))
        # JD 原文具体引用段：点名具体职责/要求/软性要求原文（针对性核心，高概率）
        if duty_detail_pool and rng.random() < 0.7:
            segs.append(_pick(duty_detail_pool)); detail_hit = True
        if req_detail_pool and rng.random() < 0.7:
            segs.append(_pick(req_detail_pool)); detail_hit = True
        if soft_detail_pool and rng.random() < 0.6:
            segs.append(_pick(soft_detail_pool)); detail_hit = True
        # 项目佐证段
        if proj_pool and rng.random() < 0.75:
            segs.append(_pick(proj_pool))
        # 数据成果段
        if data_pool and rng.random() < 0.5:
            segs.append(_pick(data_pool))
        # 软性能力段
        if soft_pool and rng.random() < 0.6:
            segs.append(_pick(soft_pool))
        # 兜底保证：上面没落到任何具体点时，强制补一条（无明确技术优先补自有技术展示）
        if not detail_hit:
            if _ai_tool_role and ai_skill_pool:
                segs.append(_pick(ai_skill_pool))
            elif no_explicit and tech_show_pool:
                segs.append(_pick(tech_show_pool))
            elif duty_detail_pool:
                segs.append(_pick(duty_detail_pool))
            elif req_detail_pool:
                segs.append(_pick(req_detail_pool))
            elif soft_detail_pool:
                segs.append(_pick(soft_detail_pool))
        segs.append(_pick(close_pool))
        return "。".join(s for s in segs if s) + "。"

    cands, seen = [], set()
    for _ in range(80):
        if len(cands) >= 6:
            break
        t = _assemble()
        if t not in seen:
            seen.add(t)
            cands.append(t)
    return cands


# ---------- 针对性回复 ----------
REPLY_RULES = [
    ("self_intro", ["自我介绍", "介绍下自己", "说说自己", "了解你", "简单介绍", "介绍一下", "介绍你的情况", "简单说下你", "认识一下"]),
    ("salary", ["薪资", "工资", "薪酬", "待遇", "期望薪资", "月薪", "薪水", "多少钱", "期望多少", "要多少"]),
    ("onboard", ["到岗", "入职时间", "什么时候能上班", "何时能到岗", "什么时候可以上班", "多久能入职", "什么时候入职", "何时入职"]),
    ("skill", ["会什么", "技术栈", "哪些技术", "会哪些", "掌握哪些", "用什么语言", "会不会", "懂什么", "技术怎么样", "有...经验", "有经验吗", "经验", "能力", "技术能力", "技术栈怎么样"]),
    ("interview", ["面试", "约个时间", "线下面", "面谈", "约时间", "方便聊聊"]),
]

REPLY_TYPE_LABEL = {
    "self_intro": "自我介绍",
    "salary": "薪资期望",
    "onboard": "到岗时间",
    "skill": "技术能力",
    "interview": "约面试",
    "generic": "通用",
}


def classify_reply(reply_to):
    """根据对方消息关键词分类消息意图；无命中返回 generic 兜底。"""
    msg = reply_to or ""
    for typ, kws in REPLY_RULES:
        for kw in kws:
            if kw in msg:
                return typ
    return "generic"


def _reply_ctx(position, resume_info):
    """从简历构造回复常用字段（name/major/year/skill_str/proj_str/top_proj/hl_str/dt_str/dt_full/position）。"""
    _skills = resume_info.get("skills") or []
    _projects = resume_info.get("projects") or []
    _highlights = resume_info.get("highlights") or []
    _details = resume_info.get("project_details") or []
    # 简历缺失（未匹配到/提取失败）时，用 profile.json 默认值兜底，杜绝"同学/计算机"这类占位错漏
    name = resume_info.get("name") or _PROFILE.get("name", "")
    major = resume_info.get("major") or _PROFILE.get("major", "")
    year = resume_info.get("grad_year") or _PROFILE.get("grad_year", "")
    skill_str = "、".join(_skills) if _skills else _PROFILE.get("fallback_skills", "")
    proj_str = "、".join(_projects) if _projects else ""
    top_proj = _projects[0] if _projects else ""
    hl_str = "、".join(_highlights) if _highlights else ""
    dt_str = "、".join(_details) if _details else ""
    dt_full = _details
    return {
        "name": name, "major": major, "year": year,
        "skill_str": skill_str, "proj_str": proj_str,
        "top_proj": top_proj, "hl_str": hl_str,
        "dt_str": dt_str, "dt_full": dt_full,
        "position": position,
    }


def llm_reply_candidates(reply_to, position, requirements, resume_info, chat_type):
    """用大模型生成 4 条针对性回复；无 Key/失败返回 None（本地兜底）。"""
    if not _load_llm_config().get("api_key"):
        return None
    jd_text = (requirements or "").strip() or "（无岗位描述）"
    name = resume_info.get("name") or _PROFILE.get("name", "")
    major = resume_info.get("major") or _PROFILE.get("major", "")
    year = resume_info.get("grad_year") or _PROFILE.get("grad_year", "")
    skills_str = "、".join(resume_info.get("skills", [])[:8]) or "（简历未提取到）"
    projects_str = "、".join(resume_info.get("projects", [])[:2]) or "（简历未提取到）"
    highlights = resume_info.get("highlights", [])
    soft_ev = resume_info.get("soft_evidence", {}) or {}
    soft_parts = []
    for k, v in soft_ev.items():
        if v:
            soft_parts.append(k + "：" + ("、".join(v[:2])))
    soft_str = "; ".join(soft_parts) or "（暂无软性能力证据）"

    def _build_messages(batch_hint):
        sys_msg = (
            "你是求职顾问，帮应届生写一条回复招聘方 HR/岗位方消息的短回复。"
            "要求：\n"
            "1) 针对对方消息里的具体问题，结合简历真实信息作答；\n"
            "2) 语气自然像真人对话，不要模板腔，不要每条都重复自我介绍；\n"
            "3) 严禁编造简历里没有的任何信息（项目名、技术、奖项、数字）；\n"
            "4) 如果对方问了技术能力，点名简历中实际掌握的技术，结合项目佐证；\n"
            "5) 如果对方问了到岗/薪资等客观信息，如实回答，不夸大；\n"
            "6) 如果对方问了软性能力（如抗压/沟通/学习），引用简历中的真实证据；\n"
            "7) 每条 40~90 字，口语自然，句式各异；一次只输出 2 条，每条一行，不要编号/引号/解释。"
        )
        hl_str = ("、".join(highlights)) if highlights else "无"
        user_msg = (
            f"对方消息（请针对以下内容回复）：\n{reply_to}\n\n"
            f'岗位名称：{position or "(未提供)"}\n'
            f"岗位描述（JD）：\n{jd_text}\n\n"
            f"简历真实信息：\n"
            f"- 姓名：{name}，专业：{major}，{year}届\n"
            f"- 技能：{skills_str}\n"
            f"- 项目：{projects_str}\n"
            f"- 亮点：{hl_str}\n"
            f"- 软性能力证据：{soft_str}\n\n"
            f"岗位核心要求（从JD提炼）：{jd_text[:200]}"
        )
        if batch_hint:
            user_msg = batch_hint + "\n" + user_msg
        return [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]

    def _call(batch_hint):
        text = _llm_chat(_build_messages(batch_hint), max_tokens=800, timeout=25)
        if not text:
            return []
        out = []
        for line in text.splitlines():
            line = line.strip().strip('"“”').lstrip("-• ").strip()
            if 10 <= len(line) <= 150 and line not in out:
                out.append(line)
        return out[:2]

    hints = [
        "本批走直接回应路线：针对对方问题直接作答，语气自信自然。",
        "本批走真诚谦逊路线：回答具体问题，表达继续沟通的意愿。",
    ]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        results = [f.result() for f in [ex.submit(_call, h) for h in hints]]

    cands = []
    for r in results:
        for line in r:
            if line not in cands:
                cands.append(line)
        if len(cands) >= 4:
            break
    return cands[:4] or None


def build_reply_candidates(reply_to, position, resume_info, chat_type):
    """按消息类型 + 简历信息 + 对方消息具体诉求点生成多条风格变体（随机排序）。

    每类多条风格模板；额外解析对方消息里点名的具体技术词 / 软性能力词，
    追加"点名专项回复"，做到真正针对性回应对方回复与岗位需求。
    """
    import random
    c = _reply_ctx(position, resume_info)
    position = c["position"]
    name = c["name"]; major = c["major"]; year = c["year"]
    skill_str = c["skill_str"]; proj_str = c["proj_str"]; top_proj = c["top_proj"]
    hl_str = c["hl_str"]; dt_str = c["dt_str"]

    soft = resume_info.get("soft_evidence", {}) or {}

    def _pointed():
        """点名专项：针对对方消息里点名的技术词/软性词生成回应。"""
        msg = reply_to or ""
        pts = []
        for t in TECH_KEYWORDS:
            pat = r"(?<![A-Za-z])" + re.escape(t) + r"(?![A-Za-z])"
            if re.search(pat, msg, re.I):
                pts.append(f"关于您提到的{t}，我系统学过相关基础，并有实际项目使用经验，上手很快。")
                break
        for label in _soft_labels_in(msg):
            ev = soft.get(label)
            if ev:
                pts.append(f"您关心的{label}，我可以用{('、'.join(ev[:2]))}来证明，实际做过也扛得住。")
            else:
                pts.append(f"{label}方面我会在工作中持续投入、主动学习补强。")
            break
        return pts

    base = {
        "self_intro": [
            f"您好，我是{name}，{major}专业{year}届应届生，求职{position}。在校系统学习过{skill_str}，做过{proj_str}等项目，{hl_str}，期待与您进一步沟通。",
            f"您好，我是{name}。本科学{major}，{year}年毕业，求职方向{position}。技术栈覆盖{skill_str}，有{proj_str}的实战经历，能快速上手业务。",
            f"我是{name}，{year}届应届生。主打{position}方向，掌握{skill_str}，做过的{proj_str}让我对完整开发流程比较熟悉。{hl_str}。",
            f"您好，我是{name}。{major}专业应届生，求职{position}。除了{skill_str}，还在项目中锻炼了前后端联调和独立开发能力，期待有机会聊聊。",
            f"我是{name}，{year}年毕业。擅长{skill_str}，有{proj_str}从设计到落地的完整经历，也拿过{hl_str}，希望能匹配到{position}岗位。",
        ],
        "salary": [
            f"我的期望薪资在 4000-6000 元/月区间，作为应届生更看重成长空间和平台，具体可以沟通。",
            f"期望月薪 4000-6000 元，结合岗位职责和公司平台，具体待遇我们可以再细谈。",
            f"薪资方面我期望 4000-6000 元/月，也愿意接受公司根据能力评估的结果。",
            f"作为应届生，期望薪资 4000-6000 元，更关注技术成长和培养机会。",
        ],
        "onboard": [
            f"我是{year}届应届生，时间灵活，可以随时到岗，配合公司安排。",
            f"目前没课、时间自由，您定了时间我就能到岗。",
            f"可以尽快到岗，具体时间按公司节奏安排。",
        ],
        "skill": [
            f"我主要掌握{skill_str}，做过{proj_str}，具备独立开发能力，也熟悉前后端联调。",
            f"技术栈以{skill_str}为主，有{proj_str}实战经验，能胜任{position}相关工作。",
            f"会的技术比较集中：{skill_str}；项目上做过{proj_str}，动手能力没问题。",
            f"我系统学过{skill_str}，并通过{proj_str}练过手，学习新框架也很快。",
        ],
        "interview": [
            f"可以，您方便的时间我都可以，线上面试或线下面谈都可以。",
            f"好的，随时可以约，我时间灵活，看您方便安排。",
            f"没问题，我可以配合您的时间，线上或线下都行。",
        ],
        "generic": [
            f"好的，收到。我是{name}，{major}专业应届生，求职{position}，掌握{skill_str}，随时可以进一步沟通。",
            f"谢谢您的消息！我这边情况是：{major}专业应届生，熟悉{skill_str}，做过{proj_str}，有需要可以随时问我。",
            f"了解，我随时在线，关于我的情况或岗位相关问题都可以直接问我。",
            f"您好，我是{name}，{year}届{major}专业应届生，求职{position}，有{skill_str}的实战经验，做过{proj_str}等项目，期待与您进一步沟通。",
        ],
    }

    cands = list(base.get(chat_type, base["generic"]))
    if dt_str and chat_type == "self_intro":
        cands.append(f"您好，我是{name}，{major}专业应届生。做过{proj_str}，其中{dt_str}，对{position}方向很有热情，希望有机会深入沟通。")
    # 点名专项回复：针对对方消息里点名的技术词/软性词生成回应，追加到候选末尾
    pointed = _pointed()
    if pointed:
        cands.extend(pointed)
    random.shuffle(cands)
    return cands[:4]


def build_reply(reply_to, position, resume_info, chat_type):
    """按消息类型 + 简历信息生成一条针对性回复（取随机候选第一条）。"""
    cands = build_reply_candidates(reply_to, position, resume_info, chat_type)
    return cands[0]


def process_reply(company, position, reply_to, requirements=""):
    """生成针对性回复，返回结果 dict（含多风格候选列表 replies）。"""
    # 简历匹配 + 信息提取
    matched, _ = resume_matcher.match_resume(position, rebuild=False)
    resume_path = matched[0]["path"] if matched else None
    is_fallback = bool(matched and matched[0].get("fallback"))
    if not resume_path:
        resume_note = "未匹配到简历，回复基于通用信息生成，建议人工核对后发送"
    elif is_fallback:
        resume_note = "未匹配到对口岗位简历，已用通用简历兜底；项目信息可能与岗位方向有偏差，建议人工确认"
    else:
        resume_note = ""
    resume_info = extract_resume_info(resume_path) if resume_path else {}

    chat_type = classify_reply(reply_to)
    # LLM 优先生成，无 Key/失败时降级本地模板
    replies = llm_reply_candidates(reply_to, position, requirements, resume_info, chat_type)
    if not replies:
        replies = build_reply_candidates(reply_to, position, resume_info, chat_type)

    # 对方消息里点名的关注点（供前端展示"对方关注"）
    msg = reply_to or ""
    asked_techs = []
    for t in TECH_KEYWORDS:
        pat = r"(?<![A-Za-z])" + re.escape(t) + r"(?![A-Za-z])"
        if re.search(pat, msg, re.I) and t not in asked_techs:
            asked_techs.append(t)
    asked_soft = _soft_labels_in(msg)

    return {
        "ok": True,
        "type": chat_type,
        "type_label": REPLY_TYPE_LABEL.get(chat_type, "通用"),
        "reply_to": reply_to,
        "reply": replies[0],
        "replies": replies,
        "count": len(replies),
        "asked_techs": asked_techs[:3],
        "asked_soft": asked_soft[:3],
        "resume_note": resume_note,
    }


def search_web(query, max_results=5):
    """Bing 搜索，返回结果摘要文本列表。"""
    url = "https://www.bing.com/search?q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return []
    # 提取结果摘要文本（<p> 标签），过滤导航噪音
    noise = ["跳至内容", "辅助功能", "反馈", "隐私", "使用条款"]
    results = []
    for m in re.finditer(r"<p[^>]*>(.*?)</p>", html, re.S):
        snippet = re.sub(r"<[^>]+>", "", m.group(1))
        snippet = re.sub(r"&[a-z]+;", " ", snippet)
        snippet = re.sub(r"\s+", " ", snippet).strip()
        if snippet and len(snippet) > 20 and not any(n in snippet for n in noise):
            results.append(snippet)
    return results[:max_results]


_company_cache = {}
_COMPANY_CACHE_TTL = 86400  # 24 小时


def check_company(company):
    """公司查验：硬性风险 + 软性口碑，返回评分与摘要。

    带 TTL 缓存（24h）：同一公司名在缓存有效期内不重复发起网络检索。
    评分对齐 SKILL.md：硬性风险满分 60、软性口碑满分 40，合计 100；
    命中「失信/被执行」或「严重拖欠工资」一票否决（0 分，不建议投递）。
    """
    import time
    import random
    now = time.time()
    cached = _company_cache.get(company)
    if cached and (now - cached["_ts"]) < _COMPANY_CACHE_TTL:
        return {k: v for k, v in cached.items() if k != "_ts"}

    # 企查查/天眼查 API 优先
    api_result = mcp_bridge.check_company_risk(company)
    if api_result is not None:
        api_veto = api_result.get("veto", False)
        api_keys = api_result.get("risk_keys", [])
        api_details = api_result.get("risk_details", [])
        api_score_hint = api_result.get("score_hint", 36)
        api_note = api_result.get("note", "")
    else:
        api_veto = False
        api_keys = []
        api_details = []
        api_score_hint = 36
        api_note = ""

    # 硬性风险：API 数据 + Bing 关键词兜底
    risk_hits = list(api_keys)
    risk_snippets = [d["content"] for d in api_details]
    if not api_keys:
        for q in [f'"{company}" 失信 经营异常', f'"{company}" 诉讼 处罚']:
            for s in search_web(q):
                risk_snippets.append(s)
                for kw in RISK_KEYWORDS:
                    if kw in s:
                        risk_hits.append(kw)
        risk_hits = list(dict.fromkeys(risk_hits))

    # 软性口碑：Bing 关键词
    rep_hits = []
    rep_snippets = []
    if not api_keys:
        for q in [f'"{company}" 员工 评价 加班', f'"{company}" 口碑 离职']:
            for s in search_web(q):
                rep_snippets.append(s)
                for kw in REPUTATION_KEYWORDS:
                    if kw in s:
                        rep_hits.append(kw)
    rep_hits = list(dict.fromkeys(rep_hits))

    # 一票否决
    veto = any(kw in risk_hits for kw in ["失信", "被执行"]) or "拖欠工资" in rep_hits
    if api_veto:
        veto = True

    # 硬性风险评分（满分 60）
    if veto:
        risk_score = 0
        risk_summary = "命中失信被执行人/严重拖欠工资，一票否决"
    elif api_details:
        risk_score = api_score_hint
        risk_summary = "API 数据：%s" % ("、".join(api_keys)) if api_keys else "API 数据：未发现明显风险"
    elif risk_hits:
        risk_score = max(0, 60 - len(risk_hits) * 10)
        risk_summary = "检索到风险关键词：%s" % "、".join(risk_hits)
    elif risk_snippets:
        risk_score = 60
        risk_summary = "未检索到失信/经营异常/诉讼等硬性风险"
    else:
        risk_score = 36
        risk_summary = "公司查验未返回有效结果，按中性处理（公开信息覆盖度有限）"

    # 软性口碑评分（满分 40）
    if veto:
        rep_score = 0
        rep_summary = "一票否决，口碑维度同步归零"
    elif rep_hits:
        rep_score = max(0, 40 - len(rep_hits) * 8)
        rep_summary = "检索到负面口碑关键词：%s" % "、".join(rep_hits)
    elif rep_snippets:
        rep_score = 40
        rep_summary = "未检索到明确负面口碑，按中性偏正面处理"
    else:
        rep_score = 24
        rep_summary = "未检索到员工口碑信息，按中性处理"

    score = risk_score + rep_score
    if veto or score < 60:
        advice = "不建议投递"
    elif score >= 75:
        advice = "建议投递"
    else:
        advice = "谨慎投递"

    result = {
        "score": score,
        "advice": advice,
        "risk_summary": risk_summary,
        "reputation_summary": rep_summary,
        "risk_hits": risk_hits,
        "reputation_hits": rep_hits,
        "api_source": api_result.get("source", "") if api_result else "",
    }
    _company_cache[company] = {**result, "_ts": now}
    return result



def process(company, position, requirements=""):
    """完整投递流程，返回结果 dict。"""
    # 1. 简历匹配
    matched, index = resume_matcher.match_resume(position, rebuild=False)
    resume_path = matched[0]["path"] if matched else None
    resume_name = os.path.basename(resume_path) if resume_path else ""
    is_fallback = bool(matched and matched[0].get("fallback"))
    if not resume_path:
        resume_note = "未匹配到简历，招呼语为通用模板、缺少项目佐证，建议人工补充后发送"
    elif is_fallback:
        resume_note = f"未匹配到对口岗位简历，已用通用简历「{resume_name}」兜底；项目信息可能与岗位方向有偏差，建议人工确认"
    else:
        resume_note = ""

    # 2. 简历信息提取
    resume_info = extract_resume_info(resume_path) if resume_path else {}

    # 3. 公司查验
    check = check_company(company)

    # 4. 岗位内容分析 + 专属招呼语生成
    job_an = analyze_job(requirements, resume_info)
    greetings = build_greeting_candidates(position, resume_info, requirements)
    greeting = greetings[0]

    # 5. 写台账（线程安全：多线程并发写 Excel 需加锁）
    try:
        with _ledger_lock:
            ledger.add_record(
                company=company,
                position=position,
                score=check["score"],
                advice=check["advice"],
                greeting=greeting,
                resume=resume_name,
                risk=check["risk_summary"],
                reputation=check["reputation_summary"],
            )
        ledger_ok = True
    except Exception as e:
        ledger_ok = False
        ledger_err = "台账写入失败（详见服务端日志）"
        sys.stderr.write("[ERROR] ledger: %s\n" % e)

    # 6. 生成报告
    try:
        report_path = report_gen.generate_report(
            company=company,
            position=position,
            score=check["score"],
            advice=check["advice"],
            greeting=greeting,
            risk=check["risk_summary"],
            reputation=check["reputation_summary"],
            resume=resume_name,
        )
        report_ok = True
    except Exception:
        report_ok = False
        report_path = ""

    return {
        "ok": True,
        "company": company,
        "position": position,
        "score": check["score"],
        "advice": check["advice"],
        "risk_summary": check["risk_summary"],
        "reputation_summary": check["reputation_summary"],
        "resume": resume_name,
        "greeting": greeting,
        "greetings": greetings,
        "job_analysis": {
            "matched": job_an["matched"],
            "job_techs": job_an["job_techs"],
            "missed": job_an["missed"],
            "duties": job_an["duties"],
            "soft_job": job_an["soft_job"],
            "soft_matched": job_an["soft_matched"],
            "soft_missed": job_an["soft_missed"],
            "active_highlights": job_an.get("active_highlights", []),
        },
        "ledger_ok": ledger_ok,
        "report_ok": report_ok,
        "report_path": report_path,
        "ledger_err": ledger_err if not ledger_ok else "",
        "resume_note": resume_note,
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        # 安全：不再设置 Access-Control-Allow-Origin: *。
        # 油猴脚本经 GM_xmlhttpRequest 发起请求，不受 CORS 限制；
        # mobile.html 与接口同源，亦无需 CORS。移除后可阻止其他网站跨站读取简历数据。
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_err(self, code, exc, hint="服务内部错误，请查看服务端日志"):
        """安全错误响应：完整异常仅写入服务端日志，客户端只返回脱敏文案，避免泄露路径/堆栈。"""
        sys.stderr.write("[ERROR] %s %s: %s\n" % (datetime.now().strftime("%H:%M:%S"), self.path, exc))
        self._send(code, {"ok": False, "error": hint})

    def do_OPTIONS(self):
        # 不回写 CORS 允许头，从而阻断跨站预检后的实际请求。
        self._send(200, {})

    def do_GET(self):
        """GET 路由：/status 返回状态，/mobile 返回手机端页面，根路径返回状态页。"""
        if self.path in ("/status", "/status/"):
            ips = get_lan_ips()
            body = json.dumps(
                {"ok": True, "port": PORT, "ips": ips},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            # 安全：/status 同样不开放跨站访问，避免泄露内网 IP 与端口
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        # 手机端页面（独立 HTML 文件，不内嵌）
        if self.path in ("/mobile", "/mobile/", "/"):
            html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mobile.html")
            if os.path.exists(html_path):
                with open(html_path, "rb") as hf:
                    body = hf.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                # 开启鉴权时下发 HttpOnly cookie，供同源 mobile.html 的 fetch 自动携带
                if REQUIRE_AUTH:
                    self.send_header("Set-Cookie", "job_token=%s; HttpOnly; SameSite=Strict; Path=/" % AUTH_TOKEN)
                self.end_headers()
                self.wfile.write(body)
                return

        body = (
            "<html><head><meta charset='utf-8'><title>求职投递助手 · 本地服务</title></head>"
            "<body style='font-family:Microsoft YaHei,sans-serif;padding:40px;'>"
            "<h2>求职投递助手 · 本地服务运行中</h2>"
            "<p>服务正常，端口 8765。</p>"
            "<p>手机访问：在手机浏览器打开下面地址（同一 WiFi 下）</p>"
            "<ol>"
            "<li>点击页面右上角绿色「生成招呼语」按钮</li>"
            "<li>手机端使用：Safari 打开 <code>http://&lt;电脑IP&gt;:8765/mobile</code></li>"
            "</ol>"
            "<p style='color:#999;'>本页面仅用于确认服务状态，关闭本窗口即停止服务。</p>"
            "</body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        # 安全：开启 LAN 或 REQUIRE_AUTH 时，所有 /api/* 必须携带有效令牌
        if not _check_auth(self):
            self._send(401, {"ok": False, "error": "未授权：缺少或无效的令牌"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw)
        except Exception as e:
            self._send_err(400, e, "请求解析失败")
            return

        if self.path == "/api/greet":
            # 轻量生成招呼语：不查验公司、不写台账、不生成报告（手机端快速模式）
            position = (data.get("position") or "").strip()
            requirements = (data.get("requirements") or "").strip()
            if not position:
                self._send(400, {"ok": False, "error": "缺少岗位名"})
                return
            try:
                matched, _ = resume_matcher.match_resume(position, rebuild=False)
                resume_path = matched[0]["path"] if matched else None
                is_fallback = bool(matched and matched[0].get("fallback"))
                if not resume_path:
                    resume_note = "未匹配到简历，招呼语为通用模板、缺少项目佐证，建议人工补充后发送"
                elif is_fallback:
                    resume_note = "未匹配到对口岗位简历，已用通用简历兜底；项目信息可能与岗位方向有偏差，建议人工确认"
                else:
                    resume_note = ""
                resume_info = extract_resume_info(resume_path) if resume_path else {}
                job_an = analyze_job(requirements, resume_info)
                greetings = build_greeting_candidates(position, resume_info, requirements)
                self._send(200, {
                    "ok": True,
                    "position": position,
                    "greeting": greetings[0],
                    "greetings": greetings,
                    "job_analysis": {
                        "matched": job_an["matched"],
                        "job_techs": job_an["job_techs"],
                        "missed": job_an["missed"],
                        "duties": job_an["duties"],
                        "soft_job": job_an["soft_job"],
                        "soft_matched": job_an["soft_matched"],
                        "soft_missed": job_an["soft_missed"],
                        "active_highlights": job_an.get("active_highlights", []),
                    },
                    "resume": os.path.basename(resume_path) if resume_path else "",
                    "resume_note": resume_note,
                })
            except Exception as e:
                self._send_err(500, e)
            return

        if self.path == "/api/followup":
            # 追加跟进：对未回复打招呼的职位生成礼貌跟进消息
            company = (data.get("company") or "").strip()
            position = (data.get("position") or "").strip()
            requirements = (data.get("requirements") or "").strip()
            if not position:
                self._send(400, {"ok": False, "error": "缺少岗位名"})
                return
            try:
                matched, _ = resume_matcher.match_resume(position, rebuild=False)
                resume_path = matched[0]["path"] if matched else None
                resume_info = extract_resume_info(resume_path) if resume_path else {}
                followups = build_followup_candidates(company, position, requirements, resume_info)
                self._send(200, {
                    "ok": True,
                    "company": company,
                    "position": position,
                    "followup": followups[0],
                    "followups": followups,
                    "count": len(followups),
                })
            except Exception as e:
                self._send_err(500, e)
            return

        if self.path == "/api/reply":
            company = (data.get("company") or "").strip()
            position = (data.get("position") or "").strip()
            reply_to = (data.get("reply_to") or "").strip()
            requirements = (data.get("requirements") or "").strip()
            if not position or not reply_to:
                self._send(400, {"ok": False, "error": "缺少岗位名或对方消息"})
                return
            try:
                result = process_reply(company, position, reply_to, requirements)
                self._send(200, result)
            except Exception as e:
                self._send_err(500, e)
            return

        if self.path == "/api/greet_image":
            # 图片生成招呼语：接收岗位截图(base64) → OCR → 提取字段 → 生成专属招呼语
            b64 = (data.get("image_base64") or "").strip()
            ext = (data.get("image_ext") or "png").strip().lower()
            if not b64:
                self._send(400, {"ok": False, "error": "缺少图片数据"})
                return
            try:
                # 1. OCR + 字段提取（线程安全：OCR 模型加载/推理需加锁防并发冲突）
                with _ocr_lock:
                    fields = image_ocr.process_image(b64, ext)
                company = (data.get("company") or fields["company"] or "").strip()
                position = (data.get("position") or fields["position"] or "").strip()
                requirements = (data.get("requirements") or fields["requirements"] or "").strip()

                # 2. 岗位名兜底：从岗位描述文本再找一次
                if not position:
                    m = re.search(
                        r"([\u4e00-\u9fa5A-Za-z+]{2,14}(?:开发工程师|研发工程师|工程师|开发|实习|测试|运维|前端|后端|运营|设计师|助理))",
                        requirements,
                    )
                    if m:
                        position = m.group(1)
                if not position:
                    position = "该岗位"

                # 3. 简历匹配 + 专属招呼语
                matched, _ = resume_matcher.match_resume(position, rebuild=False)
                resume_path = matched[0]["path"] if matched else None
                is_fallback = bool(matched and matched[0].get("fallback"))
                if not resume_path:
                    resume_note = "未匹配到简历，招呼语为通用模板、缺少项目佐证，建议人工补充后发送"
                elif is_fallback:
                    resume_note = "未匹配到对口岗位简历，已用通用简历兜底；项目信息可能与岗位方向有偏差，建议人工确认"
                else:
                    resume_note = ""
                resume_info = extract_resume_info(resume_path) if resume_path else {}
                job_an = analyze_job(requirements, resume_info)
                greetings = build_greeting_candidates(position, resume_info, requirements)

                self._send(200, {
                    "ok": True,
                    "company": company,
                    "position": position,
                    "salary": fields["salary"],
                    "requirements": requirements,
                    "ocr_text": fields["ocr_text"],
                    "greeting": greetings[0],
                    "greetings": greetings,
                    "job_analysis": {
                        "matched": job_an["matched"],
                        "job_techs": job_an["job_techs"],
                        "missed": job_an["missed"],
                        "duties": job_an["duties"],
                        "soft_job": job_an["soft_job"],
                        "soft_matched": job_an["soft_matched"],
                        "soft_missed": job_an["soft_missed"],
                        "active_highlights": job_an.get("active_highlights", []),
                    },
                    "resume": os.path.basename(resume_path) if resume_path else "",
                    "note": "岗位名识别失败，已用占位" if position == "该岗位" else "",
                    "resume_note": resume_note,
                })
            except Exception as e:
                self._send_err(500, e)
            return

        if self.path == "/api/generate":
            company = (data.get("company") or "").strip()
            position = (data.get("position") or "").strip()
            requirements = (data.get("requirements") or "").strip()
            if not company or not position:
                self._send(400, {"ok": False, "error": "缺少公司名或岗位名"})
                return
            try:
                result = process(company, position, requirements)
                self._send(200, result)
            except Exception as e:
                self._send_err(500, e)
            return

        self._send(404, {"ok": False, "error": "not found"})

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))


class _ReuseHTTPServer(ThreadingHTTPServer):
    """多线程处理并发请求，允许端口复用，避免快速重启时报 'address already in use'。"""
    allow_reuse_address = True


def main():
    mcp_bridge.init_bridge()
    ips = get_lan_ips()
    print("=" * 50)
    print("求职投递助手 · 本地服务")
    bind_desc = "0.0.0.0（局域网，需令牌）" if ALLOW_LAN else "127.0.0.1（仅本机）"
    print(f"监听地址：http://{HOST}:{PORT}  [{bind_desc}]")
    if REQUIRE_AUTH:
        print("鉴权：已开启（令牌见 data/.auth_token 或环境变量 JOB_TOKEN）")
    else:
        print("鉴权：未开启（仅本机回环，无需令牌）")
    if ALLOW_LAN:
        for ip in ips:
            print(f"手机访问：http://{ip}:{PORT}/mobile   （手机与本机需在同一 WiFi，需令牌）")
    print("按 Ctrl+C 停止服务")
    print("=" * 50)
    server = _ReuseHTTPServer((HOST, PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        server.server_close()


if __name__ == "__main__":
    main()
