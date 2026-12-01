/* Valuation Overlay (5Y P/E Bands + Forward P/E), 3-Mode Leading Trend Chart & S&P 500 Shiller CAPE */

let CURRENT_TREND_MODE = 'rs';
window._inspectorPrices = null;
window._inspectorValuation = null;
window._macroDriverCache = window._macroDriverCache || {};

function syncInspectorCharts(trendChart) {
  const priceChart = window._inspectorPriceChart;
  if (!priceChart || !trendChart) return;
  if (window._priceSyncUnsub) {
    try { window._priceSyncUnsub(); } catch (_) {}
    window._priceSyncUnsub = null;
  }

  let rafId = null;
  const useLogical = CURRENT_TREND_MODE === 'rs' || CURRENT_TREND_MODE === 'macro';

  if (useLogical) {
    const onLogicalChange = (range) => {
      if (!range) return;
      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        try { trendChart.timeScale().setVisibleLogicalRange(range); } catch (_) {}
      });
    };
    priceChart.timeScale().subscribeVisibleLogicalRangeChange(onLogicalChange);
    window._priceSyncUnsub = () => {
      if (rafId) cancelAnimationFrame(rafId);
      try { priceChart.timeScale().unsubscribeVisibleLogicalRangeChange(onLogicalChange); } catch (_) {}
    };
    try {
      const cur = priceChart.timeScale().getVisibleLogicalRange();
      if (cur) trendChart.timeScale().setVisibleLogicalRange(cur);
    } catch (_) {}
  } else {
    const onTimeChange = (range) => {
      if (!range || range.from == null || range.to == null) return;
      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        try { trendChart.timeScale().setVisibleRange(range); } catch (_) {}
      });
    };
    priceChart.timeScale().subscribeVisibleTimeRangeChange(onTimeChange);
    window._priceSyncUnsub = () => {
      if (rafId) cancelAnimationFrame(rafId);
      try { priceChart.timeScale().unsubscribeVisibleTimeRangeChange(onTimeChange); } catch (_) {}
    };
    try {
      const cur = priceChart.timeScale().getVisibleRange();
      if (cur && cur.from != null && cur.to != null) trendChart.timeScale().setVisibleRange(cur);
    } catch (_) {}
  }
}

function toggleTrendOverlay() {
  const priceChart = window._inspectorPriceChart;
  if (!priceChart) return;
  const checked = !!document.getElementById('toggleTrendOverlay')?.checked;
  if (window._inspectorOverlaySeries) {
    try { priceChart.removeSeries(window._inspectorOverlaySeries); } catch (_) {}
    window._inspectorOverlaySeries = null;
  }
  priceChart.applyOptions({ leftPriceScale: { visible: checked, borderColor: getChartTheme().border, minimumWidth: 64 } });
  if (!checked) return;

  const data = window._inspectorActiveTrendData;
  if (!Array.isArray(data) || !data.length) return;
  const color = CURRENT_TREND_MODE === 'macro' ? '#6d28d9' : '#1d4ed8';
  const s = priceChart.addLineSeries({
    priceScaleId: 'left',
    color,
    lineWidth: 2,
    lineStyle: 0,
    lastValueVisible: true,
    priceLineVisible: false,
    title: CURRENT_TREND_MODE === 'macro' ? 'Macro' : CURRENT_TREND_MODE === 'pe' ? 'P/E' : 'RS Line',
  });
  s.setData(data);
  window._inspectorOverlaySeries = s;
}

function setInspectorTrendMode(mode) {
  CURRENT_TREND_MODE = mode || 'rs';
  document.querySelectorAll('#trendModeTabs .subtab-pill').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tmode === CURRENT_TREND_MODE);
  });
  renderActiveInspectorTrend();
}

function renderActiveInspectorTrend() {
  const containerId = 'inspectorPeChartContainer';
  if (!document.getElementById(containerId)) return;
  if (CURRENT_TREND_MODE === 'rs') {
    renderRsLineChart(containerId, window._inspectorPrices);
  } else if (CURRENT_TREND_MODE === 'macro') {
    renderMacroDriverChart(containerId);
  } else {
    renderStockPeTrendChart(containerId, window._inspectorValuation);
  }
}

