"""
Local Web Dashboard for ChampionToys Special Items Monitor.
Pure Python stdlib (http.server.ThreadingHTTPServer), zero external dependencies.
"""

from __future__ import annotations

import csv
import io
import json
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from notifier import send_test_notifications
from storage import MonitorStore

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>冠軍玩具特價商品 定時監控儀表板</title>
<style>
  :root {
    --bg: #0f172a;
    --panel: #1e293b;
    --panel-2: #162033;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --green: #22c55e;
    --green-bg: rgba(34, 197, 94, 0.14);
    --red: #ef4444;
    --red-bg: rgba(239, 68, 68, 0.14);
    --amber: #f59e0b;
    --amber-bg: rgba(245, 158, 11, 0.15);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "Segoe UI", "Microsoft JhengHei", system-ui, -apple-system, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  .wrap { max-width: 1440px; margin: 0 auto; padding: 20px; }
  header {
    display: flex; flex-wrap: wrap; gap: 14px;
    align-items: center; justify-content: space-between;
    margin-bottom: 18px;
  }
  .brand h1 { margin: 0; font-size: 22px; font-weight: 700; letter-spacing: 0.3px; }
  .brand .sub { font-size: 13px; color: var(--muted); margin-top: 2px; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  button, .btn {
    background: var(--panel);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    transition: background .15s, border-color .15s;
    display: inline-flex; align-items: center; gap: 6px;
  }
  button:hover, .btn:hover { background: #273449; border-color: #475569; text-decoration: none; }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  .btn-primary { background: #0284c7; border-color: #0369a1; }
  .btn-primary:hover { background: #0369a1; }
  .btn-green { background: #15803d; border-color: #166534; }
  .btn-green:hover { background: #166534; }

  .kpis {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px;
    margin-bottom: 18px;
  }
  .kpi {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 14px 16px;
  }
  .kpi .label { font-size: 12px; color: var(--muted); }
  .kpi .val { font-size: 26px; font-weight: 700; margin-top: 4px; }
  .kpi .hint { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .c-green { color: var(--green); }
  .c-red { color: var(--red); }
  .c-amber { color: var(--amber); }
  .c-accent { color: var(--accent); }

  .banner {
    display: none;
    background: var(--amber-bg);
    border: 1px solid rgba(245, 158, 11, 0.45);
    color: #fde68a;
    border-radius: 10px;
    padding: 10px 14px;
    margin-bottom: 14px;
    font-size: 13px;
  }
  .banner.show { display: block; }

  .tabs {
    display: flex; gap: 6px; border-bottom: 1px solid var(--border);
    margin-bottom: 16px;
  }
  .tab {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    border-radius: 0; padding: 10px 16px; color: var(--muted); font-size: 14px;
  }
  .tab.active { color: var(--accent); border-bottom-color: var(--accent); }
  .tab-panel { display: none; }
  .tab-panel.active { display: block; }

  .toolbar {
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 12px 14px; margin-bottom: 14px;
  }
  input[type="text"], input[type="number"], select, textarea {
    background: var(--panel-2); color: var(--text);
    border: 1px solid var(--border); border-radius: 8px;
    padding: 8px 10px; font-size: 13px; outline: none;
  }
  input[type="text"]:focus, input[type="number"]:focus, select:focus, textarea:focus {
    border-color: var(--accent);
  }
  .search-input { flex: 1 1 240px; min-width: 200px; }
  .count-chip { font-size: 12px; color: var(--muted); margin-left: auto; }

  .table-wrap {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; overflow-x: auto;
  }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { padding: 10px 12px; border-bottom: 1px solid #263246; text-align: left; vertical-align: middle; }
  th { background: #182338; color: var(--muted); font-weight: 600; white-space: nowrap; position: sticky; top: 0; }
  tr:hover td { background: rgba(56, 189, 248, 0.04); }
  .thumb {
    width: 48px; height: 48px; object-fit: cover;
    border-radius: 6px; background: #0b1220; border: 1px solid var(--border);
    display: block;
  }
  .pill {
    display: inline-block; padding: 3px 9px; border-radius: 999px;
    font-size: 12px; font-weight: 600; white-space: nowrap;
  }
  .pill-in { background: var(--green-bg); color: #4ade80; border: 1px solid rgba(34,197,94,0.35); }
  .pill-out { background: var(--red-bg); color: #f87171; border: 1px solid rgba(239,68,68,0.35); }
  .pill-tag { background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.3); font-size: 11px; margin-left: 6px; }
  .pill-warn { background: var(--amber-bg); color: #fbbf24; border: 1px solid rgba(245,158,11,0.35); }
  .price-cell { white-space: nowrap; font-variant-numeric: tabular-nums; }
  .price-main { font-size: 15px; font-weight: 700; color: #f8fafc; }
  .price-orig { font-size: 11px; color: var(--muted); text-decoration: line-through; margin-right: 6px; }
  .mono { font-family: Consolas, monospace; font-size: 12px; color: var(--muted); white-space: nowrap; }
  .title-cell { min-width: 280px; }
  .title-link { color: var(--text); font-weight: 500; }
  .title-link:hover { color: var(--accent); }
  .sub-meta { font-size: 11px; color: var(--muted); margin-top: 2px; }

  .settings-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px;
  }
  .card {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px 18px;
  }
  .card h3 { margin: 0 0 12px; font-size: 16px; }
  .field { margin-bottom: 12px; }
  .field label { display: block; font-size: 13px; color: var(--muted); margin-bottom: 4px; }
  .check-row { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; font-size: 13px; cursor: pointer; }
  .check-row input { width: 16px; height: 16px; }
  .toast-msg {
    position: fixed; right: 20px; bottom: 20px;
    background: #0ea5e9; color: #fff; padding: 10px 16px;
    border-radius: 10px; font-size: 13px; font-weight: 600;
    box-shadow: 0 10px 25px rgba(0,0,0,0.4);
    opacity: 0; pointer-events: none; transition: opacity .2s;
  }
  .toast-msg.show { opacity: 1; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <h1>冠軍玩具「活動特價商品」定時監控</h1>
      <div class="sub" id="schedulerInfo">讀取監控狀態中…</div>
    </div>
    <div class="actions">
      <button class="btn-primary" id="btnScanP1" onclick="triggerScan('page1')">⚡ 立即掃描第 1 頁</button>
      <button id="btnScanFull" onclick="triggerScan('full')">🔄 掃描全部 6 頁</button>
      <a class="btn" href="/api/export.csv">📥 匯出 CSV</a>
      <button onclick="testNotify()">🔔 測試全部通知</button>
    </div>
  </header>

  <div id="statusBanner" class="banner"></div>

  <section class="kpis">
    <div class="kpi">
      <div class="label">目前特價商品總數</div>
      <div class="val" id="kpiTotal">-</div>
      <div class="hint" id="kpiPriced">已解析售價：-</div>
    </div>
    <div class="kpi">
      <div class="label">🟢 立即選購（有貨）</div>
      <div class="val c-green" id="kpiIn">-</div>
      <div class="hint">可下單購買</div>
    </div>
    <div class="kpi">
      <div class="label">🔴 補貨中</div>
      <div class="val c-red" id="kpiOut">-</div>
      <div class="hint">轉有貨時自動通知</div>
    </div>
    <div class="kpi">
      <div class="label">今日偵測異動</div>
      <div class="val c-accent" id="kpiToday">-</div>
      <div class="hint" id="kpiLastRun">上次掃描：-</div>
    </div>
  </section>

  <div class="tabs">
    <button class="tab active" data-tab="products" onclick="switchTab('products')">商品列表</button>
    <button class="tab" data-tab="events" onclick="switchTab('events')">異動紀錄</button>
    <button class="tab" data-tab="settings" onclick="switchTab('settings')">排程紀錄 &amp; 設定</button>
  </div>

  <!-- Products Tab -->
  <div id="tab-products" class="tab-panel active">
    <div class="toolbar">
      <input type="text" id="qInput" class="search-input" placeholder="搜尋商品名稱、作品、角色、標籤…" oninput="debouncedLoadProducts()" />
      <select id="stockSel" onchange="loadProducts()">
        <option value="all">全部狀態</option>
        <option value="in">🟢 僅看立即選購</option>
        <option value="out">🔴 僅看補貨中</option>
      </select>
      <select id="waveSel" onchange="loadProducts()">
        <option value="all">全部建檔波段</option>
      </select>
      <select id="sortSel" onchange="loadProducts()">
        <option value="page">排序：官網頁碼順序</option>
        <option value="created_desc">排序：最新建檔時間</option>
        <option value="img_desc">排序：最新傳圖時間</option>
        <option value="price_asc">排序：價格 低 → 高</option>
        <option value="price_desc">排序：價格 高 → 低</option>
      </select>
      <span class="count-chip" id="showingCount">顯示 0 筆</span>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>圖片</th>
            <th>頁</th>
            <th>狀態</th>
            <th>價格 (TWD)</th>
            <th>建檔時間</th>
            <th>傳圖時間</th>
            <th>商品名稱</th>
          </tr>
        </thead>
        <tbody id="prodTbody">
          <tr><td colspan="7" style="text-align:center;color:var(--muted);padding:32px;">載入中…</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Events Tab -->
  <div id="tab-events" class="tab-panel">
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>偵測時間</th>
            <th>事件類型</th>
            <th>變化內容</th>
            <th>價格</th>
            <th>商品名稱</th>
            <th>已推播</th>
          </tr>
        </thead>
        <tbody id="evTbody">
          <tr><td colspan="6" style="text-align:center;color:var(--muted);padding:32px;">尚無異動紀錄</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Settings & Runs Tab -->
  <div id="tab-settings" class="tab-panel">
    <div class="settings-grid">
      <div class="card">
        <h3>⚙️ 監控與通知設定</h3>
        <div class="field">
          <label>第 1 頁快速掃描間隔（分鐘，最低 3 分鐘）</label>
          <input type="number" id="cfgP1Min" min="3" max="120" style="width:120px" />
        </div>
        <div class="field">
          <label>全分類 6 頁完整掃描間隔（分鐘，最低 15 分鐘）</label>
          <input type="number" id="cfgFullMin" min="15" max="1440" style="width:120px" />
        </div>
        <div class="field">
          <label>觸發通知的事件</label>
          <label class="check-row"><input type="checkbox" id="cfgRestock" /> 🟢 補貨中 → 變「立即選購」（開賣 / 補貨）</label>
          <label class="check-row"><input type="checkbox" id="cfgNewItem" /> 🆕 新建檔 / 新上架特價商品</label>
          <label class="check-row"><input type="checkbox" id="cfgPriceChange" /> 💲 價格變動</label>
          <label class="check-row"><input type="checkbox" id="cfgSoldOut" /> 🔴 立即選購 → 變「補貨中」</label>
        </div>
        <div class="field">
          <label>通知管道</label>
          <label class="check-row"><input type="checkbox" id="cfgToast" /> 啟用 Windows 桌面通知</label>
        </div>
        <div class="field">
          <label>關鍵字篩選（選填，每行一個；留空表示通知所有符合事件）</label>
          <textarea id="cfgKeywords" rows="3" style="width:100%" placeholder="例如：&#10;赫蘿&#10;兔女郎&#10;碧藍航線"></textarea>
        </div>
        <div class="field">
          <label>Discord Webhook URL（選填，雲端／本機皆可用）</label>
          <input type="text" id="cfgDiscord" style="width:100%" placeholder="https://discord.com/api/webhooks/..." />
        </div>
        <div class="field">
          <label>LINE Messaging API — Channel Access Token（選填）</label>
          <input type="password" id="cfgLineToken" style="width:100%" placeholder="貼上 LINE 長期 Channel Access Token" />
        </div>
        <div class="field">
          <label>LINE Messaging API — User ID（選填，留空則 Broadcast 推播給所有好友）</label>
          <input type="text" id="cfgLineUid" style="width:100%" placeholder="例如 U1234567890abcdef..." />
        </div>
        <button class="btn-green" onclick="saveSettings()">💾 儲存設定</button>
      </div>

      <div class="card">
        <h3>🕒 最近掃描執行紀錄</h3>
        <div style="overflow-x:auto">
          <table>
            <thead>
              <tr>
                <th>完成時間</th>
                <th>模式</th>
                <th>狀態</th>
                <th>頁/筆數</th>
                <th>補貨/新/變價</th>
              </tr>
            </thead>
            <tbody id="runsTbody"></tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</div>

<div id="toastMsg" class="toast-msg"></div>

<script>
let debounceTimer = null;
let lastKnownScanRunning = false;

function showMsg(txt) {
  const el = document.getElementById('toastMsg');
  el.textContent = txt;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 3000);
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function shortTitle(t) {
  return String(t || '')
    .replace(/^【官網限定特價活動】不可合併\s*/, '')
    .replace(/^【官網聖誕活動限定特價】不可合併\s*/, '')
    .replace(/^【官網特價活動】不可合併\s*/, '');
}

function switchTab(name) {
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
  if (name === 'events') loadEvents();
  if (name === 'settings') { loadSettings(); loadRuns(); }
}

async function apiGet(url) {
  const r = await fetch(url);
  return await r.json();
}

async function apiPost(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body || {})
  });
  return await r.json();
}

async function loadSummary() {
  const data = await apiGet('/api/summary');
  document.getElementById('kpiTotal').textContent = data.total;
  document.getElementById('kpiIn').textContent = data.in_stock;
  document.getElementById('kpiOut').textContent = data.out_of_stock;
  document.getElementById('kpiPriced').textContent = `已解析售價：${data.priced} / ${data.total}`;
  document.getElementById('kpiToday').textContent = data.today_events;

  const lr = data.last_run;
  document.getElementById('kpiLastRun').textContent = lr
    ? `上次掃描：${lr.finished_at.slice(5)} (${lr.mode === 'full' ? '全站' : '第1頁'})`
    : '尚未掃描';

  const sched = data.scheduler || {};
  const infoEl = document.getElementById('schedulerInfo');
  if (sched.enabled) {
    infoEl.textContent = `背景排程運行中｜第 1 頁每 ${sched.page1_interval_minutes} 分鐘、全 6 頁每 ${sched.full_scan_interval_minutes} 分鐘｜下次掃描：${sched.next_scan_at || '-'}`;
  } else {
    infoEl.textContent = '僅網頁檢視模式（--web-only），若需自動定時掃描請啟動完整監控模式';
  }

  const running = Boolean(sched.scan_running);
  document.getElementById('btnScanP1').disabled = running;
  document.getElementById('btnScanFull').disabled = running;

  const banner = document.getElementById('statusBanner');
  if (running) {
    banner.textContent = '⏳ 正在安全低頻掃描官網資料，請稍候幾秒…';
    banner.classList.add('show');
  } else if (lr && lr.status !== 'ok') {
    banner.textContent = `⚠️ 上次掃描狀態：${lr.status} — ${lr.message}`;
    banner.classList.add('show');
  } else {
    banner.classList.remove('show');
  }

  if (lastKnownScanRunning && !running) {
    loadProducts();
    loadEvents();
    loadRuns();
  }
  lastKnownScanRunning = running;

  // Populate wave selector preserving selection
  const waveSel = document.getElementById('waveSel');
  const cur = waveSel.value;
  let opts = '<option value="all">全部建檔波段</option>';
  for (const w of (data.waves || [])) {
    const label = w.wave === 'legacy' ? '舊版網址(無時間戳)' : w.wave;
    opts += `<option value="${esc(w.wave)}">${esc(label)}（共 ${w.total}｜有貨 ${w.in_stock}｜補貨中 ${w.out_of_stock}）</option>`;
  }
  waveSel.innerHTML = opts;
  waveSel.value = [...waveSel.options].some(o => o.value === cur) ? cur : 'all';
}

function debouncedLoadProducts() {
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(loadProducts, 200);
}

async function loadProducts() {
  const q = encodeURIComponent(document.getElementById('qInput').value.trim());
  const stock = document.getElementById('stockSel').value;
  const wave = encodeURIComponent(document.getElementById('waveSel').value);
  const sort = document.getElementById('sortSel').value;
  const rows = await apiGet(`/api/products?q=${q}&stock=${stock}&wave=${wave}&sort=${sort}`);
  document.getElementById('showingCount').textContent = `顯示 ${rows.length} 筆`;

  const tbody = document.getElementById('prodTbody');
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:32px;">沒有符合條件的商品</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(r => {
    const pill = r.in_stock
      ? '<span class="pill pill-in">🟢 立即選購</span>'
      : `<span class="pill pill-out">🔴 ${esc(r.status_text || '補貨中')}</span>`;
    const priceHtml = r.price != null
      ? `${r.orig_price ? `<span class="price-orig">${r.orig_price.toLocaleString()}</span>` : ''}<span class="price-main">${r.price.toLocaleString()}</span>${r.hide_price ? '<span class="pill pill-tag" title="前端隱藏售價，由 SSR 資料解析">隱藏價</span>' : ''}`
      : '<span class="mono">-</span>';
    const imgHtml = r.photo_url
      ? `<img class="thumb" loading="lazy" src="${esc(r.photo_url)}" alt="" />`
      : '<div class="thumb"></div>';
    const ct = r.created_at ? r.created_at.slice(0, 16) : '舊版網址';
    const it = r.img_uploaded_at ? r.img_uploaded_at.slice(5, 16) : '-';
    const lim = r.limit_max ? `限購 ${r.limit_max} 個` : '';
    const sub = [r.tags, lim].filter(Boolean).join(' · ');
    return `<tr>
      <td>${imgHtml}</td>
      <td class="mono">P${r.page}</td>
      <td>${pill}</td>
      <td class="price-cell">${priceHtml}</td>
      <td class="mono">${esc(ct)}</td>
      <td class="mono">${esc(it)}</td>
      <td class="title-cell">
        <a class="title-link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(shortTitle(r.title))}</a>
        ${sub ? `<div class="sub-meta">${esc(sub)}</div>` : ''}
      </td>
    </tr>`;
  }).join('');
}

async function loadEvents() {
  const rows = await apiGet('/api/events');
  const tbody = document.getElementById('evTbody');
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:32px;">尚無異動紀錄（首次建檔不重複洗版，後續補貨或上架就會記錄在這裡）</td></tr>';
    return;
  }
  const map = {
    RESTOCK: '<span class="pill pill-in">🟢 補貨開賣</span>',
    NEW_ITEM: '<span class="pill pill-tag">🆕 新上架</span>',
    PRICE_CHANGE: '<span class="pill pill-warn">💲 價格變動</span>',
    SOLD_OUT: '<span class="pill pill-out">🔴 售罄補貨中</span>'
  };
  tbody.innerHTML = rows.map(e => `<tr>
    <td class="mono">${esc(e.detected_at)}</td>
    <td>${map[e.event_type] || esc(e.event_type)}</td>
    <td class="mono">${esc(e.old_value || '-')} → ${esc(e.new_value || '-')}</td>
    <td class="price-cell">${e.price != null ? e.price.toLocaleString() : '-'}</td>
    <td><a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(shortTitle(e.title))}</a></td>
    <td class="mono">${e.notified ? '✅' : '-'}</td>
  </tr>`).join('');
}

async function loadRuns() {
  const rows = await apiGet('/api/runs');
  const tbody = document.getElementById('runsTbody');
  tbody.innerHTML = rows.map(r => {
    const st = r.status === 'ok'
      ? '<span class="pill pill-in">正常</span>'
      : `<span class="pill pill-warn">${esc(r.status)}</span>`;
    return `<tr>
      <td class="mono">${esc(r.finished_at.slice(5))}</td>
      <td class="mono">${r.mode === 'full' ? '全6頁' : '第1頁'}</td>
      <td title="${esc(r.message)}">${st}</td>
      <td class="mono">${r.pages_scanned}頁 / ${r.items_seen}筆</td>
      <td class="mono">${r.restock_count} / ${r.new_count} / ${r.price_change_count}</td>
    </tr>`;
  }).join('');
}

async function loadSettings() {
  const c = await apiGet('/api/config');
  document.getElementById('cfgP1Min').value = c.page1_interval_minutes;
  document.getElementById('cfgFullMin').value = c.full_scan_interval_minutes;
  document.getElementById('cfgRestock').checked = !!c.notify_on_restock;
  document.getElementById('cfgNewItem').checked = !!c.notify_on_new_item;
  document.getElementById('cfgPriceChange').checked = !!c.notify_on_price_change;
  document.getElementById('cfgSoldOut').checked = !!c.notify_on_sold_out;
  document.getElementById('cfgToast').checked = !!c.enable_windows_toast;
  document.getElementById('cfgKeywords').value = (c.keyword_filters || []).join('\n');
  document.getElementById('cfgDiscord').value = c.discord_webhook_url || '';
  document.getElementById('cfgLineToken').value = c.line_channel_access_token || '';
  document.getElementById('cfgLineUid').value = c.line_user_id || '';
}

async function saveSettings() {
  const payload = {
    page1_interval_minutes: parseInt(document.getElementById('cfgP1Min').value, 10) || 7,
    full_scan_interval_minutes: parseInt(document.getElementById('cfgFullMin').value, 10) || 60,
    notify_on_restock: document.getElementById('cfgRestock').checked,
    notify_on_new_item: document.getElementById('cfgNewItem').checked,
    notify_on_price_change: document.getElementById('cfgPriceChange').checked,
    notify_on_sold_out: document.getElementById('cfgSoldOut').checked,
    enable_windows_toast: document.getElementById('cfgToast').checked,
    keyword_filters: document.getElementById('cfgKeywords').value.split('\n').map(s => s.trim()).filter(Boolean),
    discord_webhook_url: document.getElementById('cfgDiscord').value.trim(),
    line_channel_access_token: document.getElementById('cfgLineToken').value.trim(),
    line_user_id: document.getElementById('cfgLineUid').value.trim(),
  };
  await apiPost('/api/config', payload);
  showMsg('設定已儲存！');
  loadSummary();
}

async function triggerScan(mode) {
  const res = await apiPost('/api/scan', { mode });
  showMsg(res.message || '已觸發掃描');
  loadSummary();
}

async function testNotify() {
  const res = await apiPost('/api/test-notify', {});
  const parts = [];
  const names = { windows_toast: '桌面', discord: 'Discord', line: 'LINE' };
  for (const [k, v] of Object.entries(res.results || {})) {
    if (v.enabled) parts.push(`${names[k] || k}: ${v.ok ? '成功' : '失敗(' + v.detail + ')'}`);
  }
  showMsg(parts.length ? parts.join('｜') : '尚未啟用任何通知管道');
}

loadSummary();
loadProducts();
setInterval(loadSummary, 5000);
</script>
</body>
</html>
"""


def make_handler(
    store: MonitorStore,
    trigger_scan_fn: Callable[[str], tuple[bool, str]],
    scheduler_status_fn: Callable[[], dict[str, Any]],
) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Suppress noisy per-request stderr logs
            return

        def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html: str) -> None:
            raw = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/" or path == "/index.html":
                self._send_html(DASHBOARD_HTML)
                return

            if path == "/api/summary":
                summary = store.get_summary()
                summary["scheduler"] = scheduler_status_fn()
                self._send_json(summary)
                return

            if path == "/api/products":
                q = qs.get("q", [""])[0]
                stock = qs.get("stock", ["all"])[0]
                wave = qs.get("wave", ["all"])[0]
                sort = qs.get("sort", ["page"])[0]
                self._send_json(store.get_products(q=q, stock=stock, wave=wave, sort=sort))
                return

            if path == "/api/events":
                self._send_json(store.get_events(limit=150))
                return

            if path == "/api/runs":
                self._send_json(store.get_runs(limit=40))
                return

            if path == "/api/config":
                self._send_json(store.load_config())
                return

            if path == "/api/export.csv":
                rows = store.get_products(active_only=True)
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow([
                    "頁碼", "序號", "狀態", "庫存量", "特價(TWD)", "原價(TWD)",
                    "前端隱藏價", "限購", "建檔時間(UTC+8)", "傳圖時間(UTC+8)",
                    "標籤", "商品名稱", "商品網址", "最後檢查時間",
                ])
                for r in rows:
                    w.writerow([
                        r["page"], r["page_order"], r["status_text"], r["quantity"],
                        r["price"] if r["price"] is not None else "",
                        r["orig_price"] if r["orig_price"] is not None else "",
                        "是" if r["hide_price"] else "否",
                        r["limit_max"] if r["limit_max"] is not None else "",
                        r["created_at"] or "", r["img_uploaded_at"] or "",
                        r["tags"] or "", r["title"], r["url"], r["last_seen_at"],
                    ])
                raw = buf.getvalue().encode("utf-8-sig")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="championtoys_special_items.csv"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            length = int(self.headers.get("Content-Length", "0") or "0")
            body_raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(body_raw.decode("utf-8"))
            except Exception:
                body = {}

            if path == "/api/config":
                updated = store.save_config(body if isinstance(body, dict) else {})
                self._send_json({"ok": True, "config": updated})
                return

            if path == "/api/scan":
                mode = "full" if body.get("mode") == "full" else "page1"
                ok, msg = trigger_scan_fn(mode)
                self._send_json({"ok": ok, "message": msg})
                return

            if path == "/api/test-notify":
                results = send_test_notifications(store.load_config())
                any_ok = any(v.get("ok") for v in results.values())
                self._send_json({"ok": any_ok, "results": results})
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

    return DashboardHandler


def run_web_server(
    store: MonitorStore,
    host: str,
    port: int,
    trigger_scan_fn: Callable[[str], tuple[bool, str]],
    scheduler_status_fn: Callable[[], dict[str, Any]],
    stop_event: threading.Event | None = None,
) -> ThreadingHTTPServer:
    handler_cls = make_handler(store, trigger_scan_fn, scheduler_status_fn)
    server = ThreadingHTTPServer((host, port), handler_cls)
    server.daemon_threads = True
    return server
