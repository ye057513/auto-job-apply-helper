// ==UserScript==
// @name         求职投递助手 · 一键生成招呼语/针对性回复（脚本猫版）
// @namespace    job-application-assistant
// @version      1.5.0
// @description  在招聘页面右上角悬浮按钮，一键获取岗位信息并生成定制招呼语（基于岗位内容分析，多风格可换条）；在聊天窗口可一键根据对方消息生成针对性回复（多风格随机、支持换一条，需配合本地服务 server.py 使用）。本版本适配脚本猫 ScriptCat。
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
// @noframes
// ==/UserScript==

(function () {
    'use strict';

    const API_URL = 'http://127.0.0.1:8765/api/generate';
    const REPLY_URL = 'http://127.0.0.1:8765/api/reply';
    const FOLLOWUP_URL = 'http://127.0.0.1:8765/api/followup';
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

        // 噪音容器检测：推荐/相似/更多职位等列表模块（BOSS：.similar-job-*、.more-job-section、.look-job-*）
        // 祖先链命中即视为污染源，抓岗位名/薪资/描述时一律跳过
        const isNoiseEl = (el) => {
            let n = el;
            while (n && n !== document.body) {
                if (n.id && /similar|recommend|sug|more|hot|guess/i.test(n.id)) return true;
                const c = (typeof n.className === 'string') ? n.className : '';
                if (/similar|recommend|job_sug|more-job|look-job|hot-job|guess|recommend-job/.test(c)) return true;
                n = n.parentElement;
            }
            return false;
        };

        // 岗位名（BOSS直聘岗位详情页主标题为无 class 的 h1）
        const posSelectors = [
            'h1', '.info-primary .name', '.job-name', '[class*="job-name"]',
            '[class*="jobName"]', '[class*="job-title"]', '[class*="jobTitle"]',
            '.job-title', '[class*="position-name"]', '[class*="positionName"]',
        ];
        for (const sel of posSelectors) {
            const el = $(sel);
            if (el && !isNoiseEl(el) && el.textContent.trim()) {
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
            if (el && !isNoiseEl(el) && el.textContent.trim()) {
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
                // 只收短标签（薪资/经验/学历等）；命中推荐/相似/更多职位等噪音容器，或含职位名/列表分隔符的整块文本，直接跳过
                if (!t || isNoiseEl(el) || t.length > 30) continue;
                if (/｜|\||兼职|远程|服务端|游戏|前端|后端|工程师|开发|运维|设计师/.test(t)) continue;
                if (!/[0-9Kk万]|经验|学历|本科|大专|应届|不限|全职/.test(t)) continue;
                reqParts.push(t);
            }
        }

        // 岗位描述正文（BOSS直聘详情区，供岗位内容分析生成专属招呼语）
        // 优先精确容器；模糊 class 仅作兜底，并对候选文本做噪音过滤，
        // 避免把页面右侧推荐职位/相似岗位/公司其他职位等脏文本抓入岗位描述。
        const NOISE = /相似岗位|相似职位|推荐职位|猜你喜欢|猜你想投|公司热招|正在招聘|查看全部职位|更多职位|热门职位|兼职|职位列表|岗位列表|投递评估|简历点评|公司其他职位/i;
        const RATE = /\d+\s*[-~—]\s*\d+\s*K/i;
        const descParts = [];
        const collectDesc = (sel) => {
            const els = $$(sel);
            for (const el of els) {
                const t = el.textContent.trim().replace(/\s+/g, ' ');
                if (!t || isNoiseEl(el) || t.length < 20 || t.length > 3000) continue;
                if (NOISE.test(t) || RATE.test(t)) continue;   // 命中噪音则跳过
                descParts.push(t);
            }
        };
        // 精确容器优先（限定在 .job-detail 内取 .job-sec-text，避免命中"更多职位"列表）
        for (const sel of ['.job-detail .job-sec-text', '.job-sec-text', '.job-detail', '.job-description', '.text-desc', '.job-sec .text', '[class*="job-desc"]', '[class*="job-intro"]']) {
            collectDesc(sel);
        }
        // 模糊容器仅兜底（只在精确容器无结果时使用）
        if (!descParts.length) {
            for (const sel of ['[class*="description"]', '[class*="job-sec"]', '[class*="job-detail"]']) collectDesc(sel);
        }
        const uniqDesc = Array.from(new Set(descParts)).sort((a, b) => b.length - a.length);
        // 优先取含岗位描述特征词（职责/要求/任职/工作内容）的文本，避免取到无关长文本
        const descText = (uniqDesc.find(t => /职责|任职要求|岗位要求|工作内容|职位描述|我们需要|期待你/.test(t)) || uniqDesc[0] || '').slice(0, 1200);

        const labelPart = Array.from(new Set(reqParts)).slice(0, 5).join(' | ');
        info.requirements = [labelPart, descText].filter(Boolean).join(' | ');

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

    // ---------- 真人模拟填入聊天框 ----------
    // 找到当前可见的聊天输入框（BOSS 直聘网页版聊天窗口；兼容 textarea 与 contenteditable）
    function findChatInput() {
        const sels = [
            'textarea[placeholder*="输入"]',
            'textarea[placeholder*="回复"]',
            'textarea[placeholder*="说点什么"]',
            'textarea[class*="chat"]',
            'textarea[class*="input"]',
            'textarea',
            '[contenteditable="true"]',
        ];
        const visible = (el) => {
            if (!el) return false;
            const r = el.getBoundingClientRect();
            return r.width > 20 && r.height > 20 && el.offsetParent !== null;
        };
        for (const sel of sels) {
            const el = document.querySelector(sel);
            if (visible(el)) return el;
        }
        // 兜底：取最后一个可见 textarea
        const tas = document.querySelectorAll('textarea');
        for (let i = tas.length - 1; i >= 0; i--) {
            if (visible(tas[i])) return tas[i];
        }
        return null;
    }

    // 用真实鼠标事件序列点击元素（更接近真人操作）
    function realClick(el) {
        const r = el.getBoundingClientRect();
        const x = r.left + r.width / 2;
        const y = r.top + r.height / 2;
        const target = document.elementFromPoint(x, y) || el;
        const opts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y };
        ['pointerdown', 'mousedown', 'mouseup', 'click'].forEach((type) => {
            try { target.dispatchEvent(new MouseEvent(type, opts)); } catch (e) {}
        });
    }

    // 模拟真人逐字符输入（兼容 React/Vue 受控组件：原生 value setter + InputEvent 逐字符派发）
    function typeText(el, text) {
        el.focus();
        if (el.isContentEditable) {
            // contenteditable：先清空再逐字符追加
            el.textContent = '';
            for (const ch of text) {
                el.textContent += ch;
                el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: ch }));
            }
        } else {
            const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
            if (setter) {
                // 清空
                setter.call(el, '');
                el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'deleteContentBackward', data: null }));
                // 逐字符
                for (const ch of text) {
                    setter.call(el, el.value + ch);
                    el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: ch }));
                }
                el.dispatchEvent(new Event('change', { bubbles: true }));
            } else {
                el.value = text;
                el.dispatchEvent(new Event('input', { bubbles: true }));
            }
        }
    }

    // 填入主流程：定位输入框 → 真实点击聚焦 → 逐字符输入（不做自动发送）
    function fillGreetingToChat(text) {
        const input = findChatInput();
        if (!input) return false;
        input.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setTimeout(() => {
            realClick(input);
            setTimeout(() => { typeText(input, text); }, 150);
        }, 250);
        return true;
    }

    // ---------- UI ----------
    let panel = null;
    let btn = null;
    let replyBtnEl = null;
    let followupBtnEl = null;
    let isProcessing = false;

    function createUI() {
        // 悬浮按钮容器
        const btnWrap = document.createElement('div');
        btnWrap.id = 'job-btns';
        Object.assign(btnWrap.style, {
            position: 'fixed', top: '80px', right: '20px', zIndex: '999999',
            display: 'flex', flexDirection: 'column', gap: '8px',
            fontFamily: 'Microsoft YaHei, sans-serif', userSelect: 'none',
        });

        // 生成招呼语按钮
        btn = document.createElement('div');
        btn.id = 'job-greeting-btn';
        btn.textContent = '生成招呼语';
        Object.assign(btn.style, {
            background: '#00c853', color: '#fff', padding: '10px 16px',
            borderRadius: '20px', cursor: 'pointer', fontSize: '14px',
            fontWeight: 'bold', boxShadow: '0 2px 8px rgba(0,0,0,0.3)',
            textAlign: 'center',
        });
        btn.addEventListener('click', onBtnClick);
        btnWrap.appendChild(btn);

        // 生成回复按钮
        replyBtnEl = document.createElement('div');
        replyBtnEl.id = 'job-reply-btn';
        replyBtnEl.textContent = '生成回复';
        Object.assign(replyBtnEl.style, {
            background: '#1e88e5', color: '#fff', padding: '10px 16px',
            borderRadius: '20px', cursor: 'pointer', fontSize: '14px',
            fontWeight: 'bold', boxShadow: '0 2px 8px rgba(0,0,0,0.3)',
            textAlign: 'center',
        });
        replyBtnEl.addEventListener('click', onReplyBtnClick);
        btnWrap.appendChild(replyBtnEl);

        // 追加跟进按钮（对未回复打招呼的职位礼貌跟进）
        followupBtnEl = document.createElement('div');
        followupBtnEl.id = 'job-followup-btn';
        followupBtnEl.textContent = '追加跟进';
        Object.assign(followupBtnEl.style, {
            background: '#fb8c00', color: '#fff', padding: '10px 16px',
            borderRadius: '20px', cursor: 'pointer', fontSize: '14px',
            fontWeight: 'bold', boxShadow: '0 2px 8px rgba(0,0,0,0.3)',
            textAlign: 'center',
        });
        followupBtnEl.addEventListener('click', onFollowupBtnClick);
        btnWrap.appendChild(followupBtnEl);

        document.body.appendChild(btnWrap);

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
        if (isProcessing) return;
        const info = extractJobInfo();
        if (!info.company || !info.position) {
            showPanel(`<div style="color:#e53935;font-weight:bold;">未能识别岗位信息</div>
                <div style="margin-top:8px;color:#666;">当前页面：${location.hostname}<br>
                请打开具体的岗位详情页后重试。</div>`);
            return;
        }
        isProcessing = true;
        const origText = btn.textContent;
        btn.textContent = '处理中…';
        btn.style.opacity = '0.6';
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
        }).finally(() => {
            isProcessing = false;
            btn.textContent = origText;
            btn.style.opacity = '1';
        });
    }

    function renderResult(res) {
        const scoreColor = res.score >= 75 ? '#00c853' : (res.score >= 60 ? '#fb8c00' : '#e53935');
        // 岗位专属招呼语候选（后端返回 greetings 数组；兼容旧版单条 greeting）
        const greetings = (Array.isArray(res.greetings) && res.greetings.length) ? res.greetings : [res.greeting];
        let idx = 0;

        // 岗位内容分析摘要
        const ja = res.job_analysis || {};
        const jaLines = [];
        if (ja.job_techs && ja.job_techs.length) jaLines.push(`岗位技术：${ja.job_techs.join('、')}`);
        if (ja.matched && ja.matched.length) jaLines.push(`技能匹配：${ja.matched.join('、')}`);
        if (ja.missed && ja.missed.length) jaLines.push(`可补学：${ja.missed.join('、')}`);

        function render() {
            const cur = greetings[idx % greetings.length];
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
            ${jaLines.length ? `<div style="background:#fff8e1;border-radius:6px;padding:8px 10px;margin-bottom:8px;color:#795548;">
                <div style="font-weight:bold;margin-bottom:4px;">岗位内容分析</div>
                ${jaLines.map((l) => `<div style="margin-top:2px;">${escapeHtml(l)}</div>`).join('')}
            </div>` : ''}
            <div style="display:flex;justify-content:space-between;align-items:center;margin:10px 0 6px;">
                <span style="font-weight:bold;">定制招呼语</span>
                <span style="font-size:11px;color:#999;">风格 ${(idx % greetings.length) + 1} / ${greetings.length}</span>
            </div>
            <div id="job-greeting-text" style="background:#e8f5e9;border-radius:6px;padding:10px;color:#2e7d32;">${escapeHtml(cur)}</div>
            <div style="display:flex;gap:8px;margin-top:10px;">
                <button id="job-greeting-prev" style="flex:1;background:#eee;color:#555;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">上一条</button>
                <button id="job-greeting-next" style="flex:1;background:#e8f5e9;color:#2e7d32;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;font-weight:bold;">换一条</button>
                <button id="job-greeting-close" style="flex:1;background:#eee;color:#666;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">关闭</button>
            </div>
            <div style="display:flex;gap:8px;margin-top:8px;">
                <button id="job-greeting-fill" style="flex:1;background:#00c853;color:#fff;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;font-weight:bold;">填入聊天框（真人模拟）</button>
                <button id="job-greeting-copy" style="flex:1;background:#2e7d32;color:#fff;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">复制招呼语</button>
            </div>
            <div id="job-fill-status" style="color:#999;font-size:11px;margin-top:8px;">
                ${res.ledger_ok ? '✓ 已写入投递台账' : '✗ 台账写入失败'}
                ${res.report_ok ? ' · ✓ 已生成评估报告' : ''}
            </div>`;
            showPanel(html);
            document.getElementById('job-greeting-prev').addEventListener('click', () => { idx = idx - 1 + greetings.length; render(); });
            document.getElementById('job-greeting-next').addEventListener('click', () => { idx += 1; render(); });
            document.getElementById('job-greeting-fill').addEventListener('click', () => {
                const text = document.getElementById('job-greeting-text').textContent;
                const status = document.getElementById('job-fill-status');
                if (fillGreetingToChat(text)) {
                    status.innerHTML = '<span style="color:#00c853;font-weight:bold;">✓ 已通过真人模拟填入聊天输入框，请检查后手动点发送</span>';
                } else {
                    status.innerHTML = '<span style="color:#e53935;font-weight:bold;">✗ 未找到聊天输入框，请先打开与该公司的聊天窗口再点一次</span>';
                }
            });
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
        render();
    }

    function showPanel(html) {
        panel.innerHTML = html;
        panel.style.display = 'block';
    }

    // ---------- 针对性回复 ----------
    function extractChatMessage() {
        // 抓取聊天窗口对方最近一条消息
        const $$ = (sel) => Array.from(document.querySelectorAll(sel));
        const msgSelectors = [
            '[class*="chat-message-item"]', '[class*="chat-message"]',
            '[class*="message-item"]', '[class*="msg-item"]',
            '[class*="message-content"]', '[class*="chat-content"]',
            '[class*="chat-msg"]', '[class*="chat-item"]',
        ];
        const ownHints = ['own', 'self', 'me-', 'right', 'myself'];

        let nodes = [];
        for (const sel of msgSelectors) {
            for (const el of $$(sel)) {
                const t = (el.textContent || '').replace(/\s+/g, ' ').trim();
                if (t && t.length < 500 && !nodes.includes(el)) nodes.push(el);
            }
        }
        if (!nodes.length) return '';

        // 过滤疑似自己发出的消息（容器 class 含 own/self/right 等）
        const filtered = nodes.filter((el) => {
            const cls = (el.className || '') + ' ' + ((el.parentElement && el.parentElement.className) || '');
            return !ownHints.some((h) => cls.toLowerCase().includes(h));
        });
        const candidates = filtered.length ? filtered : nodes;

        // 取最后一条并去掉时间戳
        const last = candidates[candidates.length - 1];
        let text = (last.textContent || '').replace(/\s+/g, ' ').trim();
        text = text.replace(/\d{1,2}:\d{2}/g, '').trim();
        return text;
    }

    function onReplyBtnClick() {
        if (isProcessing) return;
        const info = extractJobInfo();
        if (!info.position) {
            showPanel(`<div style="color:#e53935;font-weight:bold;">未能识别岗位信息</div>
                <div style="margin-top:8px;color:#666;">请打开具体的岗位详情页后重试。</div>`);
            return;
        }
        const msg = extractChatMessage();
        if (msg) {
            doReply(info, msg);
        } else {
            showManualInput(info);
        }
    }

    function doReply(info, msg) {
        if (isProcessing) return;
        isProcessing = true;
        const origText = replyBtnEl.textContent;
        replyBtnEl.textContent = '处理中…';
        replyBtnEl.style.opacity = '0.6';
        showPanel(`<div style="font-weight:bold;margin-bottom:8px;">正在生成回复…</div>
            <div>对方：${escapeHtml(msg)}</div>
            <div style="color:#999;margin-top:6px;">正在匹配简历并生成针对性回复…</div>`);
        callReply(info, msg).then((res) => {
            if (!res.ok) {
                showPanel(`<div style="color:#e53935;font-weight:bold;">处理失败</div>
                    <div style="margin-top:8px;">${escapeHtml(res.error || '未知错误')}</div>`);
                return;
            }
            renderReplyResult(res, info);
        }).catch((err) => {
            showPanel(`<div style="color:#e53935;font-weight:bold;">请求失败</div>
                <div style="margin-top:8px;">${escapeHtml(err.message)}</div>
                <div style="margin-top:8px;color:#666;">请确认已启动本地服务（双击「启动服务.bat」）。</div>`);
        }).finally(() => {
            isProcessing = false;
            replyBtnEl.textContent = origText;
            replyBtnEl.style.opacity = '1';
        });
    }

    function callReply(info, msg) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: 'POST',
                url: REPLY_URL,
                headers: authHeaders(),
                data: JSON.stringify({ company: info.company, position: info.position, reply_to: msg, requirements: info.requirements }),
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

    function renderReplyResult(res, info) {
        // 多风格候选（后端返回 replies 数组；兼容旧版单条 reply）
        const replies = (Array.isArray(res.replies) && res.replies.length) ? res.replies : [res.reply];
        let idx = 0;

        function render() {
            const cur = replies[idx % replies.length];
            const html = `
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <span style="font-weight:bold;font-size:15px;">针对性回复 · ${escapeHtml(res.type_label || '通用')}</span>
                <span style="font-size:12px;color:#999;">${escapeHtml(info.company || '')}</span>
            </div>
            <div style="font-weight:bold;margin-bottom:4px;">对方消息</div>
            <div style="background:#f5f5f5;border-radius:6px;padding:10px;color:#555;margin-bottom:10px;">${escapeHtml(res.reply_to)}</div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                <span style="font-weight:bold;">推荐回复</span>
                <span style="font-size:11px;color:#999;">风格 ${(idx % replies.length) + 1} / ${replies.length}</span>
            </div>
            <div id="job-reply-text" style="background:#e3f2fd;border-radius:6px;padding:10px;color:#0d47a1;">${escapeHtml(cur)}</div>
            <div style="display:flex;gap:8px;margin-top:10px;">
                <button id="job-reply-prev" style="flex:1;background:#eee;color:#555;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">上一条</button>
                <button id="job-reply-next" style="flex:1;background:#e3f2fd;color:#0d47a1;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;font-weight:bold;">换一条</button>
                <button id="job-reply-copy" style="flex:1;background:#1e88e5;color:#fff;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">复制回复</button>
                <button id="job-reply-close" style="flex:1;background:#eee;color:#666;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">关闭</button>
            </div>`;
            showPanel(html);
            document.getElementById('job-reply-prev').addEventListener('click', () => { idx = idx - 1 + replies.length; render(); });
            document.getElementById('job-reply-next').addEventListener('click', () => { idx += 1; render(); });
            document.getElementById('job-reply-copy').addEventListener('click', () => {
                const text = document.getElementById('job-reply-text').textContent;
                navigator.clipboard.writeText(text).then(() => {
                    const b = document.getElementById('job-reply-copy');
                    b.textContent = '已复制 ✓';
                    setTimeout(() => { b.textContent = '复制回复'; }, 1500);
                });
            });
            document.getElementById('job-reply-close').addEventListener('click', () => {
                panel.style.display = 'none';
            });
        }
        render();
    }

    function showManualInput(info) {
        const html = `
            <div style="font-weight:bold;font-size:15px;margin-bottom:8px;">生成回复</div>
            <div style="color:#666;margin-bottom:8px;">未自动检测到聊天消息，请粘贴对方最近一条回复：</div>
            <textarea id="job-reply-input" style="width:100%;height:80px;box-sizing:border-box;border:1px solid #ddd;border-radius:6px;padding:8px;font-size:13px;font-family:Microsoft YaHei,sans-serif;resize:vertical;"></textarea>
            <div style="display:flex;gap:8px;margin-top:10px;">
                <button id="job-reply-go" style="flex:1;background:#1e88e5;color:#fff;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">生成回复</button>
                <button id="job-reply-cancel" style="flex:1;background:#eee;color:#666;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">取消</button>
            </div>`;
        showPanel(html);
        document.getElementById('job-reply-go').addEventListener('click', () => {
            const msg = document.getElementById('job-reply-input').value.trim();
            if (!msg) return;
            doReply(info, msg);
        });
        document.getElementById('job-reply-cancel').addEventListener('click', () => {
            panel.style.display = 'none';
        });
    }

    // ---------- 追加跟进 ----------
    function onFollowupBtnClick() {
        if (isProcessing) return;
        const info = extractJobInfo();
        if (!info.position) {
            showPanel(`<div style="color:#e53935;font-weight:bold;">未能识别岗位信息</div>
                <div style="margin-top:8px;color:#666;">请打开具体的岗位详情页后重试。</div>`);
            return;
        }
        isProcessing = true;
        const origText = followupBtnEl.textContent;
        followupBtnEl.textContent = '处理中…';
        followupBtnEl.style.opacity = '0.6';
        showPanel(`<div style="font-weight:bold;margin-bottom:8px;">正在生成跟进消息…</div>
            <div>公司：${escapeHtml(info.company || '')}</div>
            <div>岗位：${escapeHtml(info.position)}</div>
            <div style="color:#999;margin-top:6px;">正在基于岗位信息生成礼貌跟进…</div>`);
        callFollowup(info).then((res) => {
            if (!res.ok) {
                showPanel(`<div style="color:#e53935;font-weight:bold;">处理失败</div>
                    <div style="margin-top:8px;">${escapeHtml(res.error || '未知错误')}</div>`);
                return;
            }
            renderFollowupResult(res, info);
        }).catch((err) => {
            showPanel(`<div style="color:#e53935;font-weight:bold;">请求失败</div>
                <div style="margin-top:8px;">${escapeHtml(err.message)}</div>
                <div style="margin-top:8px;color:#666;">请确认已启动本地服务（双击「启动服务.bat」）。</div>`);
        }).finally(() => {
            isProcessing = false;
            followupBtnEl.textContent = origText;
            followupBtnEl.style.opacity = '1';
        });
    }

    function callFollowup(info) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: 'POST',
                url: FOLLOWUP_URL,
                headers: authHeaders(),
                data: JSON.stringify({
                    company: info.company || '',
                    position: info.position,
                    requirements: info.requirements || '',
                }),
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

    function renderFollowupResult(res, info) {
        // 多风格候选（后端返回 followups 数组；兼容旧版单条 followup）
        const followups = (Array.isArray(res.followups) && res.followups.length) ? res.followups : [res.followup];
        let idx = 0;

        function render() {
            const cur = followups[idx % followups.length];
            const html = `
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <span style="font-weight:bold;font-size:15px;">追加跟进</span>
                <span style="font-size:12px;color:#999;">${escapeHtml(info.company || '')}</span>
            </div>
            <div style="font-weight:bold;margin-bottom:4px;">跟进对象</div>
            <div style="background:#f5f5f5;border-radius:6px;padding:10px;color:#555;margin-bottom:10px;">${escapeHtml(info.position)}</div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                <span style="font-weight:bold;">跟进消息</span>
                <span style="font-size:11px;color:#999;">风格 ${(idx % followups.length) + 1} / ${followups.length}</span>
            </div>
            <div id="job-followup-text" style="background:#fff3e0;border-radius:6px;padding:10px;color:#e65100;">${escapeHtml(cur)}</div>
            <div style="display:flex;gap:8px;margin-top:10px;">
                <button id="job-followup-prev" style="flex:1;background:#eee;color:#555;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">上一条</button>
                <button id="job-followup-next" style="flex:1;background:#fff3e0;color:#e65100;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;font-weight:bold;">换一条</button>
                <button id="job-followup-copy" style="flex:1;background:#fb8c00;color:#fff;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">复制跟进</button>
                <button id="job-followup-close" style="flex:1;background:#eee;color:#666;border:none;border-radius:6px;padding:8px;cursor:pointer;font-size:13px;">关闭</button>
            </div>`;
            showPanel(html);
            document.getElementById('job-followup-prev').addEventListener('click', () => { idx = idx - 1 + followups.length; render(); });
            document.getElementById('job-followup-next').addEventListener('click', () => { idx += 1; render(); });
            document.getElementById('job-followup-copy').addEventListener('click', () => {
                const text = document.getElementById('job-followup-text').textContent;
                navigator.clipboard.writeText(text).then(() => {
                    const b = document.getElementById('job-followup-copy');
                    b.textContent = '已复制 ✓';
                    setTimeout(() => { b.textContent = '复制跟进'; }, 1500);
                });
            });
            document.getElementById('job-followup-close').addEventListener('click', () => {
                panel.style.display = 'none';
            });
        }
        render();
    }

    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, (c) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        }[c]));
    }

    // 初始化
    createUI();
})();