async function applyStockValuationOverlay(container, candleSeries, symbol, options = {}) {
  if (!container || !candleSeries || !symbol) return;
  const isInspector = container.id === 'inspectorChartContainer';
  const getStrip = () => {
    if (isInspector) return document.getElementById('inspectorValuationStrip');
    const next = container.nextElementSibling;
    return (next && next.classList && next.classList.contains('valuation-strip')) ? next : null;
  };
  const setStripMsg = (msg) => {
    const strip = getStrip();
    if (strip) strip.innerHTML = `<div style="color:var(--muted)">${msg}</div>`;
    if (isInspector) {
      const peBox = document.getElementById('inspectorPeChartContainer');
      if (peBox) peBox.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">${msg}</div>`;
    }
  };
  try {
    const res = await fetch(`/api/valuation/${encodeURIComponent(symbol)}`);
    if (container.dataset.symbol && container.dataset.symbol !== symbol) return;
    if (!res.ok) { setStripMsg(`ไม่มีข้อมูล P/E Valuation สำหรับ ${symbol}`); return; }
    const v = await res.json();
    if (container.dataset.symbol && container.dataset.symbol !== symbol) return;
    if (!v || !v.ok) { setStripMsg(`ไม่มีข้อมูล P/E Valuation สำหรับ ${symbol}`); return; }

    // Draw 5-Year Historical P/E Price Bands on the candlestick chart only when enabled
    if (options.showPriceBands !== false) {
      const bands = [
        { price: v.implied_cheap_price, color: '#0f766e', title: v.pe_low_band ? `5Y Cheap (${v.pe_low_band}x)` : '5Y Cheap' },
        { price: v.implied_fair_price, color: '#b45309', title: v.pe_mean_5y ? `5Y Mean P/E (${v.pe_mean_5y}x)` : '5Y Mean P/E' },
        { price: v.implied_expensive_price, color: '#be123c', title: v.pe_high_band ? `5Y Exp (${v.pe_high_band}x)` : '5Y Exp' },
      ];
      bands.forEach(b => {
        if (b.price && Number(b.price) > 0) {
          candleSeries.createPriceLine({
            price: Number(b.price),
            color: b.color,
            lineWidth: 1,
            lineStyle: 3,
            axisLabelVisible: true,
            title: b.title,
          });
        }
      });
    }

    // Render compact valuation badge strip
    let strip = getStrip();
    if (!strip && !isInspector) {
      strip = document.createElement('div');
      strip.className = 'valuation-strip';
      strip.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;padding:8px 12px;margin-top:8px;background:var(--bg3);border:1px solid var(--border);border-radius:8px;font-size:.78rem;';
      container.insertAdjacentElement('afterend', strip);
    }
    if (strip) {
      const zoneColors = { CHEAP: 'var(--green)', FAIR: 'var(--gold)', EXPENSIVE: 'var(--red)', UNKNOWN: 'var(--muted)' };
      const zCol = zoneColors[v.pe_zone] || 'var(--muted)';
      const tPe = v.trailing_pe != null ? `${v.trailing_pe.toFixed(1)}x` : 'N/A';
      const fPe = v.forward_pe != null ? `${v.forward_pe.toFixed(1)}x` : 'N/A';
      const mPe = v.pe_mean_5y != null ? `${v.pe_mean_5y.toFixed(1)}x` : 'N/A';
      const gStr = v.eps_growth_est_pct != null ? ` (${v.eps_growth_est_pct >= 0 ? '+' : ''}${v.eps_growth_est_pct.toFixed(1)}% EPS)` : '';
      strip.innerHTML = `
        <div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;font-variant-numeric:tabular-nums">
          <span><strong>Trailing P/E:</strong> ${tPe}</span>
          <span><strong>Forward P/E:</strong> <span style="color:var(--cyan);font-weight:700">${fPe}</span>${gStr}</span>
          <span><strong>5Y Mean P/E:</strong> ${mPe}</span>
          <span style="padding:2px 8px;border-radius:999px;background:var(--bg2);border:1px solid ${zCol};color:${zCol};font-weight:700">${v.valuation_signal || v.pe_zone}</span>
        </div>
        <div style="color:var(--muted)">${v.verdict_th || ''}</div>
      `;
    }

    if (isInspector) {
      window._inspectorValuation = v;
      if (CURRENT_TREND_MODE === 'pe') {
        renderStockPeTrendChart('inspectorPeChartContainer', v);
      }
    }
  } catch (_) {
    // Non-blocking overlay
  }
}

