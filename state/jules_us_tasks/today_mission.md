# 🎯 Jules AI Fund (US): Daily Mission & Research Briefing
**วันที่:** 2026-12-23 | **สถานะพอร์ต:** ว่าง 4/4 ไม้ | **เงินทุนเริ่มต้น:** $1,000.00 USD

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
| **1. SN** | $235.76 | **1** หุ้น | $235.76 | $225.15 (-4.5%) | $259.10 (Swing Target) | RSI: 47.7 | Vol: 1.6x | 1M: +8.8% | 3M: +39.3% |
| **2. RELX** | $42.49 | **5** หุ้น | $212.45 | $40.58 (-4.5%) | $46.69 (Swing Target) | RSI: 61.4 | Vol: 1.3x | 1M: +9.5% | 3M: +28.3% |
| **3. SNY** | $53.18 | **4** หุ้น | $212.72 | $50.79 (-4.5%) | $58.44 (Swing Target) | RSI: 61.6 | Vol: 1.0x | 1M: +13.6% | 3M: +27.1% |
| **4. CVNA** | $81.02 | **3** หุ้น | $243.06 | $77.37 (-4.5%) | $89.05 (Swing Target) | RSI: 65.2 | Vol: 0.6x | 1M: +18.6% | 3M: +24.8% |
| **5. NECPY** | $17.80 | **14** หุ้น | $249.20 | $17.00 (-4.5%) | $19.56 (Swing Target) | RSI: 66.4 | Vol: 0.3x | 1M: +35.7% | 3M: +29.8% |
| **6. P** | $136.57 | **1** หุ้น | $136.57 | $130.42 (-4.5%) | $150.10 (Swing Target) | RSI: 66.5 | Vol: 0.8x | 1M: +32.3% | 3M: +22.9% |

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
# Order Template 1: SN
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SN.yaml
action: buy
symbol: "SN"
market: "US"
shares: 1
entry_price: 235.76
stop_price: 225.15
target_price: 259.10
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: RELX
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_RELX.yaml
action: buy
symbol: "RELX"
market: "US"
shares: 5
entry_price: 42.49
stop_price: 40.58
target_price: 46.69
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: SNY
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SNY.yaml
action: buy
symbol: "SNY"
market: "US"
shares: 4
entry_price: 53.18
stop_price: 50.79
target_price: 58.44
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: CVNA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_CVNA.yaml
action: buy
symbol: "CVNA"
market: "US"
shares: 3
entry_price: 81.02
stop_price: 77.37
target_price: 89.05
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: NECPY
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_NECPY.yaml
action: buy
symbol: "NECPY"
market: "US"
shares: 14
entry_price: 17.80
stop_price: 17.00
target_price: 19.56
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: P
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_P.yaml
action: buy
symbol: "P"
market: "US"
shares: 1
entry_price: 136.57
stop_price: 130.42
target_price: 150.10
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
