# -*- coding: utf-8 -*-
"""
image_ocr.py - 岗位截图 OCR 识别与字段提取
用 RapidOCR(PP-OCRv4, 中英文) 识别岗位长截图，再从 OCR 文本中启发式提取
公司名 / 岗位名 / 薪资 / 岗位描述，供招呼语生成使用。

依赖：pip install rapidocr_onnxruntime
"""
import os
import re
import shutil
import tempfile


def ocr_image(image_path):
    """OCR 识别图片，返回文本行列表（按从上到下、从左到右排序）。

    长图（竖屏长截图）由 RapidOCR 内部自动切块处理。
    首次调用会加载模型，耗时约 1-2s，后续调用快速。
    """
    from rapidocr_onnxruntime import RapidOCR

    # 全局复用引擎，避免重复加载模型
    if not hasattr(ocr_image, "_engine"):
        ocr_image._engine = RapidOCR()
    engine = ocr_image._engine

    result, _ = engine(image_path)
    if not result:
        return []
    # result: [[box, text, score], ...]，box 为四点坐标
    lines = []
    for item in result:
        box, text, _score = item[0], item[1], item[2]
        if not text or not text.strip():
            continue
        # 取框的顶部中心 y 与左侧 x 用于排序
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        cy = sum(ys) / len(ys)
        cx = sum(xs) / len(xs)
        lines.append({"text": text.strip(), "y": cy, "x": cx})
    # 按行排序：y 接近视为同一行（阈值取相邻行距中位数的 60%，兼顾长图/短图）
    if not lines:
        return []
    lines.sort(key=lambda l: l["y"])
    # 相邻 y 差的中位数，作为行距基准
    diffs = [lines[i + 1]["y"] - lines[i]["y"] for i in range(len(lines) - 1) if lines[i + 1]["y"] > lines[i]["y"]]
    if diffs:
        diffs.sort()
        med = diffs[len(diffs) // 2]
        threshold = max(min(med * 0.6, 40.0), 8.0)
    else:
        threshold = 12.0
    rows = []
    for line in lines:
        placed = False
        for row in rows:
            if abs(row["y"] - line["y"]) <= threshold:
                row["items"].append(line)
                placed = True
                break
        if not placed:
            rows.append({"y": line["y"], "items": [line]})
    ordered = []
    for row in sorted(rows, key=lambda r: r["y"]):
        row_text = "".join(it["text"] for it in sorted(row["items"], key=lambda it: it["x"]))
        ordered.append(row_text)
    return ordered


# ---------- 岗位字段提取 ----------
POSITION_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9+]{1,16}"
    r"(?:开发工程师|研发工程师|工程师|开发|实习生|实习|测试开发|测试|运维|前端|后端|"
    r"算法工程师|AI工程师|人工智能|数据分析师|产品经理|运营|设计师|程序员|架构师|助理))"
)
COMPANY_SUFFIX = ("公司", "科技", "网络", "信息", "集团", "有限", "工作室", "事务所", "银行", "软件")
SALARY_RE = re.compile(r"(\d{1,3})\s*[-~～至]\s*(\d{1,3})\s*K", re.I)
SALARY_RE2 = re.compile(r"(\d{1,3})K", re.I)
TAG_WORDS = ("已认证", "认证", "本周", "今日", "急招", "发布", "回复", "沟通", "感兴趣", "BOSS", "打招呼", "看过")
CITY_RE = re.compile(r"(厦门|福州|泉州|北京|上海|广州|深圳|杭州|南京|成都|武汉|长沙|苏州|无锡|宁波|东莞|佛山|西安|郑州|济南|青岛|合肥|昆明|南昌|南宁|贵阳|海口|三亚|天津|重庆|石家庄|太原|沈阳|长春|哈尔滨|兰州|西宁|银川|乌鲁木齐|拉萨|呼和浩特|大连|烟台|珠海|汕头|湛江)")


