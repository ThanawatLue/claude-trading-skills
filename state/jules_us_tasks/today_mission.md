# 🎯 Jules AI Fund (US): Daily Mission & Research Briefing
**วันที่:** 2026-12-31 | **สถานะพอร์ต:** ว่าง 3/4 ไม้ | **เงินทุนเริ่มต้น:** $1,000.00 USD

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
| **1. CVNA** | $77.97 | **3** หุ้น | $233.90 | $73.68 (-5.5%) | $87.39 (Swing Target) | RSI: 55.0 | Vol: 0.5x | 1M: +9.8% | 3M: +21.2% |
| **2. AMT** | $195.55 | **1** หุ้น | $195.55 | $184.79 (-5.5%) | $219.22 (Swing Target) | RSI: 53.5 | Vol: 0.2x | 1M: +6.3% | 3M: +20.5% |
| **3. TKO** | $219.01 | **1** หุ้น | $219.01 | $206.96 (-5.5%) | $245.52 (Swing Target) | RSI: 57.2 | Vol: 0.3x | 1M: +10.9% | 3M: +24.1% |
| **4. OKTA** | $249.23 | **1** หุ้น | $249.23 | $235.52 (-5.5%) | $279.39 (Swing Target) | RSI: 66.4 | Vol: 0.9x | 1M: +17.4% | 3M: +16.7% |
| **5. SHOP** | $172.96 | **1** หุ้น | $172.96 | $163.45 (-5.5%) | $193.89 (Swing Target) | RSI: 60.2 | Vol: 0.3x | 1M: +25.3% | 3M: +14.0% |
| **6. ATI** | $215.39 | **1** หุ้น | $215.39 | $203.54 (-5.5%) | $241.46 (Swing Target) | RSI: 58.7 | Vol: 0.5x | 1M: +14.7% | 3M: +11.5% |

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
entry_price: 77.97
stop_price: 73.68
target_price: 87.39
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: AMT
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_AMT.yaml
action: buy
symbol: "AMT"
market: "US"
shares: 1
entry_price: 195.55
stop_price: 184.79
target_price: 219.22
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: TKO
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_TKO.yaml
action: buy
symbol: "TKO"
market: "US"
shares: 1
entry_price: 219.01
stop_price: 206.96
target_price: 245.52
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: OKTA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_OKTA.yaml
action: buy
symbol: "OKTA"
market: "US"
shares: 1
entry_price: 249.23
stop_price: 235.52
target_price: 279.39
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: SHOP
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SHOP.yaml
action: buy
symbol: "SHOP"
market: "US"
shares: 1
entry_price: 172.96
stop_price: 163.45
target_price: 193.89
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: ATI
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_ATI.yaml
action: buy
symbol: "ATI"
market: "US"
shares: 1
entry_price: 215.39
stop_price: 203.54
target_price: 241.46
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
