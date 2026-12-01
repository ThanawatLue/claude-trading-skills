const LEGENDS = {
  breadth: {
    title: '📊 คู่มือ: Market Breadth Score',
    html: `<div class="legend-section">
      <h3>คะแนนสุขภาพตลาด (0–100)</h3>
      <div class="legend-row"><div class="legend-symbol" style="color:#00e676">🟢 80-100</div><div class="legend-desc"><strong>Strong</strong> — แข็งแรงมาก ซื้อได้เต็มที่</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:#8bc34a">🟢 60-79</div><div class="legend-desc"><strong>Healthy</strong> — ตลาดดี เดินหน้าต่อ</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:#ffd700">🟡 40-59</div><div class="legend-desc"><strong>Neutral</strong> — ไม่ชัดเจน เลือกหุ้นมากขึ้น</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:#ff9800">🟠 20-39</div><div class="legend-desc"><strong>Weakening</strong> — ตลาดอ่อน ลดความเสี่ยง</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:#f44336">🔴 0-19</div><div class="legend-desc"><strong>Critical</strong> — อันตราย ⛔ อย่าซื้อเพิ่ม</div></div>
      <h3 style="margin-top:12px">Theory: Stan Weinstein's Stage Analysis</h3>
      <p style="font-size:.8rem;color:var(--muted)">วิเคราะห์สุขภาพตลาดโดยดูจาก "จำนวนหุ้นที่เต้นระบำตามตลาด" ไม่ใช่แค่ดัชนีเดียว</p>
      <div class="legend-row"><div class="legend-symbol">High Score</div><div class="legend-desc">ตลาดอยู่ใน Stage 2 (ขาขึ้น) หุ้นส่วนใหญ่มีส่วนร่วม — เทรดได้เต็มที่</div></div>
      <div class="legend-row"><div class="legend-symbol">Low Score</div><div class="legend-desc">ตลาดอยู่ใน Stage 4 (ขาลง) หรือเปราะบาง — ควรลดพอร์ตหรือถือเงินสด</div></div>
      <div class="legend-row"><div class="legend-symbol">Components</div><div class="legend-desc">ดู % หุ้นเหนือเส้น SMA 200, 150, 50 วัน และ Advance-Decline Line</div></div>
    </div>`
  },
  uptrend: {
    title: '📈 คู่มือ: Uptrend Ratio Score',
    html: `<div class="legend-section">
      <h3>Uptrend Analyzer วัดอะไร?</h3>
      <div class="legend-desc" style="margin-bottom:12px">วัดว่า % ของหุ้นในตลาดที่อยู่ใน uptrend จริงๆ — ต่างจาก Breadth ที่วัด MA crossing</div>
      <h3>Zone</h3>
      <div class="legend-row"><div class="legend-symbol"><span class="zone-StrongBull">Strong Bull</span></div><div class="legend-desc">80%+ ของหุ้นอยู่ใน uptrend — ซื้อเต็มที่</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="zone-Bull">Bull</span></div><div class="legend-desc">ตลาดขาขึ้นกว้าง — เปิด position ใหม่ได้</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="zone-Neutral">Neutral</span></div><div class="legend-desc">ตลาดผสม — เลือกเฉพาะหุ้นแข็งแกร่ง</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="zone-Cautious">Cautious</span></div><div class="legend-desc">ตลาดอ่อนแอ — ลด size ลง</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="zone-Bear">Bear</span></div><div class="legend-desc">ขาลง — ถือเงินสด</div></div>
    </div>`
  },
  ibd: {
    title: '📉 คู่มือ: IBD Distribution Day Monitor',
    html: `<div class="legend-section">
      <h3>Distribution Day คืออะไร?</h3>
      <div class="legend-desc">วันที่ดัชนีปิดลดลง ≥0.2% พร้อมปริมาณสูงกว่าวันก่อน — สัญญาณ Institutional Selling</div>
      <h3 style="margin-top:12px">ระดับความเสี่ยง</h3>
      <div class="legend-row"><div class="legend-symbol"><span class="risk-NORMAL">NORMAL</span></div><div class="legend-desc">DD น้อย ตลาดปกติ</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="risk-CAUTION">CAUTION</span></div><div class="legend-desc">เริ่มระวัง ลด position size</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="risk-HIGH">HIGH</span></div><div class="legend-desc">หยุดซื้อใหม่ เพิ่มเงินสด</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="risk-SEVERE">SEVERE</span></div><div class="legend-desc">ขายออก รอ Follow-Through Day</div></div>
      <h3 style="margin-top:12px">Theory: William O'Neil's Distribution Days</h3>
      <p style="font-size:.8rem;color:var(--muted)">ตรวจจับ "รอยเท้าของรายใหญ่" ผ่านดัชนี (S&P500 / NASDAQ)</p>
      <div class="legend-row"><div class="legend-symbol">Distribution Day</div><div class="legend-desc">วันที่ดัชนีปิดลบพร้อมวอลุ่มสูงกว่าวันก่อน — รายใหญ่เริ่มทิ้งของ</div></div>
      <div class="legend-row"><div class="legend-symbol">DD Count</div><div class="legend-desc">สะสมเกิน 5-6 วันในช่วงสั้นๆ = สัญญาณจบคะแนนขาขึ้น (Market Top)</div></div>
    </div>`
  },
  exposure: {
    title: '🛡️ คู่มือ: Exposure Coach',
    html: `<div class="legend-section">
      <h3>Theory: Progressive Exposure (Minervini)</h3>
      <p style="font-size:.8rem;color:var(--muted)">"ความเสี่ยงมาก่อนกำไรเสมอ" — ปรับขนาดพอร์ตตามความง่ายของตลาด</p>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--red)">CASH_PRIORITY</div><div class="legend-desc">ตลาดอันตราย ⛔ ถือเงินสดไว้ก่อน ไม่ควรซื้อ (composite &lt; 30)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--red)">REDUCE_ONLY</div><div class="legend-desc">ตลาดเสี่ยงสูง ให้ขายหุ้นที่เริ่มเสียทรง ห้ามซื้อเพิ่ม (composite &lt; 50)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--green)">NEW_ENTRY_ALLOWED</div><div class="legend-desc">ตลาดเป็นใจ ให้ขยายฐานการลงทุนได้ตาม Exposure Ceiling (composite ≥ 50)</div></div>
    </div>`
  },
  vcp: {
    title: '🔍 คู่มือ: VCP & SEPA Strategy',
    html: `<div class="legend-section">
      <h3>Theory: Mark Minervini's VCP Pattern</h3>
      <p style="font-size:.8rem;color:var(--muted)">ค้นหา "หุ้นที่มีพลังแฝง" ผ่านการบีบตัวของราคา (Volatility Contraction)</p>
      <div class="legend-row"><div class="legend-symbol">Trend Template</div><div class="legend-desc">หุ้นต้องเป็นขาขึ้น Stage 2 (SMA เรียงตัวสวย) ก่อนสแกน</div></div>
      <div class="legend-row"><div class="legend-symbol">Contractions</div><div class="legend-desc">การบีบตัวของราคา (T1, T2, T3) ที่แคบลงเรื่อยๆ พร้อมวอลุ่มแห้งสนิท</div></div>
      <div class="legend-row"><div class="legend-symbol">Pivot Point</div><div class="legend-desc">จุดตัดสินใจที่ราคาจะ "ระเบิด" (Breakout) ออกจากฐานราคาที่แคบที่สุด</div></div>

      <h3 style="margin-top:12px">State ของหุ้น (Execution State)</h3>
      <div class="legend-row"><div class="legend-symbol"><span class="state-pill bg-green">Pre-breakout</span></div><div class="legend-desc">กำลังสะสมพลัง ใกล้ Pivot — น่าสนใจที่สุด</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="state-pill bg-green">Breakout</span></div><div class="legend-desc">ผ่าน Pivot แล้ว — ยังเป็นโอกาสถ้าไม่เกิน 5% จากจุดซื้อ</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="state-pill bg-orange">Extended</span></div><div class="legend-desc">ขึ้นมาแล้ว (5-10%) — เสี่ยงถ้าจะไล่ราคา รอ Pullback</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="state-pill bg-red">Overextended</span></div><div class="legend-desc">ราคาห่างจากเส้นค่าเฉลี่ยมากเกินไป (>50% จาก SMA200) — ห้ามซื้อเด็ดขาด</div></div>
      <div class="legend-row"><div class="legend-symbol"><span class="state-pill bg-red">Damaged</span></div><div class="legend-desc">Pattern เสียหาย หรือหลุดแนวรับสำคัญ — หลีกเลี่ยง</div></div>

      <h3 style="margin-top:12px">Dynamic Pattern Stats</h3>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">Context-Aware</div><div class="legend-desc">สแกนแพทเทิร์นล่าสุด (Breakout, Volume Climax ฯลฯ) แล้วคำนวณ <strong>Win Rate</strong> ถ้ายอมถือข้ามวัน</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--green)">Win Rate &gt;60%</div><div class="legend-desc">โอกาสชนะสูง ให้ <strong>ถือข้ามวัน (Hold/Buy ATC)</strong></div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--red)">Win Rate ต่ำ</div><div class="legend-desc">แนวโน้มไม่ดี ให้ <strong>ชิงขายทำกำไร หรือ ชะลอการซื้อ</strong></div></div>
    </div>`
  },
  breakout: {
    title: '🎯 คู่มือ: Breakout Trade Plan',
    html: `<div class="legend-section">
      <h3>Theory: Van Tharp's R-Multiple & Risk Management</h3>
      <div class="legend-row"><div class="legend-symbol">Signal Entry</div><div class="legend-desc">จุดเข้าซื้อที่ดีที่สุด (Pivot + 0.1%)</div></div>
      <div class="legend-row"><div class="legend-symbol">Stop Loss</div><div class="legend-desc">จุดที่ทฤษฎีผิดทาง (Natural Low) — ห้ามฝืนถือ</div></div>
      <div class="legend-row"><div class="legend-symbol">Target (2R)</div><div class="legend-desc">เป้าหมายกำไรขั้นต่ำ (ต้องเป็น 2 เท่าของความเสี่ยงเพื่อให้กำไรสุทธิเป็นบวก)</div></div>
      <div class="legend-row"><div class="legend-symbol">Position Size</div><div class="legend-desc">คำนวณจำนวนหุ้นให้เสียเงินไม่เกิน X% ของพอร์ตหากผิดทาง</div></div>
    </div>`
  },
  downtrend: {
    title: '⏱️ คู่มือ: Downtrend Duration Analysis',
    html: `<div class="legend-section">
      <h3>Theory: Historical Cycle Statistics</h3>
      <div class="legend-desc" style="margin-bottom:12px">วิเคราะห์ข้อมูลในอดีตว่าช่วงตลาดขาลงมักจะกินเวลากี่วัน เพื่อให้เรา "ไม่รีบเข้าซื้อเร็วเกินไป" ในช่วงที่ตลาดยังปรับฐานไม่จบ</div>
      <div class="legend-row"><div class="legend-symbol">Median Case</div><div class="legend-desc">ระยะเวลาปกติที่การพักตัวมักจะจบลง</div></div>
    </div>`
  },
  earnings: {
    title: '📈 คู่มือ: Earnings Trade Analyzer',
    html: `<div class="legend-section">
      <h3>5-Factor Scoring System (Post-Earnings Drift)</h3>
      <div class="legend-row"><div class="legend-symbol">Gap & Go</div><div class="legend-desc">ค้นหาหุ้นที่เบรกเอาท์ด้วยแรงกระโดดหลังงบออก (Positive Surprise)</div></div>
      <div class="legend-row"><div class="legend-symbol">Grade A</div><div class="legend-desc">โมเมนตัมแข็งแกร่งที่สุด — มีโอกาสวิ่งต่อได้หลายสัปดาห์</div></div>
    </div>`
  },
  canslim: {
    title: '🏆 คู่มือ: CANSLIM Screener',
    html: `<div class="legend-section">
      <h3>Theory: William O'Neil's CANSLIM</h3>
      <p style="font-size:.8rem;color:var(--muted)">7 ปัจจัยที่หุ้นชั้นนำต้องมีก่อนวิ่งใหญ่ (Phase 3 — Full 7 components)</p>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">C — Current Earnings</div><div class="legend-desc">กำไรไตรมาสล่าสุด +25%+ YoY (น้ำหนัก 15%)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">A — Annual Growth</div><div class="legend-desc">กำไรรายปี CAGR +25%+ ใน 3 ปี (น้ำหนัก 15%)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">N — New High/Product</div><div class="legend-desc">ราคาใกล้ 52-week high หรือมีผลิตภัณฑ์ใหม่ (น้ำหนัก 15%)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">S — Supply/Demand</div><div class="legend-desc">Up/Down Volume Ratio สะสมแบบ Accumulation (น้ำหนัก 15%)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">L — Leadership RS</div><div class="legend-desc">RS Percentile ≥80 — หุ้นต้องแข็งแกร่งกว่า S&P500 (น้ำหนัก 15%)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">I — Institutional</div><div class="legend-desc">Institutional holders ≥30 คน หรือ ownership ≥20% (น้ำหนัก 10%)</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">M — Market Direction</div><div class="legend-desc">ตลาดต้องอยู่ใน uptrend — ห้ามซื้อในตลาดขาลง (น้ำหนัก 15%)</div></div>

      <h3 style="margin-top:12px">Dynamic Pattern Stats</h3>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--cyan)">Context-Aware</div><div class="legend-desc">สแกนแพทเทิร์นล่าสุด (Breakout, Volume Climax ฯลฯ) แล้วคำนวณ <strong>Win Rate</strong> ถ้ายอมถือข้ามวัน</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--green)">Win Rate &gt;60%</div><div class="legend-desc">โอกาสชนะสูง ให้ <strong>ถือข้ามวัน (Hold/Buy ATC)</strong></div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--red)">Win Rate ต่ำ</div><div class="legend-desc">แนวโน้มไม่ดี ให้ <strong>ชิงขายทำกำไร หรือ ชะลอการซื้อ</strong></div></div>

      <h3 style="margin-top:12px">Score Interpretation</h3>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--green)">≥90 Exceptional+</div><div class="legend-desc">Multi-bagger setup — all components near-perfect</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--green)">70-89 Strong</div><div class="legend-desc">Solid CANSLIM candidate — consider buying</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--gold)">50-69 Average</div><div class="legend-desc">Watchlist — wait for improvement</div></div>
      <div class="legend-row"><div class="legend-symbol" style="color:var(--red)">&lt;50 Weak</div><div class="legend-desc">Avoid — does not meet CANSLIM criteria</div></div>
    </div>`
  },
  tools: {
    title: '🛠️ ทฤษฎีเบื้องหลัง Indicators',
    html: `<div class="legend-section">
      <div class="legend-row"><div class="legend-symbol">SMA 200/150</div><div class="legend-desc">Long-term Trend — ถ้าราคาอยู่ใต้เส้นนี้ ห้ามซื้อเด็ดขาด (Stage 4)</div></div>
      <div class="legend-row"><div class="legend-symbol">RS Rank</div><div class="legend-desc">Relative Strength (O'Neil) — หุ้นต้องแข็งแกร่งกว่าตลาด (เป้า >80)</div></div>
      <div class="legend-row"><div class="legend-symbol">ATR</div><div class="legend-desc">Average True Range — วัดความผันผวนเพื่อตั้งจุด Stop Loss ที่เหมาะสม</div></div>
      <div class="legend-row"><div class="legend-symbol">VCP</div><div class="legend-desc">Volatility Contraction — การสะสมพลังของราคาก่อนการวิ่งรอบใหญ่</div></div>
    </div>`
  }
};

function showLegend(key) {
  if (!LEGENDS[key]) return;
  document.getElementById('modalTitle').textContent = LEGENDS[key].title;
  let html = LEGENDS[key].html;
  const benchmarkName = (typeof currentMarket !== 'undefined' && currentMarket === 'TH') ? 'SET Index' : 'S&P500';
  html = html.replace(/S&amp;P500/g, benchmarkName).replace(/S&P500/g, benchmarkName);
  document.getElementById('modalBody').innerHTML = html;
  document.getElementById('modalOverlay').classList.add('open');
}

function closeModal() {
  document.getElementById('modalOverlay').classList.remove('open');
}