function renderRsLineChart(containerId, prices) {
  const container = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
  const sub = document.getElementById('inspectorTrendSubtitle');
  if (!container) return;
  if (container._resizeObserver) { container._resizeObserver.disconnect(); delete container._resizeObserver; }

  const bench = window.BENCHMARK_DATA;
  const mktLabel = (typeof currentMarket !== 'undefined' && currentMarket === 'TH') ? 'SET Index' : 'S&P 500';
  if (!Array.isArray(prices) || prices.length < 15 || !Array.isArray(bench) || bench.length < 15) {
    container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">กำลังรอข้อมูลเทียบดัชนี (${mktLabel}) เพื่อคำนวณ RS Line…</div>`;
    if (sub) sub.textContent = `เทียบกับ ${mktLabel}`;
    return;
  }

  const benchMap = new Map(bench.map(b => [b.time, b.close]));
  const rawRs = [];
  for (const bar of prices) {
    const bc = benchMap.get(bar.time);
    if (bc && bc > 0 && bar.close > 0) {
      rawRs.push({ time: bar.time, ratio: bar.close / bc });
    }
  }
  if (rawRs.length < 15) {
    container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">ข้อมูลวันเทรดตรงกับ ${mktLabel} ไม่เพียงพอ</div>`;
    return;
  }

  const baseRatio = rawRs[0].ratio;
  const rsData = rawRs.map(pt => ({ time: pt.time, value: Number(((pt.ratio / baseRatio) * 100).toFixed(2)) }));
  const sma50 = rsData.map((_, i) => i < 49 ? null : {
    time: rsData[i].time,
    value: Number((rsData.slice(i - 49, i + 1).reduce((a, b) => a + b.value, 0) / 50).toFixed(2)),
  }).filter(Boolean);

  const latestRs = rsData[rsData.length - 1].value;
  const latestSma = sma50.length ? sma50[sma50.length - 1].value : latestRs;
  const maxRs = Math.max(...rsData.slice(-250).map(d => d.value));
  const nearHigh = latestRs >= maxRs * 0.97;

  if (sub) {
    if (nearHigh && latestRs > latestSma) {
      sub.innerHTML = `<span style="color:var(--green)">🟢 RS Line ใกล้/ทำ New High เทียบ ${mktLabel} — เงินกำลังไหลเข้านำราคา</span>`;
    } else if (latestRs >= latestSma) {
      sub.innerHTML = `<span style="color:var(--green)">🟢 RS อยู่เหนือเส้นค่าเฉลี่ย 50 วัน — แข็งแกร่งกว่า ${mktLabel}</span>`;
    } else {
      sub.innerHTML = `<span style="color:var(--red)">🔴 RS ต่ำกว่าเส้นค่าเฉลี่ย 50 วัน — อ่อนแอกว่า ${mktLabel} (ระวังเงินไหลออก)</span>`;
    }
  }

  container.innerHTML = '';
  const theme = getChartTheme();
  const chart = LightweightCharts.createChart(container, {
    width: container.clientWidth || 800,
    height: container.clientHeight || 190,
    layout: { background: { color: theme.bg2 }, textColor: theme.text },
    grid: { vertLines: { color: theme.border }, horzLines: { color: theme.border } },
    timeScale: { borderColor: theme.border },
    leftPriceScale: { visible: false },
    rightPriceScale: { visible: true, borderColor: theme.border, minimumWidth: 72 },
  });
  const ro = new ResizeObserver(entries => {
    for (const entry of entries) {
      if (entry.contentRect.width > 0 && entry.contentRect.height > 0) chart.resize(entry.contentRect.width, entry.contentRect.height);
    }
  });
  ro.observe(container);
  container._resizeObserver = ro;

  const rsSeries = chart.addAreaSeries({
    priceScaleId: 'right',
    lineColor: '#1d4ed8',
    topColor: 'rgba(29, 78, 216, 0.18)',
    bottomColor: 'rgba(29, 78, 216, 0.02)',
    lineWidth: 2,
    title: `RS`,
  });
  rsSeries.setData(rsData);

  if (sma50.length) {
    const smaLine = chart.addLineSeries({
      priceScaleId: 'right',
      color: '#b45309',
      lineWidth: 1,
      lineStyle: 2,
      title: 'SMA50',
      lastValueVisible: false,
      priceLineVisible: false,
    });
    smaLine.setData(sma50);
  }
  window._inspectorActiveTrendData = rsData;
  chart.timeScale().fitContent();
  syncInspectorCharts(chart);
  if (document.getElementById('toggleTrendOverlay')?.checked) toggleTrendOverlay();
}

