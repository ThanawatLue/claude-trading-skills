/* Theme, 5-Workspace Navigation, Verdict Strip, Settings Drawer & Master-Detail Chart Inspector */

const TAB_ALIASES = {
  main: 'overview',
  overview: 'overview',
  screener: 'screener',
  portfolio: 'portfolio',
  decisions: 'portfolio',
  performance: 'performance',
  results: 'performance',
  lab: 'lab',
  edge: 'lab',
  arena: 'lab',
};

const TAB_DIRTY = {
  overview: false,
  screener: true,
  portfolio: true,
  performance: true,
  lab: true,
};

let CURRENT_SCREENER_SUBTAB = 'dualcheck';
let CURRENT_LAB_SUBTAB = 'edge';
let INSPECTOR_CURRENT_SYMBOL = null;

function applyTheme(theme) {
  const t = document.getElementById('themeToggle');
  if (theme === 'dark') {
    document.documentElement.setAttribute('data-theme', 'dark');
    if (t) t.textContent = '☼';
  } else {
    document.documentElement.removeAttribute('data-theme');
    if (t) t.textContent = '☾';
  }
}

function toggleTheme() {
  const current = localStorage.getItem('theme') === 'dark' ? 'dark' : 'light';
  const next = current === 'dark' ? 'light' : 'dark';
  localStorage.setItem('theme', next);
  applyTheme(next);
  if (INSPECTOR_CURRENT_SYMBOL) {
    openChartInspector(INSPECTOR_CURRENT_SYMBOL);
  }
  if (typeof currentMarket !== 'undefined' && currentMarket === 'US') {
    loadMarketCapeTrend();
  }
  if (typeof CURRENT_DASHBOARD_TAB !== 'undefined' && CURRENT_DASHBOARD_TAB === 'performance' && typeof loadPerformanceBenchmark === 'function') {
    loadPerformanceBenchmark();
  }
}

(function initTheme() {
  const saved = localStorage.getItem('theme');
  applyTheme(saved === 'dark' ? 'dark' : 'light');
})();

function getChartTheme() {
  const s = getComputedStyle(document.documentElement);
  return {
    bg: s.getPropertyValue('--bg2').trim() || '#ffffff',
    bg2: s.getPropertyValue('--bg2').trim() || '#ffffff',
    text: s.getPropertyValue('--text').trim() || '#0f172a',
    border: s.getPropertyValue('--border').trim() || '#e2e8f0',
    green: s.getPropertyValue('--green').trim() || '#0f766e',
    red: s.getPropertyValue('--red').trim() || '#be123c',
  };
}

function toggleSettingsDrawer() {
  const el = document.getElementById('settingsDrawer');
  if (!el) return;
  el.classList.toggle('open');
}

