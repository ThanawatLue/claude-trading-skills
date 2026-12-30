# 🎯 Jules AI Fund (TH): Daily Mission & Research Briefing
**วันที่:** 2026-12-30 | **สถานะพอร์ต:** ว่าง 4/4 ไม้ | **เงินทุนเริ่มต้น:** ฿30,000.00 THB

---

## 🧬 Trader DNA Memory (Gen 4)
Jules ต้องใช้กฎที่เรียนรู้มาในอดีตมาช่วยตัดสินใจเลือกลงทุน:
- 📜 Always verify positive Q2/Q3 net profit growth before entering.
- 📜 Avoid stocks trading within 5 days of XD dividend record date.
- 📜 Enforce minimum stop width floor >= 4.5% to eliminate commission drag and noise whipouts.
- 📜 Two-Tier Scale-Out Engine: Take 50% profit at T1 (1.5R) and move stop to Breakeven (+0.05R buffer).
- 📜 Runner Trail to T2: Let remaining 50% ride to T2 (2.5R) with trailing ratchet active after 2.0R (lock 1.0R).
- 📜 Velocity Stall: Auto-exit stagnant trades after 4 days if peak MFE < 0.3R.
- 🛡️ **Two-Tier Scale-Out Engine:** แบ่งขายทำกำไร 33% ที่เป้า T1 (+1.5R) และเลื่อน Stop Loss ขึ้นมาที่ทุน (Breakeven + 1 Tick buffer) ทันทีเพื่อล็อกกำไร (สำหรับพอร์ต 100 หุ้นในตลาดไทย ให้เลื่อน Stop บังทุนเพื่อรันทั้งไม้)
- 🏃 **Runner Trail to T2:** ปล่อย 67% ที่เหลือวิ่งไปเป้า T2 (+2.5R) โดยเริ่ม Ratchet ปกป้องกำไรเมื่อถึง +2.0R (ล็อก +1.0R)
- ⏱️ **Velocity Stall Exit:** หากถือครบ 7 วันทำการแล้วราคาไม่ไปไหน (MFE < 0.3R) ระบบจะคัดทิ้งทันทีเพื่อรักษาความคุ้มค่าของเงินทุน
- 🎯 **Resistance-Aware Exits:** หากมีแนวต้านยอดเดิมขวางอยู่ก่อนเป้าหมาย ให้ตั้งเป้าขายทำกำไรที่แนวต้านร่วมกับเจ้ามือทันที

### ⚠️ ข้อผิดพลาดในอดีตที่ห้ามทำซ้ำ:
- ⚠️ Do NOT use premature breakeven ratchet at +0.5R; 40%+ of winning runners retest entry before launching.

---

## 🔍 รายชื่อหุ้นเป้าหมายวันนี้ (Top Scouted Candidates)
ระบบ VM Scout คัดกรองหุ้นสวิงโมเมนตัมและงบการเงินมาให้พิจารณา 6 ตัว:

| Ticker | ราคาล่าสุด | จำนวนซื้อแนะนำ | วงเงินประมาณ | จุด Stop Loss | เป้าทำกำไร (Resistance-Aware) | สรุปประเด็นเด่น |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. OSP.BK** | ฿20.05 | **300** หุ้น | ฿6,015.00 | ฿19.40 (-3.2%) | ฿21.20 (Swing Target) | RSI: 48.6 | Vol: 2.9x | Swing Score: 96.8 |
| **2. PR9.BK** | ฿19.10 | **300** หุ้น | ฿5,730.00 | ฿18.50 (-3.1%) | ฿20.20 (Swing Target) | RSI: 48.6 | Vol: 1.9x | Swing Score: 82.4 |
| **3. VAYU1.BK** | ฿11.40 | **600** หุ้น | ฿6,840.00 | ฿10.90 (-4.4%) | ฿12.20 (Swing Target) | RSI: 60.4 | Vol: 2.9x | Swing Score: 76.4 |
| **4. BTG.BK** | ฿21.55 | **300** หุ้น | ฿6,465.00 | ฿20.90 (-3.0%) | ฿22.80 (Swing Target) | RSI: 49.9 | Vol: 1.4x | Swing Score: 74.3 |
| **5. TTW.BK** | ฿10.15 | **600** หุ้น | ฿6,090.00 | ฿9.85 (-3.0%) | ฿10.60 (Swing Target) | RSI: 64.2 | Vol: 4.4x | Swing Score: 72.6 |
| **6. TRUE.BK** | ฿13.00 | **500** หุ้น | ฿6,500.00 | ฿12.30 (-5.4%) | ฿14.40 (2.0R) | High Volume: 98,525,000 shares @ ฿13.00 |

---

## 📋 ภารกิจสำหรับ Jules (Action Required)
1. **คัดกรองปัจจัยพื้นฐาน (Fundamental & Business Check):**
   - ตรวจสอบโมเดลธุรกิจ: กำไรโตจริง หรือแค่ภาพลวงตา?
   - ค้นหาข่าวด่วนล่าสุดจาก Google Search: มีข่าวลบ / XD / Dilution หรือไม่?
2. **ตัดสินใจ (Approve or Veto):**
   - หากหุ้นตัวใดผ่านเกณฑ์ และเข้าตา Jules ที่สุด **เลือก 1 ตัว**
   - บันทึกไฟล์ Order ตาม Template ด้านล่างลงในโฟลเดอร์ `state/jules_orders/`
   - เมื่อ Push ขึ้น GitHub แล้ว ระบบบน VM จะเข้าซื้อให้อัตโนมัติ!

---

## 📝 คำสั่งซื้อสำเร็จรูป (Order Templates)
```yaml
# Order Template 1: OSP.BK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_orders/buy_OSP.yaml
action: buy
symbol: "OSP.BK"
market: "TH"
shares: 300
entry_price: 20.05
stop_price: 19.40
target_price: 21.20
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 2: PR9.BK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_orders/buy_PR9.yaml
action: buy
symbol: "PR9.BK"
market: "TH"
shares: 300
entry_price: 19.10
stop_price: 18.50
target_price: 20.20
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 3: VAYU1.BK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_orders/buy_VAYU1.yaml
action: buy
symbol: "VAYU1.BK"
market: "TH"
shares: 600
entry_price: 11.40
stop_price: 10.90
target_price: 12.20
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 4: BTG.BK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_orders/buy_BTG.yaml
action: buy
symbol: "BTG.BK"
market: "TH"
shares: 300
entry_price: 21.55
stop_price: 20.90
target_price: 22.80
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 5: TTW.BK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_orders/buy_TTW.yaml
action: buy
symbol: "TTW.BK"
market: "TH"
shares: 600
entry_price: 10.15
stop_price: 9.85
target_price: 10.60
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```

```yaml
# Order Template 6: TRUE.BK
# หากอนุมัติ ให้บันทึกเป็นไฟล์: state/jules_orders/buy_TRUE.yaml
action: buy
symbol: "TRUE.BK"
market: "TH"
shares: 500
entry_price: 13.00
stop_price: 12.30
target_price: 14.40
thesis: "วิเคราะห์โมเดลธุรกิจ: [ใส่เหตุผลสั้นๆ ที่นี่] | Catalyst: [ใส่ปัจจัยเร่ง] | แผน: Scale-out 50% ที่ T1 (1.5R), ขยับ Stop บังทุน, ปล่อยรันเนอร์ไป T2 (2.5R)"
```
