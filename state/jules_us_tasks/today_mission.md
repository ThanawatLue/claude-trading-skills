# 🎯 Jules AI Fund (US): Daily Mission & Research Briefing
**วันที่:** 2026-12-28 | **สถานะพอร์ต:** ว่าง 4/4 ไม้ | **เงินทุนเริ่มต้น:** $1,000.00 USD

---

## 🧬 Trader DNA Memory (Gen 1)
Jules ต้องใช้กฎที่เรียนรู้มาในอดีตมาช่วยตัดสินใจเลือกลงทุน:
- 📜 Always verify positive revenue acceleration or sector momentum before entering.
- 📜 Avoid entering high-beta earnings plays immediately prior to binary release.
- 📜 Enforce minimum stop width floor >= 4.5% to protect against intraday noise whipouts.
- 📜 Two-Tier Scale-Out: Scale-out 33% at T1 (1.5R) and move stop to Breakeven (+0.05R buffer).
- 📜 Runner Trail to T2: Let remaining 67% ride to T2 (2.5R) with trailing ratchet active after 2.0R.
- 📜 Velocity Stall: Auto-exit stagnant trades after 7 days if peak MFE < 0.3R.
- 🛡️ **Two-Tier Scale-Out Engine:** แบ่งขายทำกำไร 33% ที่เป้า T1 (+1.5R) และเลื่อน Stop Loss ขึ้นมาที่ทุน (Breakeven + 1 Tick buffer) ทันทีเพื่อล็อกกำไร (สำหรับพอร์ต 100 หุ้นในตลาดไทย ให้เลื่อน Stop บังทุนเพื่อรันทั้งไม้)
- 🏃 **Runner Trail to T2:** ปล่อย 67% ที่เหลือวิ่งไปเป้า T2 (+2.5R) โดยเริ่ม Ratchet ปกป้องกำไรเมื่อถึง +2.0R (ล็อก +1.0R)
- ⏱️ **Velocity Stall Exit:** หากถือครบ 7 วันทำการแล้วราคาไม่ไปไหน (MFE < 0.3R) ระบบจะคัดทิ้งทันทีเพื่อรักษาความคุ้มค่าของเงินทุน
- 🎯 **Resistance-Aware Exits:** หากมีแนวต้านยอดเดิมขวางอยู่ก่อนเป้าหมาย ให้ตั้งเป้าขายทำกำไรที่แนวต้านร่วมกับเจ้ามือทันที

### ⚠️ ข้อผิดพลาดในอดีตที่ห้ามทำซ้ำ:
- ไม่มีข้อผิดพลาดซ้ำเดิมในประวัติ

---

## 🔍 รายชื่อหุ้นเป้าหมายวันนี้ (Top Scouted Candidates)
ระบบ VM Scout คัดกรองหุ้นสวิงโมเมนตัมและงบการเงินมาให้พิจารณา 6 ตัว:

| Ticker | ราคาล่าสุด | จำนวนซื้อแนะนำ | วงเงินประมาณ | จุด Stop Loss | เป้าทำกำไร (Resistance-Aware) | สรุปประเด็นเด่น |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. SHOP** | $175.07 | **1** หุ้น | $175.07 | $165.44 (-5.5%) | $196.26 (Swing Target) | RSI: 64.2 | Vol: 0.4x | 1M: +25.9% | 3M: +21.7% |
| **2. CVNA** | $79.92 | **3** หุ้น | $239.76 | $75.52 (-5.5%) | $89.60 (Swing Target) | RSI: 61.1 | Vol: 0.7x | 1M: +15.9% | 3M: +27.8% |
| **3. TKO** | $225.37 | **1** หุ้น | $225.37 | $212.97 (-5.5%) | $252.65 (Swing Target) | RSI: 67.1 | Vol: 0.8x | 1M: +17.4% | 3M: +24.6% |
| **4. ATI** | $223.07 | **1** หุ้น | $223.07 | $210.80 (-5.5%) | $250.06 (Swing Target) | RSI: 68.0 | Vol: 0.5x | 1M: +23.0% | 3M: +21.9% |
| **5. RBRK** | $143.73 | **1** หุ้น | $143.73 | $135.82 (-5.5%) | $161.13 (Swing Target) | RSI: 66.4 | Vol: 0.7x | 1M: +30.8% | 3M: +27.2% |
| **6. MRNA** | $234.82 | **1** หุ้น | $234.82 | $221.90 (-5.5%) | $263.24 (Swing Target) | RSI: 49.0 | Vol: 0.8x | 1M: +4.5% | 3M: +18.7% |

---

## 📋 ภารกิจสำหรับ Jules (Action Required)
1. **คัดกรองปัจจัยพื้นฐาน (Fundamental & Business Check):**
   - ตรวจสอบโมเดลธุรกิจ: กำไรโตจริง หรือแค่ภาพลวงตา?
   - ค้นหาข่าวด่วนล่าสุดจาก Google Search: มีข่าวลบ / XD / Dilution หรือไม่?
2. **ตัดสินใจ (Approve or Veto):**
   - หากหุ้นตัวใดผ่านเกณฑ์ และเข้าตา Jules ที่สุด **เลือก 1 ตัว**
   - บันทึกไฟล์ Order ตาม Template ด้านล่างลงในโฟลเดอร์ `state/jules_us_orders/`
   - เมื่อ Push ขึ้น GitHub แล้ว ระบบบน VM จะเข้าซื้อให้อัตโนมัติ!

---

## 📝 คำสั่งซื้อสำเร็จรูป (Order Templates)
```yaml
# Order Template 1: SHOP
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SHOP.yaml
action: buy
symbol: "SHOP"
market: "US"
shares: 1
entry_price: 175.07
stop_price: 165.44
target_price: 196.26
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: CVNA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_CVNA.yaml
action: buy
symbol: "CVNA"
market: "US"
shares: 3
entry_price: 79.92
stop_price: 75.52
target_price: 89.60
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: TKO
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_TKO.yaml
action: buy
symbol: "TKO"
market: "US"
shares: 1
entry_price: 225.37
stop_price: 212.97
target_price: 252.65
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: ATI
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_ATI.yaml
action: buy
symbol: "ATI"
market: "US"
shares: 1
entry_price: 223.07
stop_price: 210.80
target_price: 250.06
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: RBRK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_RBRK.yaml
action: buy
symbol: "RBRK"
market: "US"
shares: 1
entry_price: 143.73
stop_price: 135.82
target_price: 161.13
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: MRNA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_MRNA.yaml
action: buy
symbol: "MRNA"
market: "US"
shares: 1
entry_price: 234.82
stop_price: 221.90
target_price: 263.24
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