def _clean(text):
    """清理 OCR 常见噪声。"""
    text = text.replace("|", "").replace("·", " ").replace("•", " ").replace("●", " ")
    # 全角/半角统一
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_job_fields(lines):
    """从 OCR 文本行中提取岗位相关字段。

    返回:
      company      公司名（建议值，可能为空）
      position     岗位名（建议值，可能为空）
      salary       薪资区间（如 "8-13K"，可能为空）
      requirements 岗位描述正文（供 analyze_job 使用）
      ocr_text     全文拼接（供展示/编辑）
    """
    raw_lines = [_clean(l) for l in lines if _clean(l)]
    if not raw_lines:
        return {"company": "", "position": "", "salary": "", "requirements": "", "ocr_text": ""}

    position = ""
    company = ""
    salary = ""
    pos_line_idx = -1

    # 1. 找岗位名行：含职位特征词且较短
    for i, line in enumerate(raw_lines):
        if len(line) > 30:
            continue
        if any(t in line for t in TAG_WORDS):
            continue
        m = POSITION_RE.search(line)
        if m:
            cand = m.group(1)
            # 避免把"负责XX开发"这类长职责误当岗位名，岗位名通常不含动词引导词
            if re.search(r"(负责|进行|参与|独立|配合|协助|根据|按照|主要|岗位职责)", cand):
                continue
            # 去掉薪资后缀，如 "Java开发工程师8-13K"
            cand = SALARY_RE2.sub("", cand).strip()
            cand = re.sub(r"[\d\s\-~～]+$", "", cand).strip()
            if cand:
                position = cand
                pos_line_idx = i
                break

    # 2. 薪资
    full_text = " ".join(raw_lines)
    m = SALARY_RE.search(full_text)
    if m:
        salary = "%s-%sK" % (m.group(1), m.group(2))
    else:
        m = SALARY_RE2.search(full_text)
        if m:
            salary = m.group(1) + "K"

    # 3. 公司名：优先取岗位行之前的行；再全文扫描含公司特征后缀的短行兜底
    def _is_company_candidate(line):
        if len(line) < 2 or len(line) > 25:
            return False
        if any(t in line for t in TAG_WORDS):
            return False
        if POSITION_RE.search(line) or SALARY_RE.search(line):
            return False
        if CITY_RE.search(line) and not any(s in line for s in COMPANY_SUFFIX):
            return False
        return any(s in line for s in COMPANY_SUFFIX) or len(line) <= 12

    if pos_line_idx > 0:
        candidate_lines = raw_lines[:pos_line_idx]
    else:
        candidate_lines = raw_lines[:3]
    for line in candidate_lines:
        if _is_company_candidate(line):
            company = line
            break
    if not company:
        for line in raw_lines:
            if _is_company_candidate(line) and len(line) <= 20 and any(s in line for s in COMPANY_SUFFIX):
                company = line
                break

    # 4. 岗位描述正文：从"岗位职责/职责/任职要求/要求"开始到结尾；若无标题则用全文
    requirements = ""
    seg_start = -1
    duty_titles = ("岗位职责", "职位描述", "工作职责", "工作内容", "岗位描述")
    req_titles = ("任职要求", "职位要求", "岗位要求", "要求：", "任职资格")
    for i, line in enumerate(raw_lines):
        if any(t in line for t in duty_titles) and i < len(raw_lines) - 1:
            seg_start = i
            break
    if seg_start < 0:
        for i, line in enumerate(raw_lines):
            if any(t in line for t in req_titles):
                seg_start = i
                break
    if seg_start >= 0:
        requirements = " ".join(raw_lines[seg_start:])
    else:
        # 无标题：去掉顶部的岗位名/薪资/公司/标签行，取正文
        skip_idx = {pos_line_idx} if pos_line_idx >= 0 else set()
        body = []
        for i, line in enumerate(raw_lines):
            if i in skip_idx:
                continue
            if any(t in line for t in TAG_WORDS):
                continue
            if line == company:
                continue
            body.append(line)
        requirements = " ".join(body)

    return {
        "company": company,
        "position": position,
        "salary": salary,
        "requirements": requirements,
        "ocr_text": "\n".join(raw_lines),
    }


def decode_base64_image(b64, ext="png"):
    """将 base64 图片解码保存到临时文件，返回路径。"""
    import base64
    b64 = b64.split(",", 1)[-1]  # 兼容 data URI 前缀
    data = base64.b64decode(b64)
    if not ext or ext not in ("png", "jpg", "jpeg", "bmp", "webp"):
        ext = "png"
    tmp_dir = tempfile.gettempdir()
    path = os.path.join(tmp_dir, "job_img_%d.%s" % (abs(hash(b64[:64])) % 1000000, ext))
    with open(path, "wb") as f:
        f.write(data)
    return path


def process_image(b64, ext="png"):
    """完整流程：base64 解码 → OCR → 字段提取。返回 dict。"""
    path = decode_base64_image(b64, ext)
    try:
        lines = ocr_image(path)
        fields = extract_job_fields(lines)
        return fields
    finally:
        try:
            os.remove(path)
        except Exception:
            pass