async function renderMacroDriverChart(containerId) {
  const container = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
  const sub = document.getElementById('inspectorTrendSubtitle');
  if (!container) return;
  if (container._resizeObserver) { container._resizeObserver.disconnect(); delete container._resizeObserver; }

  const isTH = typeof currentMarket !== 'undefined' && currentMarket === 'TH';
  const macroSym = isTH ? 'THB=X' : '^TNX';
  const macroTitle = isTH ? 'USD/THB (ค่าเงินบาท)' : 'US 10Y Treasury Yield (%)';

  container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">⏳ กำลังโหลดข้อมูล ${macroTitle}…</div>`;
  try {
    let bars = window._macroDriverCache[macroSym];
    if (!bars) {
      const res = await fetch(`/api/history/${encodeURIComponent(macroSym)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      bars = await res.json();
      if (Array.isArray(bars) && bars.length) window._macroDriverCache[macroSym] = bars;
    }
    if (CURRENT_TREND_MODE !== 'macro') return;
    if (!Array.isArray(bars) || bars.length < 20) {
      container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">ไม่มีข้อมูล ${macroTitle}</div>`;
      return;
    }

    const prices = window._inspectorPrices;
    const startDt = Array.isArray(prices) && prices.length ? prices[0].time : null;
    const endDt = Array.isArray(prices) && prices.length ? prices[prices.length - 1].time : null;
    const alignedBars = startDt ? bars.filter(b => b.time >= startDt && b.time <= endDt) : bars;
    const srcBars = alignedBars.length >= 15 ? alignedBars : bars;

    const lineData = srcBars.map(b => ({ time: b.time, value: Number(b.close.toFixed(3)) }));
    const sma20 = lineData.map((_, i) => i < 19 ? null : {
      time: lineData[i].time,
      value: Number((lineData.slice(i - 19, i + 1).reduce((a, b) => a + b.value, 0) / 20).toFixed(3)),
    }).filter(Boolean);

    const latest = lineData[lineData.length - 1].value;
    const latestSma = sma20.length ? sma20[sma20.length - 1].value : latest;
    if (sub) {
      if (isTH) {
        sub.innerHTML = latest > latestSma
          ? `<span style="color:var(--red)">⚠️ USD/THB (${latest.toFixed(2)}) สูงกว่า SMA20 — บาทอ่อนค่า กดดัน Fund Flow หุ้นใหญ่ไทย</span>`
          : `<span style="color:var(--green)">🟢 USD/THB (${latest.toFixed(2)}) ต่ำกว่า SMA20 — บาทแข็งค่า เอื้อต่อ Fund Flow ไหลเข้า SET</span>`;
      } else {
        sub.innerHTML = latest > latestSma
          ? `<span style="color:var(--red)">⚠️ US 10Y Yield (${latest.toFixed(2)}%) สูงกว่า SMA20 — ดอกเบี้ยขาขึ้น กดดันหุ้น Growth/Tech</span>`
          : `<span style="color:var(--green)">🟢 US 10Y Yield (${latest.toFixed(2)}%) อ่อนตัวต่ำกว่า SMA20 — ลดแรงกดดัน Valuation</span>`;
      }
    }

    container.innerHTML = '';
    const theme = getChartTheme();
    const chart = LightweightCharts.createChart(container, {
      width: container.clientWidth || 800,
      height: container.clientHeight || 190,
      layout: { background: { color: theme.bg2 }, textColor: theme.text },
      grid: { vertLines: { color: theme.border }, horzLines: { color: theme.border } },
      timeScale: { borderColor: theme.border },
      leftPriceScale: { visible: false },
      rightPriceScale: { visible: true, borderColor: theme.border, minimumWidth: 72 },
    });
    const ro = new ResizeObserver(entries => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0 && entry.contentRect.height > 0) chart.resize(entry.contentRect.width, entry.contentRect.height);
      }
    });
    ro.observe(container);
    container._resizeObserver = ro;

    const mSeries = chart.addAreaSeries({
      priceScaleId: 'right',
      lineColor: '#6d28d9',
      topColor: 'rgba(109, 40, 217, 0.16)',
      bottomColor: 'rgba(109, 40, 217, 0.02)',
      lineWidth: 2,
      title: isTH ? 'USD/THB' : 'US 10Y',
    });
    mSeries.setData(lineData);

    if (sma20.length) {
      const smaLine = chart.addLineSeries({
        priceScaleId: 'right',
        color: '#b45309',
        lineWidth: 1,
        lineStyle: 2,
        title: 'SMA20',
        lastValueVisible: false,
        priceLineVisible: false,
      });
      smaLine.setData(sma20);
    }
    window._inspectorActiveTrendData = lineData;
    chart.timeScale().fitContent();
    syncInspectorCharts(chart);
    if (document.getElementById('toggleTrendOverlay')?.checked) toggleTrendOverlay();
  } catch (e) {
    container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">โหลดข้อมูล ${macroTitle} ไม่สำเร็จ: ${e.message}</div>`;
  }
}

