# 🎯 Jules AI Fund (US): Daily Mission & Research Briefing
**วันที่:** 2026-12-30 | **สถานะพอร์ต:** ว่าง 4/4 ไม้ | **เงินทุนเริ่มต้น:** $1,000.00 USD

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
| **1. CVNA** | $77.78 | **3** หุ้น | $233.34 | $73.50 (-5.5%) | $87.20 (Swing Target) | RSI: 54.5 | Vol: 0.3x | 1M: +10.7% | 3M: +25.3% |
| **2. CCL** | $30.10 | **8** หุ้น | $240.80 | $28.44 (-5.5%) | $33.75 (Swing Target) | RSI: 54.7 | Vol: 0.3x | 1M: +6.8% | 3M: +22.1% |
| **3. ATI** | $221.22 | **1** หุ้น | $221.22 | $209.05 (-5.5%) | $247.99 (Swing Target) | RSI: 65.7 | Vol: 0.4x | 1M: +20.7% | 3M: +18.0% |
| **4. SHOP** | $174.82 | **1** หุ้น | $174.82 | $165.21 (-5.5%) | $195.98 (Swing Target) | RSI: 62.6 | Vol: 0.2x | 1M: +27.8% | 3M: +16.4% |
| **5. AMT** | $197.46 | **1** หุ้น | $197.46 | $186.60 (-5.5%) | $221.35 (Swing Target) | RSI: 57.1 | Vol: 0.3x | 1M: +7.0% | 3M: +20.7% |
| **6. ANET** | $232.38 | **1** หุ้น | $232.38 | $219.60 (-5.5%) | $260.51 (Swing Target) | RSI: 67.4 | Vol: 0.4x | 1M: +30.0% | 3M: +13.5% |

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
# Order Template 1: CVNA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_CVNA.yaml
action: buy
symbol: "CVNA"
market: "US"
shares: 3
entry_price: 77.78
stop_price: 73.50
target_price: 87.20
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: CCL
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_CCL.yaml
action: buy
symbol: "CCL"
market: "US"
shares: 8
entry_price: 30.10
stop_price: 28.44
target_price: 33.75
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: ATI
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_ATI.yaml
action: buy
symbol: "ATI"
market: "US"
shares: 1
entry_price: 221.22
stop_price: 209.05
target_price: 247.99
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: SHOP
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SHOP.yaml
action: buy
symbol: "SHOP"
market: "US"
shares: 1
entry_price: 174.82
stop_price: 165.21
target_price: 195.98
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: AMT
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_AMT.yaml
action: buy
symbol: "AMT"
market: "US"
shares: 1
entry_price: 197.46
stop_price: 186.60
target_price: 221.35
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: ANET
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_ANET.yaml
action: buy
symbol: "ANET"
market: "US"
shares: 1
entry_price: 232.38
stop_price: 219.60
target_price: 260.51
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
