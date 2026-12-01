/* Valuation Overlay (5Y P/E Bands + Forward P/E) & S&P 500 Shiller CAPE Trend */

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
      renderStockPeTrendChart('inspectorPeChartContainer', v);
    }
  } catch (_) {
    // Non-blocking overlay
  }
}

function renderStockPeTrendChart(containerId, v) {
  const container = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
  if (!container) return;

  if (container._resizeObserver) {
    container._resizeObserver.disconnect();
    delete container._resizeObserver;
  }

  const series = Array.isArray(v?.pe_series) ? v.pe_series : [];
  if (series.length < 2) {
    container.innerHTML = `<div style="padding:24px;text-align:center;color:var(--muted);font-size:.82rem">ยังไม่มีข้อมูลงบ 5 ปีสำหรับวาดกราฟ Trend P/E ของ ${v?.symbol || ''}</div>`;
    return;
  }

  container.innerHTML = '';
  const theme = getChartTheme();
  const chart = LightweightCharts.createChart(container, {
    width: container.clientWidth || 800,
    height: container.clientHeight || 230,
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

  const peSeries = chart.addAreaSeries({
    priceScaleId: 'left',
    lineColor: '#1d4ed8',
    topColor: 'rgba(29, 78, 216, 0.20)',
    bottomColor: 'rgba(29, 78, 216, 0.02)',
    lineWidth: 2,
    title: 'Trailing P/E',
  });
  peSeries.setData(series.map(pt => ({ time: pt.time, value: pt.value })));

  if (v.pe_low_band) {
    peSeries.createPriceLine({ price: Number(v.pe_low_band), color: '#0f766e', lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: `Cheap ${v.pe_low_band}x` });
  }
  if (v.pe_mean_5y) {
    peSeries.createPriceLine({ price: Number(v.pe_mean_5y), color: '#b45309', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: `5Y Mean ${v.pe_mean_5y}x` });
  }
  if (v.pe_high_band) {
    peSeries.createPriceLine({ price: Number(v.pe_high_band), color: '#be123c', lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: `Exp ${v.pe_high_band}x` });
  }
  if (v.forward_pe) {
    peSeries.createPriceLine({ price: Number(v.forward_pe), color: '#6d28d9', lineWidth: 2, lineStyle: 2, axisLabelVisible: true, title: `Fwd P/E ${v.forward_pe}x` });
  }

  chart.timeScale().fitContent();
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