function setDashboardTab(rawTab) {
  const tab = TAB_ALIASES[rawTab] || 'overview';
  if (typeof CURRENT_DASHBOARD_TAB !== 'undefined') {
    CURRENT_DASHBOARD_TAB = tab;
  }
  const views = {
    overview: document.getElementById('view-overview'),
    screener: document.getElementById('view-screener'),
    portfolio: document.getElementById('view-portfolio'),
    performance: document.getElementById('view-performance'),
    lab: document.getElementById('view-lab'),
  };
  const buttons = {
    overview: document.getElementById('tab-overview'),
    screener: document.getElementById('tab-screener'),
    portfolio: document.getElementById('tab-portfolio'),
    performance: document.getElementById('tab-performance'),
    lab: document.getElementById('tab-lab'),
  };

  Object.entries(views).forEach(([k, el]) => {
    if (el) el.style.display = k === tab ? '' : 'none';
  });
  Object.entries(buttons).forEach(([k, btn]) => {
    if (btn) {
      btn.classList.toggle('active', k === tab);
      btn.setAttribute('aria-selected', String(k === tab));
    }
  });

  localStorage.setItem('dashboardTab', tab);

  if (rawTab === 'arena') setLabSubtab('arena');
  else if (rawTab === 'edge') setLabSubtab('edge');

  if (tab === 'screener') {
    setScreenerSubtab(CURRENT_SCREENER_SUBTAB);
    if (!INSPECTOR_CURRENT_SYMBOL && typeof autoSelectInspectorStock === 'function') {
      autoSelectInspectorStock();
    }
    TAB_DIRTY.screener = false;
  } else if (tab === 'portfolio' && TAB_DIRTY.portfolio) {
    if (typeof renderFavoritesCard === 'function') renderFavoritesCard();
    if (typeof paperRefresh === 'function') paperRefresh();
    if (typeof loadTradeDecisions === 'function') loadTradeDecisions();
    if (typeof loadDecisionAnalytics === 'function') loadDecisionAnalytics();
    TAB_DIRTY.portfolio = false;
  } else if (tab === 'performance' && TAB_DIRTY.performance) {
    if (typeof loadSignalResults === 'function') loadSignalResults();
    if (typeof loadDecisionAnalytics === 'function') loadDecisionAnalytics();
    if (typeof loadPerformanceBenchmark === 'function') loadPerformanceBenchmark();
    if (typeof loadStrategyReplay === 'function') loadStrategyReplay();
    TAB_DIRTY.performance = false;
  } else if (tab === 'lab' && TAB_DIRTY.lab) {
    if (CURRENT_LAB_SUBTAB === 'arena' && typeof loadArenaDashboard === 'function') loadArenaDashboard();
    else if (typeof loadEdgeLab === 'function') loadEdgeLab();
    TAB_DIRTY.lab = false;
  }
}

function setScreenerSubtab(subtab) {
  const isTH = typeof currentMarket !== 'undefined' && currentMarket === 'TH';
  if (subtab === 'thaiswing' && !isTH) subtab = 'dualcheck';
  if (subtab === 'earnings' && isTH) subtab = 'dualcheck';
  CURRENT_SCREENER_SUBTAB = subtab;

  document.querySelectorAll('#screenerSubtabs .subtab-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.subtab === subtab);
  });

  const panes = {
    dualcheck: 'screener-pane-dualcheck',
    vcp: 'screener-pane-vcp',
    thaiswing: 'screener-pane-thaiswing',
    canslim: 'screener-pane-canslim',
    breakout: 'screener-pane-breakout',
    dividends: 'screener-pane-dividends',
    watchlists: 'screener-pane-watchlists',
    earnings: 'screener-pane-earnings',
  };

  Object.entries(panes).forEach(([key, id]) => {
    const el = document.getElementById(id);
    if (el) el.style.display = key === subtab ? '' : 'none';
  });
}

function setLabSubtab(subtab) {
  CURRENT_LAB_SUBTAB = subtab;
  document.querySelectorAll('#labSubtabs .subtab-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.labtab === subtab);
  });
  const edge = document.getElementById('edgeLabDashboard');
  const arena = document.getElementById('aiBattleArenaDashboard');
  const guide = document.getElementById('labGuidePane');
  if (edge) edge.style.display = subtab === 'edge' ? '' : 'none';
  if (arena) arena.style.display = subtab === 'arena' ? '' : 'none';
  if (guide) guide.style.display = subtab === 'guide' ? '' : 'none';

  if (subtab === 'edge' && typeof loadEdgeLab === 'function') loadEdgeLab();
  if (subtab === 'arena' && typeof loadArenaDashboard === 'function') loadArenaDashboard();
}