function renderStockPeTrendChart(containerId, v) {
  const container = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
  const sub = document.getElementById('inspectorTrendSubtitle');
  if (!container) return;

  if (container._resizeObserver) {
    container._resizeObserver.disconnect();
    delete container._resizeObserver;
  }

  const series = Array.isArray(v?.pe_series) ? v.pe_series : [];
  if (series.length < 2) {
    container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">ยังไม่มีข้อมูลงบ 5 ปีสำหรับวาดกราฟ Trend P/E ของ ${v?.symbol || ''}</div>`;
    if (sub) sub.textContent = 'ไม่มีข้อมูลงบ 5 ปี';
    return;
  }
  const prices = window._inspectorPrices;
  const startDt = Array.isArray(prices) && prices.length ? prices[0].time : null;
  const alignedSeries = startDt ? series.filter(pt => pt.time >= startDt) : series;
  const plotSeries = alignedSeries.length >= 4 ? alignedSeries : series;

  if (sub) {
    sub.textContent = `Cheap ${v.pe_low_band ?? '—'}x · 5Y Mean ${v.pe_mean_5y ?? '—'}x · Exp ${v.pe_high_band ?? '—'}x · Fwd ${v.forward_pe ?? '—'}x (${v.valuation_signal || v.pe_zone})`;
  }

  container.innerHTML = '';
  const theme = getChartTheme();
  const chart = LightweightCharts.createChart(container, {
    width: container.clientWidth || 800,
    height: container.clientHeight || 190,
    layout: { background: { color: theme.bg2 }, textColor: theme.text },
    grid: { vertLines: { color: theme.border }, horzLines: { color: theme.border } },
    timeScale: { borderColor: theme.border },
    leftPriceScale: { visible: false },
    rightPriceScale: { visible: true, borderColor: theme.border, minimumWidth: 72 },
  });

  const ro = new ResizeObserver(entries => {
    for (const entry of entries) {
      if (entry.contentRect.width > 0 && entry.contentRect.height > 0) {
        chart.resize(entry.contentRect.width, entry.contentRect.height);
      }
    }
  });
  ro.observe(container);
  container._resizeObserver = ro;

  const peSeries = chart.addAreaSeries({
    priceScaleId: 'right',
    lineColor: '#1d4ed8',
    topColor: 'rgba(29, 78, 216, 0.20)',
    bottomColor: 'rgba(29, 78, 216, 0.02)',
    lineWidth: 2,
    title: 'P/E',
  });
  const peData = plotSeries.map(pt => ({ time: pt.time, value: pt.value }));
  peSeries.setData(peData);

  if (v.pe_low_band) {
    peSeries.createPriceLine({ price: Number(v.pe_low_band), color: '#0f766e', lineWidth: 1, lineStyle: 3, axisLabelVisible: false, title: `Cheap ${v.pe_low_band}x` });
  }
  if (v.pe_mean_5y) {
    peSeries.createPriceLine({ price: Number(v.pe_mean_5y), color: '#b45309', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: `5Y Mean ${v.pe_mean_5y}x` });
  }
  if (v.pe_high_band) {
    peSeries.createPriceLine({ price: Number(v.pe_high_band), color: '#be123c', lineWidth: 1, lineStyle: 3, axisLabelVisible: false, title: `Exp ${v.pe_high_band}x` });
  }
  if (v.forward_pe) {
    peSeries.createPriceLine({ price: Number(v.forward_pe), color: '#6d28d9', lineWidth: 2, lineStyle: 2, axisLabelVisible: false, title: `Fwd P/E ${v.forward_pe}x` });
  }

  window._inspectorActiveTrendData = peData;
  chart.timeScale().fitContent();
  syncInspectorCharts(chart);
  if (document.getElementById('toggleTrendOverlay')?.checked) toggleTrendOverlay();
}

