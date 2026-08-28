# -*- coding: utf-8 -*-
"""
resume_matcher.py - 简历库索引与岗位匹配
扫描桌面简历文件，建立索引，按岗位名自动匹配对应简历。
"""
import argparse
import json
import os
import re
import sys

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(SKILL_ROOT, "data")
INDEX_PATH = os.path.join(DATA_DIR, "resume_index.json")

# 简历搜索目录（桌面）
RESUME_DIRS = [
    os.path.join(os.path.expanduser("~"), "Desktop"),
]

# 简历文件命名模式：左惠君_岗位_简历.docx / 左惠君-岗位.docx / 左惠君_岗位_简历.pdf
RESUME_PATTERNS = [
    re.compile(r"左惠君[_-](.+?)[_-]简历\.(docx|pdf)$", re.IGNORECASE),
    re.compile(r"左惠君[_-](.+?)\.(docx|pdf)$", re.IGNORECASE),
    re.compile(r"左惠君简历\.(docx|pdf)$", re.IGNORECASE),
]

# 岗位关键词归一化映射（用于模糊匹配）
POSITION_KEYWORDS = {
    "java": ["java", "java开发", "java开发工程师"],
    "android": ["android", "安卓", "android开发"],
    "全栈": ["全栈", "fullstack", "full stack"],
    "ai应用": ["ai应用", "ai应用开发", "ai应用开发工程师"],
    "ai": ["ai", "人工智能", "ai训练", "ai训练师", "数据标注"],
    "软件测试": ["软件测试", "测试", "qa", "测试工程师"],
    "运维": ["运维", "it技术支持", "it技术"],
    "实施": ["实施", "实施工程师", "售前", "售前技术支持"],
    "政府": ["政府", "国企", "信息化"],
    "游戏": ["游戏", "游戏开发"],
    "数据标注": ["数据标注", "标注"],
    "前端": ["前端", "web前端"],
    "后端": ["后端", "服务端"],
    "算法": ["算法", "机器学习", "深度学习"],
    "通用": ["我的简历", "通用"],
}

# 简历岗位白名单：提取的岗位名必须命中以下任一关键词才视为简历
RESUME_POSITION_WHITELIST = [
    "java", "android", "安卓", "全栈", "fullstack", "ai应用", "ai训练",
    "人工智能", "软件测试", "测试", "qa", "运维", "it技术支持", "技术支持",
    "实施", "售前", "政府", "国企", "信息化", "游戏", "数据标注", "标注",
    "前端", "后端", "算法", "机器学习", "深度学习", "软件", "我的简历", "通用",
]

# 未命中任何具体方向时的通用开发简历兜底（技术覆盖面广、普适性强）
FALLBACK_POSITIONS = ["全栈开发工程师", "Java开发工程师"]

# 通用技术岗特征词：岗位名只含这些宽泛词（未归到具体方向）时触发兜底
GENERIC_JOB_WORDS = ["软件", "技术", "开发", "实习", "工程师", "程序员", "研发"]


def find_resume_files():
    """扫描桌面，收集所有简历文件路径（按岗位白名单过滤）。"""
    found = []
    for base in RESUME_DIRS:
        if not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            full = os.path.join(base, name)
            if not os.path.isfile(full):
                continue
            if not re.search(r"\.(docx|pdf)$", name, re.IGNORECASE):
                continue
            if "简历" not in name and "左惠君" not in name:
                continue
            pos = extract_position(name)
            if pos is None:
                continue
            # 岗位名必须命中白名单才视为简历
            pl = pos.lower()
            if not any(kw in pl for kw in RESUME_POSITION_WHITELIST):
                continue
            found.append(full)
    return found


def extract_position(filename):
    """从文件名提取岗位名。"""
    base = os.path.basename(filename)
    for pat in RESUME_PATTERNS:
        m = pat.search(base)
        if m:
            return m.group(1).strip()
    return None


def build_index(rebuild=False):
    """建立/读取简历索引。"""
    if not rebuild and os.path.exists(INDEX_PATH):
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            return json.load(f)

    files = find_resume_files()
    index = []
    for f in files:
        pos = extract_position(f)
        index.append({
            "path": f,
            "filename": os.path.basename(f),
            "position": pos or "通用",
        })

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    return index


def normalize_position(position):
    """将用户输入的岗位名归一化为标准岗位键。"""
    p = position.lower().strip()
    for key, keywords in POSITION_KEYWORDS.items():
        for kw in keywords:
            if kw in p:
                return key
    return None


def match_resume(position, rebuild=False):
    """按岗位名匹配简历，返回匹配结果。"""
    index = build_index(rebuild)
    norm = normalize_position(position)

    # 1. 精确匹配：简历岗位名包含用户岗位名，或用户岗位名包含简历岗位名
    exact = []
    for item in index:
        rp = (item["position"] or "").lower()
        pp = position.lower()
        if rp and (rp in pp or pp in rp):
            exact.append(item)

    # 2. 关键词匹配：归一化岗位键一致
    keyword = []
    if norm:
        for item in index:
            rp = (item["position"] or "").lower()
            for kw in POSITION_KEYWORDS.get(norm, []):
                if kw in rp:
                    keyword.append(item)
                    break

    # 合并去重，精确优先
    seen = set()
    result = []
    for item in exact + keyword:
        if item["path"] not in seen:
            seen.add(item["path"])
            result.append(item)

    # 3. 通用技术岗兜底：岗位名未命中任何具体方向（仅含软件/技术/开发/实习等
    #    宽泛词，如"软件类技术实习生"），用覆盖面最全的通用开发简历兜底
    #    （全栈 > Java），并给命中项标记 fallback=True 供上层做降级提示。
    if not result and any(w in position.lower() for w in GENERIC_JOB_WORDS):
        for fb in FALLBACK_POSITIONS:
            for item in index:
                if item["position"] == fb:
                    _it = dict(item)
                    _it["fallback"] = True
                    result.append(_it)
                    break
            if result:
                break

    # 排序：规范命名（_简历）优先 > docx 优先于 pdf > 文件名
    def sort_key(item):
        fn = item["filename"]
        is_standard = 0 if "_简历" in fn else 1
        is_docx = 0 if fn.lower().endswith(".docx") else 1
        return (is_standard, is_docx, fn)

    result.sort(key=sort_key)
    return result, index


def main():
    parser = argparse.ArgumentParser(description="简历库索引与岗位匹配")
    parser.add_argument("--position", help="投递岗位名")
    parser.add_argument("--rebuild", action="store_true", help="强制重建索引")
    parser.add_argument("--list", action="store_true", help="列出简历库")
    args = parser.parse_args()

    if args.list:
        index = build_index(args.rebuild)
        print("简历库索引：")
        for item in index:
            print(f"  [{item['position']}] {item['filename']}")
        return

    if not args.position:
        print("请提供 --position 岗位名")
        sys.exit(1)

    result, index = match_resume(args.position, args.rebuild)
    if result:
        print(f"岗位「{args.position}」匹配到 {len(result)} 份简历：")
        for item in result:
            print(f"  [{item['position']}] {item['path']}")
    else:
        print(f"岗位「{args.position}」未匹配到简历。简历库共 {len(index)} 份：")
        for item in index:
            print(f"  [{item['position']}] {item['filename']}")


if __name__ == "__main__":
    main()
