# -*- coding: utf-8 -*-
"""
mcp_bridge.py - 企查查 / 天眼查 企业风险查询桥接模块

环境变量：
    QCC_API_KEY   - 企查查公开 API Key
    TYC_API_KEY   - 天眼查公开 API Key
"""
import json
import os
import sys
import urllib.request
import urllib.parse

QCC_API_KEY = os.environ.get('QCC_API_KEY', '').strip()
TYC_API_KEY = os.environ.get('TYC_API_KEY', '').strip()

_QCC_BASE = 'https://openapi.qcc.com'
_TYC_BASE = 'https://open.api.tianyancha.com/services/open'
_VETO_TYPES = {'失信', '被执行', '严重违法'}


def _http_get(url, headers=None, timeout=15):
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode('utf-8', errors='ignore'))
    except Exception as e:
        sys.stderr.write('[MCP_BRIDGE] GET %s 失败: %s\n' % (url, e))
        return 0, None


def _http_post(url, body, headers=None, timeout=15):
    try:
        data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(
            url, data=data,
            headers={**(headers or {}), 'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode('utf-8', errors='ignore'))
    except Exception as e:
        sys.stderr.write('[MCP_BRIDGE] POST %s 失败: %s\n' % (url, e))
        return 0, None


def _qcc_get_id(name):
    if not QCC_API_KEY:
        return None
    params = urllib.parse.urlencode({
        'key': QCC_API_KEY,
        'searchKey': name,
        'pageIndex': 1,
        'pageSize': 3,
    })
    s, d = _http_get('%s/search/get?%s' % (_QCC_BASE, params))
    if s != 200 or not d:
        return None
    items = (d.get('data') or {}).get('list', []) or d.get('data', [])
    if items and isinstance(items, list):
        f = items[0]
        return f.get('creditCode') or f.get('uscc') or f.get('comId') or ''
    return None


def _qcc_fetch(rtype, path, idf, cid):
    if not QCC_API_KEY or not cid:
        return []
    s, d = _http_post('%s/%s' % (_QCC_BASE, path), {
        'key': QCC_API_KEY,
        idf: cid,
        'pageIndex': 1,
        'pageSize': 20,
    })
    if s != 200 or not d:
        return []
    items = (d.get('data') or {}).get('list', []) or d.get('data', [])
    out = []
    for it in items:
        det = (it.get('detail') or it.get('title') or it.get('content') or
               json.dumps(it, ensure_ascii=False))
        if det:
            out.append({'type': rtype, 'content': str(det)[:300]})
    return out


def qcc_risk_scan(name):
    if not QCC_API_KEY:
        return None
    cid = _qcc_get_id(name)
    if not cid:
        return {
            'veto': False,
            'risk_keys': [],
            'risk_details': [],
            'source': 'qcc',
            'score_hint': 36,
            'note': '未找到该公司',
        }
    queries = [
        ('失信', 'dataApi/dishonestEntity', 'comId'),
        ('被执行', 'dataApi/judgmentDebt', 'comId'),
        ('经营异常', 'dataApi/businessException', 'comId'),
        ('行政处罚', 'dataApi/administrativePenalty', 'comId'),
    ]
    details, seen = [], set()
    for rtype, path, idf in queries:
        for d in _qcc_fetch(rtype, path, idf, cid):
            key = d['content'][:50]
            if key not in seen:
                seen.add(key)
                details.append(d)
    keys = list(dict.fromkeys(d['type'] for d in details))
    veto = any(d['type'] in _VETO_TYPES for d in details)
    score_hint = 0 if veto else max(0, 60 - len(keys) * 15)
    return {
        'veto': veto,
        'risk_keys': keys,
        'risk_details': details,
        'source': 'qcc',
        'score_hint': score_hint,
    }


def _tyc_fetch(rtype, path):
    if not TYC_API_KEY:
        return []
    s, d = _http_get(
        '%s/%s' % (_TYC_BASE, path),
        {'Authorization': TYC_API_KEY},
    )
    if s != 200 or not d:
        return []
    result = d.get('result') or d
    if isinstance(result, dict):
        items = result.get('items') or result.get('data') or []
    else:
        items = result if isinstance(result, list) else []
    out = []
    for it in items:
        det = (it.get('putReason') or it.get('detail') or it.get('title') or
               it.get('content') or json.dumps(it, ensure_ascii=False))
        if det:
            out.append({'type': rtype, 'content': str(det)[:300]})
    return out


def tyc_risk_scan(name):
    if not TYC_API_KEY:
        return None
    queries = [
        ('失信', 'ic/dishonest/2.0'),
        ('被执行', 'ic/executed/2.0'),
        ('经营异常', 'ic/exception/2.0'),
        ('严重违法', 'mr/illegalinfo/2.0'),
    ]
    details, seen = [], set()
    for rtype, path in queries:
        for d in _tyc_fetch(rtype, path):
            key = d['content'][:50]
            if key not in seen:
                seen.add(key)
                details.append(d)
    keys = list(dict.fromkeys(d['type'] for d in details))
    veto = any(d['type'] in _VETO_TYPES for d in details)
    score_hint = 0 if veto else max(0, 60 - len(keys) * 15)
    return {
        'veto': veto,
        'risk_keys': keys,
        'risk_details': details,
        'source': 'tyc',
        'score_hint': score_hint,
    }


def check_company_risk(name):
    q = qcc_risk_scan(name)
    t = tyc_risk_scan(name)
    if q and t:
        return _merge(q, t, 'both')
    if q:
        return q
    if t:
        return t
    return None


def _merge(p, s, label):
    seen, md, mk = set(), [], set()
    for d in p.get('risk_details', []) + s.get('risk_details', []):
        key = d['content'][:50]
        if key not in seen:
            seen.add(key)
            md.append(d)
            mk.add(d['type'])
    veto = p.get('veto') or s.get('veto')
    return {
        'veto': veto,
        'risk_keys': list(mk),
        'risk_details': md,
        'source': label,
        'score_hint': 0 if veto else max(0, 60 - len(mk) * 15),
    }


_init = False


def init_bridge():
    global _init
    if _init:
        return
    _init = True
    pk = 'QCC_API_KEY=已配置' if QCC_API_KEY else 'QCC_API_KEY=未配置（回退关键词搜索）'
    tk = 'TYC_API_KEY=已配置' if TYC_API_KEY else 'TYC_API_KEY=未配置（回退关键词搜索）'
    sys.stderr.write('[MCP_BRIDGE] 初始化: %s, %s\n' % (pk, tk))