async function loadMarketCapeTrend() {
  if (typeof currentMarket !== 'undefined' && currentMarket !== 'US') return;
  const reqSeq = window._marketReqSeq || 0;
  const container = document.getElementById('capeTrendChart');
  const sel = document.getElementById('capeMonthsSelect');
  if (!container) return;
  const months = sel ? parseInt(sel.value || '120', 10) : 120;
  try {
    const res = await fetch(`/api/market-cape?months=${months}`);
    const data = await res.json();
    if ((window._marketReqSeq || 0) !== reqSeq || (typeof currentMarket !== 'undefined' && currentMarket !== 'US')) return;
    if (!data || !data.ok || !Array.isArray(data.series) || !data.series.length) {
      const g = document.getElementById('capeGuidance');
      if (g) g.textContent = '⚠️ ไม่สามารถโหลดข้อมูล Shiller CAPE ได้ในขณะนี้';
      return;
    }

    const zoneColors = { CHEAP: 'var(--green)', FAIR: 'var(--cyan)', ELEVATED: 'var(--gold)', EXPENSIVE: 'var(--red)' };
    const zCol = zoneColors[data.zone] || 'var(--text)';
    const curEl = document.getElementById('capeCurrent');
    const zoneEl = document.getElementById('capeZone');
    const meanEl = document.getElementById('capeMean');
    const pctEl = document.getElementById('capePercentile');
    const guidEl = document.getElementById('capeGuidance');
    if (curEl) { curEl.textContent = `${Number(data.current_cape).toFixed(2)}x`; curEl.style.color = zCol; }
    if (zoneEl) { zoneEl.textContent = data.zone || '—'; zoneEl.style.color = zCol; }
    if (meanEl) meanEl.textContent = `${data.all_time_mean}x / ${data.all_time_median}x`;
    if (pctEl) pctEl.textContent = `${data.percentile}%`;
    if (guidEl) guidEl.textContent = `As of ${data.as_of} (${data.source}) — ${data.guidance || ''}`;

    const stripCape = document.getElementById('verdictMacroVal');
    if (stripCape && typeof currentMarket !== 'undefined' && currentMarket === 'US') {
      stripCape.textContent = `CAPE ${Number(data.current_cape).toFixed(1)}x (${data.zone})`;
      stripCape.style.color = zCol;
    }

    if (container._resizeObserver) {
      container._resizeObserver.disconnect();
      delete container._resizeObserver;
    }
    container.innerHTML = '';
    const theme = getChartTheme();
    const chart = LightweightCharts.createChart(container, {
      width: container.clientWidth || 600,
      height: container.clientHeight || 250,
      layout: { background: { color: theme.bg2 }, textColor: theme.text },
      grid: { vertLines: { color: theme.border }, horzLines: { color: theme.border } },
      timeScale: { borderColor: theme.border, rightOffset: 10 },
      leftPriceScale: { visible: true, borderColor: theme.border },
      rightPriceScale: { visible: false },
    });
    const ro = new ResizeObserver(entries => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0 && entry.contentRect.height > 0) {
          chart.resize(entry.contentRect.width, entry.contentRect.height);
        }
      }
    });
    ro.observe(container);
    container._resizeObserver = ro;

    const areaSeries = chart.addAreaSeries({
      priceScaleId: 'left',
      lineColor: '#1d4ed8',
      topColor: 'rgba(29, 78, 216, 0.22)',
      bottomColor: 'rgba(29, 78, 216, 0.02)',
      lineWidth: 2,
      title: 'Shiller CAPE',
    });
    areaSeries.setData(data.series.map(pt => ({ time: pt.time, value: pt.value })));

    if (data.all_time_mean) {
      areaSeries.createPriceLine({ price: data.all_time_mean, color: '#0f766e', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: `Mean ${data.all_time_mean}x` });
    }
    areaSeries.createPriceLine({ price: 25, color: '#b45309', lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: 'Elevated 25x' });
    areaSeries.createPriceLine({ price: 32, color: '#be123c', lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: 'Expensive 32x' });

    chart.timeScale().fitContent();
  } catch (err) {
    const g = document.getElementById('capeGuidance');
    if (g) g.textContent = `⚠️ โหลด Shiller CAPE ล้มเหลว: ${err.message}`;
  }
}
