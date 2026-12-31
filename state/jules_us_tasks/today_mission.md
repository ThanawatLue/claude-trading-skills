# 🎯 Jules AI Fund (US): Daily Mission & Research Briefing
**วันที่:** 2026-12-31 | **สถานะพอร์ต:** ว่าง 4/4 ไม้ | **เงินทุนเริ่มต้น:** $1,000.00 USD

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
| **1. TS** | $62.32 | **4** หุ้น | $249.28 | $58.89 (-5.5%) | $69.87 (Swing Target) | RSI: 63.1 | Vol: 1.4x | 1M: +9.3% | 3M: +13.9% |
| **2. CVNA** | $78.02 | **3** หุ้น | $234.06 | $73.73 (-5.5%) | $87.46 (Swing Target) | RSI: 55.2 | Vol: 0.6x | 1M: +11.0% | 3M: +25.7% |
| **3. TKO** | $224.36 | **1** หุ้น | $224.36 | $212.02 (-5.5%) | $251.51 (Swing Target) | RSI: 64.3 | Vol: 0.7x | 1M: +15.7% | 3M: +24.8% |
| **4. SUNB** | $80.72 | **3** หุ้น | $242.16 | $76.28 (-5.5%) | $90.49 (Swing Target) | RSI: 50.7 | Vol: 1.2x | 1M: +4.6% | 3M: +10.6% |
| **5. SHOP** | $176.06 | **1** หุ้น | $176.06 | $166.38 (-5.5%) | $197.36 (Swing Target) | RSI: 64.1 | Vol: 0.3x | 1M: +28.7% | 3M: +17.2% |
| **6. ANET** | $233.24 | **1** หุ้น | $233.24 | $220.41 (-5.5%) | $261.47 (Swing Target) | RSI: 67.9 | Vol: 0.6x | 1M: +30.5% | 3M: +13.9% |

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
# Order Template 1: TS
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_TS.yaml
action: buy
symbol: "TS"
market: "US"
shares: 4
entry_price: 62.32
stop_price: 58.89
target_price: 69.87
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: CVNA
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_CVNA.yaml
action: buy
symbol: "CVNA"
market: "US"
shares: 3
entry_price: 78.02
stop_price: 73.73
target_price: 87.46
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: TKO
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_TKO.yaml
action: buy
symbol: "TKO"
market: "US"
shares: 1
entry_price: 224.36
stop_price: 212.02
target_price: 251.51
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: SUNB
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SUNB.yaml
action: buy
symbol: "SUNB"
market: "US"
shares: 3
entry_price: 80.72
stop_price: 76.28
target_price: 90.49
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: SHOP
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_SHOP.yaml
action: buy
symbol: "SHOP"
market: "US"
shares: 1
entry_price: 176.06
stop_price: 166.38
target_price: 197.36
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: ANET
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_us_orders/buy_ANET.yaml
action: buy
symbol: "ANET"
market: "US"
shares: 1
entry_price: 233.24
stop_price: 220.41
target_price: 261.47
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