function updateVerdictStrip(rawData, dualCount) {
  const isTH = typeof currentMarket !== 'undefined' && currentMarket === 'TH';
  const mktEl = document.getElementById('verdictMarketVal');
  const brEl = document.getElementById('verdictBreadthVal');
  const regEl = document.getElementById('verdictRegimeVal');
  const macroLbl = document.getElementById('verdictMacroLbl');
  const macroEl = document.getElementById('verdictMacroVal');
  const dcEl = document.getElementById('verdictDualVal');

  if (mktEl) mktEl.textContent = isTH ? '🇹🇭 SET100 (TH)' : '🇺🇸 S&P 500 (US)';

  const step1 = rawData?._step1_breadth || rawData?.breadth;
  const score = step1?.composite?.composite_score ?? step1?.composite?.score;
  const zone = step1?.composite?.zone || step1?.composite?.regime || '';
  if (brEl) {
    brEl.textContent = score != null ? `${Number(score).toFixed(1)} (${zone})` : '—';
    brEl.style.color = score >= 60 ? 'var(--green)' : score >= 40 ? 'var(--gold)' : score != null ? 'var(--red)' : 'var(--muted)';
  }

  const exp = rawData?.exposure;
  if (regEl) {
    const rec = exp?.recommendation || '—';
    const ceil = exp?.exposure_ceiling_pct != null ? ` · Max ${exp.exposure_ceiling_pct}%` : '';
    regEl.textContent = `${rec}${ceil}`;
    regEl.style.color = rec === 'NEW_ENTRY_ALLOWED' ? 'var(--green)' : rec === 'REDUCE_ONLY' ? 'var(--gold)' : rec === 'CASH_PRIORITY' ? 'var(--red)' : 'var(--text)';
  }

  if (macroLbl && macroEl) {
    if (isTH) {
      macroLbl.textContent = 'SET Breadth';
      const tbScore = rawData?.thai_breadth?.composite_score ?? rawData?.thai_breadth?.composite?.score ?? score;
      macroEl.textContent = tbScore != null ? `${Number(tbScore).toFixed(1)}% Breadth` : 'TH Only (No US CAPE)';
      macroEl.style.color = 'var(--cyan)';
    } else {
      macroLbl.textContent = 'US Macro (CAPE)';
      const capeText = document.getElementById('capeCurrent')?.textContent;
      const capeZone = document.getElementById('capeZone')?.textContent;
      if (capeText && capeText !== '—') {
        macroEl.textContent = `${capeText} (${capeZone || ''})`;
      } else {
        macroEl.textContent = 'Loading CAPE…';
        macroEl.style.color = 'var(--muted)';
      }
    }
  }

  if (dcEl) {
    if (dualCount != null) {
      dcEl.textContent = `${dualCount} setups`;
      dcEl.style.color = dualCount > 0 ? 'var(--green)' : 'var(--muted)';
    } else if (!rawData) {
      dcEl.textContent = '…';
      dcEl.style.color = 'var(--muted)';
    }
  }
}

