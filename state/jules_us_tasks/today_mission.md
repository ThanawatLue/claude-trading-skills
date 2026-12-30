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
| **1. CVNA** | $79.76 | **3** หุ้น | $239.28 | $75.37 (-5.5%) | $89.42 (Swing Target) | RSI: 60.5 | Vol: 1.5x | 1M: +15.7% | 3M: +24.5% |
| **2. TKO** | $222.17 | **1** หุ้น | $222.17 | $209.95 (-5.5%) | $249.05 (Swing Target) | RSI: 62.6 | Vol: 0.5x | 1M: +15.7% | 3M: +25.1% |
| **3. SHOP** | $177.28 | **1** หุ้น | $177.28 | $167.53 (-5.5%) | $198.73 (Swing Target) | RSI: 65.7 | Vol: 0.3x | 1M: +27.5% | 3M: +19.2% |
| **4. SN** | $247.06 | **1** หุ้น | $247.06 | $233.47 (-5.5%) | $276.96 (Swing Target) | RSI: 55.0 | Vol: 1.1x | 1M: +5.4% | 3M: +33.9% |
| **5. ATI** | $222.55 | **1** หุ้น | $222.55 | $210.31 (-5.5%) | $249.48 (Swing Target) | RSI: 67.4 | Vol: 0.6x | 1M: +22.7% | 3M: +18.2% |
| **6. OKTA** | $242.50 | **1** หุ้น | $242.50 | $229.16 (-5.5%) | $271.85 (Swing Target) | RSI: 65.9 | Vol: 1.1x | 1M: +18.3% | 3M: +17.6% |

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
entry_price: 79.76
stop_price: 75.37
target_price: 89.42
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: TKO
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_TKO.yaml
action: buy
symbol: "TKO"
market: "US"
shares: 1
entry_price: 222.17
stop_price: 209.95
target_price: 249.05
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: SHOP
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SHOP.yaml
action: buy
symbol: "SHOP"
market: "US"
shares: 1
entry_price: 177.28
stop_price: 167.53
target_price: 198.73
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: SN
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SN.yaml
action: buy
symbol: "SN"
market: "US"
shares: 1
entry_price: 247.06
stop_price: 233.47
target_price: 276.96
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: ATI
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_ATI.yaml
action: buy
symbol: "ATI"
market: "US"
shares: 1
entry_price: 222.55
stop_price: 210.31
target_price: 249.48
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: OKTA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_OKTA.yaml
action: buy
symbol: "OKTA"
market: "US"
shares: 1
entry_price: 242.50
stop_price: 229.16
target_price: 271.85
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
