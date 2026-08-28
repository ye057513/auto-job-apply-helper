// ==UserScript==
// @name         求职投递助手 · 一键生成招呼语
// @namespace    job-application-assistant
// @version      1.0.0
// @description  在招聘页面右上角悬浮按钮，一键获取岗位信息并生成定制招呼语（需配合本地服务 server.py 使用）
// @author       Marvis
// @match        https://www.zhipin.com/*
// @match        https://www.zhaopin.com/*
// @match        https://www.51job.com/*
// @match        https://www.lagou.com/*
// @match        https://www.liepin.com/*
// @match        https://*.zhipin.com/*
// @match        https://*.zhaopin.com/*
// @match        https://*.51job.com/*
// @match        https://*.lagou.com/*
// @match        https://*.liepin.com/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @run-at       document-idle
// ==/UserScript==

(function () {
    'use strict';

    const API_URL = 'http://127.0.0.1:8765/api/generate';
    // 鉴权令牌：服务端开启 ALLOW_LAN/REQUIRE_AUTH 时，填写 data/.auth_token 中的令牌；
    // 默认仅本机回环时留空即可（服务端不校验）。
    const AUTH_TOKEN = '';
    function authHeaders() {
        const h = { 'Content-Type': 'application/json' };
        if (AUTH_TOKEN) h['Authorization'] = 'Bearer ' + AUTH_TOKEN;
        return h;
    }
    const SITE = detectSite();

    // ---------- 站点识别 ----------
    function detectSite() {
        const h = location.hostname;
        if (h.includes('zhipin')) return 'boss';
        if (h.includes('zhaopin')) return 'zhaopin';
        if (h.includes('51job')) return '51job';
        if (h.includes('lagou')) return 'lagou';
        if (h.includes('liepin')) return 'liepin';
        return 'generic';
    }

    // ---------- 岗位信息提取 ----------
    function extractJobInfo() {
        const info = { company: '', position: '', requirements: '' };
        const $ = (sel) => document.querySelector(sel);
        const $$ = (sel) => Array.from(document.querySelectorAll(sel));

        // 岗位名（BOSS直聘岗位详情页主标题为无 class 的 h1）
        const posSelectors = [
            'h1', '.info-primary .name', '.job-name', '[class*="job-name"]',
            '[class*="jobName"]', '[class*="job-title"]', '[class*="jobTitle"]',
            '.job-title', '[class*="position-name"]', '[class*="positionName"]',
        ];
        for (const sel of posSelectors) {
            const el = $(sel);
            if (el && el.textContent.trim()) {
                let t = el.textContent.trim().split('\n')[0].trim();
                // 过滤"相似岗位"等噪音
                if (/相似|推荐|猜你/.test(t)) continue;
                info.position = t;
                break;
            }
        }

        // 公司名（BOSS直聘主岗位区在 .sider-company .company-info / .detail-op .info / .boss-info-attr）
        // 注意：.company-info 在 BOSS直聘 当前版本被用在岗位信息区，会误取岗位名，故不单独使用
        const comSelectors = [
            '.sider-company .company-info', '.detail-op .info', '.boss-info-attr',
            '.job-banner .info', '.company-info .name', '.company',
            '[class*="company"] .name', '[class*="boss-name"]', '[class*="bossName"]',
            '.company-name', '[class*="company-name"]', '[class*="companyName"]',
        ];
        for (const sel of comSelectors) {
            const el = $(sel);
            if (el && el.textContent.trim()) {
                let t = el.textContent.trim().split('\n')[0].trim();
                // 去掉"公司名称"前缀
                t = t.replace(/^公司名称[:：]?\s*/, '').trim();
                // 去掉"·招聘经理"等后缀
                t = t.split('·')[0].trim();
                if (t && t.length <= 30) {
                    info.company = t;
                    break;
                }
            }
        }

        // 兜底：从页面文本中找"公司名"附近内容
        if (!info.company) {
            const body = document.body.innerText;
            const m = body.match(/([\u4e00-\u9fa5]{2,20}(?:有限公司|科技|网络|信息|软件|数据|传媒|文化|教育|贸易|电子商务|集团))/);
            if (m) info.company = m[1];
        }
        if (!info.position) {
            const body = document.body.innerText;
            const m = body.match(/([\u4e00-\u9fa5A-Za-z]{2,20}(?:工程师|开发|运营|设计|产品|经理|专员|实习生|助理|测试|前端|后端|算法|销售|市场))/);
            if (m) info.position = m[1];
        }

        // 岗位要求（薪资/经验/学历等标签）
        const reqSelectors = [
            '.job-info', '.job-limit', '[class*="job-info"]', '[class*="job-limit"]',
            '[class*="salary"]', '[class*="tag"]',
        ];
        const reqParts = [];
        for (const sel of reqSelectors) {
            const els = $$(sel);
            for (const el of els) {
                const t = el.textContent.trim().replace(/\s+/g, ' ');
                if (t && t.length < 80 && /[0-9Kk万]|经验|学历|本科|大专|应届/.test(t)) {
                    reqParts.push(t);
                }
            }
        }
        info.requirements = Array.from(new Set(reqParts)).slice(0, 5).join(' | ');

        return info;
    }

    // ---------- 调用本地服务 ----------
    function callApi(info) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: 'POST',
                url: API_URL,
                headers: authHeaders(),
                data: JSON.stringify(info),
                timeout: 30000,
                onload: (res) => {
                    try {
                        resolve(JSON.parse(res.responseText));
                    } catch (e) {
                        reject(new Error('响应解析失败'));
                    }
                },
                onerror: () => reject(new Error('无法连接本地服务')),
                ontimeout: () => reject(new Error('请求超时（30秒）')),
            });
        });
    }

    // ---------- UI ----------
    let panel = null;
    let btn = null;

    function createUI() {
        // 悬浮按钮
        btn = document.createElement('div');
        btn.id = 'job-greeting-btn';
        btn.textContent = '生成招呼语';
        Object.assign(btn.style, {
            position: 'fixed', top: '80px', right: '20px', zIndex: '999999',
            background: '#00c853', color: '#fff', padding: '10px 16px',
            borderRadius: '20px', cursor: 'pointer', fontSize: '14px',
            fontWeight: 'bold', boxShadow: '0 2px 8px rgba(0,0,0,0.3)',
            fontFamily: 'Microsoft YaHei, sans-serif', userSelect: 'none',
        });
        btn.addEventListener('click', onBtnClick);
        document.body.appendChild(btn);

        // 结果面板
        panel = document.createElement('div');
        panel.id = 'job-greeting-panel';
        Object.assign(panel.style, {
            position: 'fixed', top: '130px', right: '20px', zIndex: '999999',
            width: '360px', maxHeight: '70vh', overflowY: 'auto',
            background: '#fff', color: '#333', borderRadius: '10px',
            boxShadow: '0 4px 20px rgba(0,0,0,0.25)', padding: '16px',
            fontFamily: 'Microsoft YaHei, sans-serif', fontSize: '13px',
            display: 'none', lineHeight: '1.6',
        });
        document.body.appendChild(panel);
    }

    function onBtnClick() {
        if (panel.style.display === 'block') {
            panel.style.display = 'none';
            return;
        }
        const info = extractJobInfo();
        if (!info.company || !info.position) {
            showPanel(`<div style="color:#e53935;font-weight:bold;">未能识别岗位信息</div>
                <div style="margin-top:8px;color:#666;">当前页面：${location.hostname}<br>
                请打开具体的岗位详情页后重试。</div>`);
            return;
        }
        showPanel(`<div style="font-weight:bold;margin-bottom:8px;">正在处理…</div>
            <div>公司：${escapeHtml(info.company)}</div>
            <div>岗位：${escapeHtml(info.position)}</div>
            <div style="color:#999;margin-top:6px;">正在匹配简历、查验公司、生成招呼语，约需 10~20 秒…</div>`);
        callApi(info).then((res) => {
            if (!res.ok) {
                showPanel(`<div style="color:#e53935;font-weight:bold;">处理失败</div>
                    <div style="margin-top:8px;">${escapeHtml(res.error || '未知错误')}</div>`);
                return;
            }
            renderResult(res);
        }).catch((err) => {
            showPanel(`<div style="color:#e53935;font-weight:bold;">请求失败</div>
                <div style="margin-top:8px;">${escapeHtml(err.message)}</div>
                <div style="margin-top:8px;color:#666;">请确认已启动本地服务（双击「启动服务.bat」）。</div>`);
        });
    }

    function renderResult(res) {
        const scoreColor = res.score >= 75 ? '#00c853' : (res.score >= 60 ? '#fb8c00' : '#e53935');
        const html = `
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <span style="font-weight:bold;font-size:15px;">投递评估</span>
                <span style="font-size:12px;color:#999;">${escapeHtml(res.company)}</span>
            </div>
            <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px;">
                <span style="font-size:26px;font-weight:bold;color:${scoreColor};">${res.score}</span>
                <span style="background:${scoreColor};color:#fff;padding:2px 10px;border-radius:12px;font-size:12px;">${escapeHtml(res.advice)}</span>
            </div>
            <div style="background:#f5f5f5;border-radius:6px;padding:8px 10px;margin-bottom:8px;">
                <div style="color:#666;">硬性风险：${escapeHtml(res.risk_summary)}</div>
                <div style="color:#666;margin-top:4px;">软性口碑：${escapeHtml(res.reputation_summary)}</div>
                <div style="color:#999;margin-top:4px;">简历：${escapeHtml(res.resume || '未匹配到')}</div>
            </div>
            <div style="font-weight:bold;margin:10px 0 6px;">定制招呼语</div>
            <div id="job-greeting-text" style="background:#e8f5e9;border-radius:6px;padding:10px;color:#2e7d32;">${escapeHtml(res.greeting)}</div>
            <div style="display:flex;gap:8px;margin-top:10px;">
                <button id="job-greeting-copy" style="flex:1;background:#00c853;color:#fff;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">复制招呼语</button>
                <button id="job-greeting-close" style="flex:1;background:#eee;color:#666;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">关闭</button>
            </div>
            <div style="color:#999;font-size:11px;margin-top:8px;">
                ${res.ledger_ok ? '✓ 已写入投递台账' : '✗ 台账写入失败'}
                ${res.report_ok ? ' · ✓ 已生成评估报告' : ''}
            </div>`;
        showPanel(html);
        document.getElementById('job-greeting-copy').addEventListener('click', () => {
            const text = document.getElementById('job-greeting-text').textContent;
            navigator.clipboard.writeText(text).then(() => {
                const b = document.getElementById('job-greeting-copy');
                b.textContent = '已复制 ✓';
                setTimeout(() => { b.textContent = '复制招呼语'; }, 1500);
            });
        });
        document.getElementById('job-greeting-close').addEventListener('click', () => {
            panel.style.display = 'none';
        });
    }

    function showPanel(html) {
        panel.innerHTML = html;
        panel.style.display = 'block';
    }

    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, (c) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        }[c]));
    }

    // 初始化
    createUI();
})();