async function openChartInspector(symbol, meta = null) {
  if (!symbol) return;
  INSPECTOR_CURRENT_SYMBOL = symbol;
  const titleEl = document.getElementById('inspectorTitle');
  const subEl = document.getElementById('inspectorSubtitle');
  const chartEl = document.getElementById('inspectorChartContainer');
  const planGrid = document.getElementById('inspectorPlanGrid');
  const actionsEl = document.getElementById('inspectorActions');
  if (!chartEl) return;

  if (titleEl) titleEl.textContent = symbol;

  let plan = meta?.plan || null;
  let info = meta || {};
  if (typeof RAW_DATA !== 'undefined' && RAW_DATA) {
    const dc = (typeof _lastDualCheckCandidates !== 'undefined' ? _lastDualCheckCandidates : []).find(c => c.symbol === symbol);
    const vcp = (RAW_DATA.vcp?.results || []).find(r => r.symbol === symbol);
    const sw = (RAW_DATA.thai_swing?.results || []).find(r => r.symbol === symbol);
    const bp = (RAW_DATA.breakout_plan?.plans || []).find(p => p.symbol === symbol);
    const hit = dc || vcp || sw || bp;
    if (hit) {
      plan = plan || hit.plan || (bp ? { entry: bp.entry_price, stop_loss: bp.stop_loss, take_profit: bp.target_price } : null);
      info = { ...hit, ...info };
    }
  }

  if (subEl) {
    const state = info.execution_state || info.signal || info.state || 'Technical + Valuation Inspector';
    const score = info.composite_score != null ? `Score ${Number(info.composite_score).toFixed(0)}` : '';
    subEl.textContent = [info.company_name || info.name || '', state, score].filter(Boolean).join(' · ');
  }

  if (actionsEl) {
    const starred = typeof isStarred === 'function' && isStarred(symbol);
    actionsEl.innerHTML = `
      <button class="btn-compact" onclick="toggleStar(event, '${symbol}'); openChartInspector('${symbol}')">${starred ? '★ Starred' : '☆ Star'}</button>
    `;
  }

  if (planGrid) {
    const entry = parseFloat(plan?.entry || plan?.entry_price || info.price || 0);
    const stop = parseFloat(plan?.stop_loss || plan?.stop || 0);
    const target = parseFloat(plan?.take_profit || plan?.target || 0);
    const curSign = (typeof currentMarket !== 'undefined' && currentMarket === 'TH') ? '฿' : '$';
    let sharesText = '—';
    if (entry > 0 && stop > 0 && entry > stop && typeof getSettings === 'function') {
      const s = getSettings();
      const acct = parseFloat(s.account_size) || 30000;
      const riskPct = parseFloat(s.risk_pct) || 1.0;
      let shares = Math.floor((acct * (riskPct / 100)) / (entry - stop));
      const maxSh = Math.floor((acct * 0.25) / entry);
      if (shares > maxSh) shares = maxSh;
      if (typeof currentMarket !== 'undefined' && currentMarket === 'TH') shares = Math.floor(shares / 100) * 100;
      sharesText = `${shares.toLocaleString()}`;
    }
    planGrid.innerHTML = `
      <div class="inspector-plan-cell"><div class="k">Entry / Price</div><div class="v" style="color:var(--cyan)">${entry > 0 ? curSign + entry.toFixed(2) : '—'}</div></div>
      <div class="inspector-plan-cell"><div class="k">Stop Loss</div><div class="v" style="color:var(--red)">${stop > 0 ? curSign + stop.toFixed(2) : '—'}</div></div>
      <div class="inspector-plan-cell"><div class="k">Target</div><div class="v" style="color:var(--green)">${target > 0 ? curSign + target.toFixed(2) : '—'}</div></div>
      <div class="inspector-plan-cell"><div class="k">Size (Shares)</div><div class="v">${sharesText}</div></div>
    `;
  }

  document.querySelectorAll('.screener-row-active').forEach(r => r.classList.remove('screener-row-active'));
  document.querySelectorAll(`[data-inspect-symbol="${symbol}"]`).forEach(r => r.classList.add('screener-row-active'));

  chartEl.dataset.loaded = '';
  chartEl.dataset.symbol = symbol;
  chartEl.innerHTML = '<div style="padding:32px;color:var(--muted);text-align:center">⏳ กำลังโหลดกราฟราคาขนาดใหญ่…</div>';
  const insightsBar = document.getElementById('inspectorInsightsBar');
  if (insightsBar) insightsBar.innerHTML = '';
  const trendSub = document.getElementById('inspectorTrendSubtitle');
  if (trendSub) trendSub.textContent = 'กำลังวิเคราะห์แนวโน้ม…';
  const valStrip = document.getElementById('inspectorValuationStrip');
  if (valStrip) {
    valStrip.innerHTML = `<div style="color:var(--muted)">⏳ กำลังโหลดข้อมูล P/E Valuation ของ ${symbol}…</div>`;
  }
  const peBox = document.getElementById('inspectorPeChartContainer');
  if (peBox) {
    peBox.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">⏳ กำลังโหลดกราฟแนวโน้มของ ${symbol}…</div>`;
  }
  const panel = document.getElementById('chartInspectorPanel');
  if (panel && panel.getBoundingClientRect().top < 0) {
    panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  if (typeof initGenericChart === 'function') {
    await initGenericChart(chartEl, symbol, plan);
  }
}

function onTogglePeBands() {
  if (INSPECTOR_CURRENT_SYMBOL) {
    openChartInspector(INSPECTOR_CURRENT_SYMBOL);
  }
}
