/* Portfolio vs Benchmark (^SET.BK / SPY) Chart & Signal Ledger Strategy Replay */

let _benchChartInstance = null;
let _benchResizeObserver = null;
let _currentReplayHorizon = 20;

function _fmtSignedPct(val) {
  if (val == null || Number.isNaN(Number(val))) return '--';
  const n = Number(val);
  return `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;
}

function _colorForSigned(val) {
  if (val == null || Number.isNaN(Number(val))) return 'var(--muted)';
  const n = Number(val);
  if (n > 0) return 'var(--green)';
  if (n < 0) return 'var(--red)';
  return 'var(--text)';
}

async function loadPerformanceBenchmark() {
  const mkt = typeof currentMarket !== 'undefined' ? currentMarket : 'TH';
  const statusEl = document.getElementById('benchStatusBadge');
  const noteEl = document.getElementById('benchSummaryNote');
  const chartBox = document.getElementById('benchmarkEquityChart');
  if (!chartBox) return;

  if (statusEl) statusEl.textContent = 'Loading...';
  try {
    const res = await fetch(`/api/analytics/benchmark?market=${encodeURIComponent(mkt)}`);
    const data = await res.json();
    if (!res.ok || data.error) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    renderPerformanceBenchmark(data);
  } catch (err) {
    if (statusEl) statusEl.textContent = 'Error';
    if (noteEl) noteEl.textContent = `ไม่สามารถโหลด Benchmark ได้: ${err.message}`;
    chartBox.innerHTML = `<div style="padding:28px;text-align:center;color:var(--red);font-size:.84rem">โหลดข้อมูล Benchmark ไม่สำเร็จ (${err.message})</div>`;
  }
}

function renderPerformanceBenchmark(data) {
  const s = data.summary || {};
  const portfolios = data.portfolios || {};
  const titleEl = document.getElementById('benchCardTitle');
  const statusEl = document.getElementById('benchStatusBadge');
  const noteEl = document.getElementById('benchSummaryNote');
  const portRetEl = document.getElementById('benchPortRet');
  const idxLblEl = document.getElementById('benchIdxLabel');
  const idxRetEl = document.getElementById('benchIdxRet');
  const alphaEl = document.getElementById('benchAlpha');
  const ddEl = document.getElementById('benchMaxDd');
  const splitsEl = document.getElementById('benchPortfolioSplits');
  const chartBox = document.getElementById('benchmarkEquityChart');

  if (titleEl) {
    titleEl.textContent = `Portfolio vs ${data.benchmark_label || data.benchmark_symbol} (${data.market})`;
  }
  if (idxLblEl) {
    idxLblEl.textContent = data.benchmark_label || data.benchmark_symbol || 'Benchmark';
  }
  if (statusEl) {
    statusEl.textContent = `${data.start_date || '--'} → ${data.end_date || '--'}`;
  }
  if (portRetEl) {
    portRetEl.textContent = _fmtSignedPct(s.portfolio_return_pct);
    portRetEl.style.color = _colorForSigned(s.portfolio_return_pct);
  }
  if (idxRetEl) {
    idxRetEl.textContent = _fmtSignedPct(s.benchmark_return_pct);
    idxRetEl.style.color = _colorForSigned(s.benchmark_return_pct);
  }
  if (alphaEl) {
    alphaEl.textContent = _fmtSignedPct(s.alpha_pct);
    alphaEl.style.color = _colorForSigned(s.alpha_pct);
  }
  if (ddEl) {
    const pdd = s.portfolio_max_dd_pct != null ? `${Number(s.portfolio_max_dd_pct).toFixed(2)}%` : '--';
    const bdd = s.benchmark_max_dd_pct != null ? `${Number(s.benchmark_max_dd_pct).toFixed(2)}%` : '--';
    ddEl.textContent = `${pdd} / ${bdd}`;
  }
  if (noteEl) {
    const alphaTxt = s.alpha_pct == null
      ? 'ยังไม่มีข้อมูลดัชนีอ้างอิง'
      : (s.alpha_pct >= 0
        ? `พอร์ตชนะ ${data.benchmark_label} อยู่ ${_fmtSignedPct(s.alpha_pct)}`
        : `พอร์ตยังตามหลัง ${data.benchmark_label} อยู่ ${_fmtSignedPct(s.alpha_pct)}`);
    noteEl.textContent = `ฐานทุนอ้างอิง ${data.currency}${Number(data.initial_capital || 0).toLocaleString()} · ปิดแล้ว ${s.closed_trades || 0} ไม้ (ถืออยู่ ${s.open_trades || 0} ไม้) · ${alphaTxt}`;
  }

  if (splitsEl) {
    const q = portfolios.quant || {};
    const j = portfolios.jules || {};
    const fmtSlice = (label, item, accent) => {
      const wr = item.win_rate != null ? `${(item.win_rate * 100).toFixed(1)}%` : '--';
      const avgR = item.avg_r != null ? `${item.avg_r >= 0 ? '+' : ''}${Number(item.avg_r).toFixed(2)}R` : '--';
      return `<div style="padding:6px 10px;border:1px solid var(--border);border-radius:8px;background:var(--bg3)">
        <strong style="color:${accent}">${label}</strong>:
        ${item.wins || 0}W/${item.losses || 0}L (WR ${wr}) · Avg ${avgR} ·
        <span style="font-weight:700;color:${_colorForSigned(item.return_pct)}">${_fmtSignedPct(item.return_pct)}</span>
      </div>`;
    };
    splitsEl.innerHTML =
      fmtSlice('Quant Champion', q, '#0f766e') +
      fmtSlice('Jules AI Fund', j, '#7c3aed');
  }

  if (!chartBox || typeof LightweightCharts === 'undefined') return;
  if (_benchResizeObserver) {
    _benchResizeObserver.disconnect();
    _benchResizeObserver = null;
  }
  if (_benchChartInstance) {
    try { _benchChartInstance.remove(); } catch (_) {}
    _benchChartInstance = null;
  }

  const series = data.series || {};
  const portPts = series.portfolio || [];
  const benchPts = series.benchmark || [];
  const quantPts = series.quant || [];

  if (!portPts.length && !benchPts.length) {
    chartBox.innerHTML = '<div style="padding:36px;text-align:center;color:var(--muted);font-size:.85rem">ยังไม่มีประวัติการเทรดสำหรับสร้างกราฟเทียบดัชนี</div>';
    return;
  }

  chartBox.innerHTML = '';
  const theme = typeof getChartTheme === 'function'
    ? getChartTheme()
    : { bg: '#ffffff', text: '#0f172a', border: '#e2e8f0' };

  const chart = LightweightCharts.createChart(chartBox, {
    width: chartBox.clientWidth || 720,
    height: 260,
    layout: {
      background: { type: 'solid', color: theme.bg },
      textColor: theme.text,
      fontSize: 11,
    },
    grid: {
      vertLines: { color: theme.border, style: 2 },
      horzLines: { color: theme.border, style: 2 },
    },
    rightPriceScale: {
      borderColor: theme.border,
    },
    timeScale: {
      borderColor: theme.border,
      timeVisible: false,
    },
    localization: {
      priceFormatter: (p) => `${p >= 0 ? '+' : ''}${Number(p).toFixed(2)}%`,
    },
  });
  _benchChartInstance = chart;

  if (benchPts.length) {
    const bSeries = chart.addLineSeries({
      color: '#64748b',
      lineWidth: 2,
      lineStyle: 2,
      title: data.benchmark_label || data.benchmark_symbol,
      priceLineVisible: false,
    });
    bSeries.setData(benchPts);
  }
  if (quantPts.length && (portfolios.quant?.closed_trades || 0) > 0) {
    const qSeries = chart.addLineSeries({
      color: '#0f766e',
      lineWidth: 2,
      title: 'Quant Champion %',
      priceLineVisible: false,
    });
    qSeries.setData(quantPts);
  }
  if (portPts.length) {
    const pSeries = chart.addLineSeries({
      color: '#2563eb',
      lineWidth: 2.5,
      title: 'Total Portfolio %',
      priceLineVisible: false,
    });
    pSeries.setData(portPts);
  }

  chart.timeScale().fitContent();

  if (typeof ResizeObserver !== 'undefined') {
    _benchResizeObserver = new ResizeObserver(() => {
      if (chartBox.clientWidth > 0 && _benchChartInstance) {
        _benchChartInstance.applyOptions({ width: chartBox.clientWidth });
      }
    });
    _benchResizeObserver.observe(chartBox);
  }
}

function switchReplayHorizon(h) {
  _currentReplayHorizon = Number(h) || 20;
  document.querySelectorAll('.replay-horizon-btn').forEach((btn) => {
    const active = Number(btn.dataset.replayH) === _currentReplayHorizon;
    btn.classList.toggle('active', active);
    btn.style.background = active ? 'var(--cyan)' : 'var(--bg3)';
    btn.style.color = active ? '#000' : 'var(--text)';
    btn.style.fontWeight = active ? '700' : '500';
  });
  loadStrategyReplay(_currentReplayHorizon);
}

async function loadStrategyReplay(horizon = null) {
  const h = Number(horizon || _currentReplayHorizon || 20);
  _currentReplayHorizon = h;
  const mkt = typeof currentMarket !== 'undefined' ? currentMarket : 'TH';
  const tbody = document.getElementById('replayProfileRows');
  const srcWrap = document.getElementById('replayBySourceWrap');
  if (!tbody) return;

  tbody.innerHTML = '<tr><td colspan="7" style="color:var(--muted)">กำลังจำลองผลย้อนหลัง...</td></tr>';
  try {
    const res = await fetch(`/api/analytics/replay?market=${encodeURIComponent(mkt)}&horizon=${h}`);
    const data = await res.json();
    if (!res.ok || data.error) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    const profiles = data.profiles || [];
    if (!profiles.length) {
      tbody.innerHTML = '<tr><td colspan="7" style="color:var(--muted)">ยังไม่มีสัญญาณที่ครบอายุสำหรับจำลอง</td></tr>';
      return;
    }
    tbody.innerHTML = profiles
      .map((p) => {
        const wr = p.win_rate != null ? `${(p.win_rate * 100).toFixed(1)}%` : '--';
        const exp = p.expectancy_r != null ? `${p.expectancy_r >= 0 ? '+' : ''}${Number(p.expectancy_r).toFixed(3)}R` : '--';
        const pf = p.profit_factor != null ? Number(p.profit_factor).toFixed(2) : '--';
        return `<tr>
          <td><strong>${p.profile}</strong></td>
          <td>${p.trades}</td>
          <td>${wr}</td>
          <td style="font-weight:700;color:${_colorForSigned(p.expectancy_r)}">${exp}</td>
          <td>${pf}</td>
          <td style="font-weight:700;color:${_colorForSigned(p.compounded_return_pct)}">${_fmtSignedPct(p.compounded_return_pct)}</td>
          <td style="color:var(--red)">${p.max_drawdown_pct != null ? Number(p.max_drawdown_pct).toFixed(2) + '%' : '--'}</td>
        </tr>`;
      })
      .join('');

    if (srcWrap) {
      const bySource = (data.replay && data.replay.by_source) || [];
      if (bySource.length) {
        srcWrap.innerHTML = `<div style="display:flex;flex-wrap:wrap;gap:8px;font-size:.78rem;color:var(--muted)">
          <span style="font-weight:600;color:var(--text)">แยกตาม Source (${h}D, หักค่าคอม ${(data.replay?.params?.transaction_cost_bps || 0).toFixed(1)} bps):</span>
          ${bySource
            .map((s) => {
              const wr = s.win_rate != null ? `${(s.win_rate * 100).toFixed(0)}%` : '--';
              const exp = s.expectancy_r != null ? `${s.expectancy_r >= 0 ? '+' : ''}${Number(s.expectancy_r).toFixed(2)}R` : '--';
              return `<span style="padding:2px 8px;border:1px solid var(--border);border-radius:999px;background:var(--bg3)">
                <strong>${s.source}</strong>: N=${s.trades}, WR ${wr}, <span style="color:${_colorForSigned(s.expectancy_r)}">${exp}</span>
              </span>`;
            })
            .join('')}
        </div>`;
      } else {
        srcWrap.innerHTML = '';
      }
    }
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" style="color:var(--red)">Replay Error: ${err.message}</td></tr>`;
  }
}
