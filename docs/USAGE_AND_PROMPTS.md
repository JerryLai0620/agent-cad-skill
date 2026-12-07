# 使用指南與示範 Prompt / Usage Guide & Starter Prompts

**繁體中文** | **[English](#english-guide--starter-prompts)**

把 [`SKILL.md`](../SKILL.md) 掛載到你的 AI Agent（Claude Code / Cursor / Antigravity）之後，**你不需要背任何 CLI 指令、參數名稱或程式語法**——直接像平常跟機構工程師溝通一樣講一兩句大白話就好。

---

## 一、不用一次想完所有尺寸：自然對話範例

`headless-cad` 內建「**先問清楚再動手**」機制。只要你丟一句需求（或附上一顆 `.step` / `.stl` 參考檔），Agent 會自己先量好檔案尺寸、只反問幾個關鍵設計決定，確認完立刻建模並交出四視圖 `preview.png` 讓你驗收：

> **你**：幫我拿 `examples/scans/trial_board.step` 這塊板子畫一個 3D 列印保護殼，要好裝好拆。
>
> **Agent**（自動量測板子為 `50.8 × 34.3 mm`、排針朝上後反問）：
> 動手畫之前跟你確認 3 件事：
> 1. 材料要用 PETG 還是 PLA？側壁 2.4 mm、上下板 2.0 mm 可以嗎？
> 2. 上下蓋要靠止口＋螺絲鎖，還是卡扣？外部需要固定耳片嗎？
> 3. 排針從頂蓋開槽露出，板子周圍與焊腳至少留 1.0 mm 安全間隙可以嗎？
>
> **你**：PETG、壁厚照你說的，上下蓋用階梯止口對齊，外框做上下兩對共 4 個 M2 鎖附耳片，盡量做薄！
>
> **Agent**：自動建模 → 檢查孔徑、干涉與掃描淨空全部通過 → 交出 `preview.png`、上下蓋分件預覽圖、3D 列印 STL，以及可直接拖進 SolidWorks 編輯的 `.step` 檔。

### 背後會默默幫你擋掉哪些常見踩雷？

不需要你手動叮嚀，Agent 每次出圖前都會自動做四道機構健檢：
- **不會畫出懸空斷件**：確認每個零件都是完整連通的單一實體。
- **公制螺絲孔不亂猜**：標準採用 ISO 公制過孔／攻牙底孔；3D 列印與鈑金會自動放寬過孔餘量，兩點鎖附優先用「一圓一腰」吸收組裝公差。
- **防裂、防鎖不到**：孔心離外緣太近（小於 1.5 倍孔徑）或內六角螺絲頭／扳手會撞到側壁時自動提醒修正。
- **防打架與避障**：裝配零件彼此不干涉，也不會撞到你給的電路板或 3D 掃描環境檔。
- **製程防呆（鈑金 / CNC）**：鈑金誤用 6061/7075 易裂鋁材、板厚過厚、折彎半徑小於板厚、或孔離折彎線太近都會自動警告，並幫你輸出 1:1 雷射切割展開 DXF；CNC 掏空超過 75% 也會提醒評估改鈑金省成本。

---

## 二、5 大實戰情境示範 Prompt（直接複製貼上）

每個情境都以 **1～2 句懶人開局**為主——真的只需要講這麼短，缺的規格 Agent 會自動問你。如果你已經想好所有數字，也可以展開下方的「一次給足參數版」。

---

### 情境 1：幫現有 PCB 畫 3D 列印保護殼（有 `.step` 參考檔）

> 對應實作成果：[`examples/pcb_enclosure.py`](../examples/pcb_enclosure.py)

**懶人開局（直接貼這句）**：
```text
幫我幫 examples/scans/trial_board.step 這塊電路板畫一個上下分體的 3D 列印保護殼，要能完整包住板子且方便拆裝，有缺的細節先問我，畫好給我看預覽圖。
```

<details>
<summary>進階：一次給足參數版（純工程規格，不需來回問答）</summary>

```text
幫我用 examples/scans/trial_board.step 畫一個上下蓋分體的 PETG 3D 列印外殼，先不用出 2D 工程圖：
- 排針插座朝上放置，頂蓋替兩排排針開出線槽，四周留約 1 mm 餘量。
- 側壁厚 2.4 mm、底板與頂板厚 2.0 mm，整體厚度盡量壓到最薄，但板子與焊腳周圍至少留 1.0 mm 淨空。
- 上下殼用 1.2 mm 寬 × 1.5 mm 高的階梯止口對齊（留 0.12 mm 配合間隙）。
- 底部 4 支 M2.5 支撐柱對齊 PCB 安裝孔；外框改用上下兩對（共 4 個）M2 固定耳片，採一圓一腰過孔。
畫完給我總裝預覽圖、上下殼分開的預覽圖，以及可列印的 STL。
```

</details>

---

### 情境 2：空手畫 3D 列印固定座（沒有參考檔）

> 對應實作成果：[`examples/sensor_mount_3dp.py`](../examples/sensor_mount_3dp.py)

**懶人開局（直接貼這句）**：
```text
幫我畫一個 3D 列印用的 L 型感測器固定座，前面要能裝一顆 Ø12 mm 的圓柱感測器、底座鎖在鋁擠型上，要免支撐好列印，細節有缺再問我。
```

<details>
<summary>進階：一次給足參數版</summary>

```text
幫我畫一個單件免支撐的 PETG 3D 列印感測器固定座（不需要外部掃描檔，先不用出 2D 圖）：
- 底座 68 × 34 × 5 mm，開一組孔距 44 mm 的 M4 一圓一腰過孔（方便鎖上鋁擠型）。
- 立板 48 × 6 × 46 mm，中央離底面 26 mm 處開一個 Ø12.0 (+0.2) 感測器穿孔，左右各距中心 16 mm 開 M3 定位過孔。
- 兩側加 4 mm 厚、45° 的免支撐三角形加強肋，注意不要擋到 M3 跟 M4 螺絲起子／扳手操作。
完成後給我看預覽圖並輸出 STL 與 STEP。
```

</details>

---

### 情境 3：鈑金折彎支架（送工廠雷射切割＋折彎）

> 對應實作成果：[`examples/sheet_metal_bracket.py`](../examples/sheet_metal_bracket.py)

**懶人開局（直接貼這句）**：
```text
幫我設計一個 90° 鋁鈑金固定支架，寬大約 70 mm，要送工廠雷射切割加折彎，請幫我出 2D 工程圖跟 1:1 展開 DXF，缺的尺寸先跟我確認。
```

<details>
<summary>進階：一次給足參數版</summary>

```text
幫我設計一個 90° 鋁鈑金折彎支架，材料用 5052-H32 鋁板（做 2 件，表面噴砂鉻酸鹽處理，雷射邊去毛邊）：
- 外形：寬 70 mm、底邊外長 48 mm、立邊外高 56 mm，板厚 2.5 mm，內折彎半徑 R2.5（外半徑 R5.0，K 係數 0.40），四個自由外角倒 R4 圓角。
- 孔位全部採「一圓一腰」過孔（腰孔拉長 4 mm），離折彎線留足安全距離避免折彎變形：
  - 底面（Y = 29 mm）：2× M6 過孔，孔距 36 mm。
  - 立面（Z = 34 mm）：2× M5 過孔，孔距 36 mm。
請交付預覽圖、多頁 2D 工程圖 PDF，以及可直接丟雷射機的 1:1 展開圖 DXF（要含切割孔位與折彎線）。
```

</details>

---

### 情境 4：CNC 加工零件＋帶公差 2D 工程圖（含 3D 掃描避障）

> 對應實作成果：[`examples/engine_mount_pair.py`](../examples/engine_mount_pair.py)

**懶人開局（直接貼這句）**：
```text
我有一份引擎室掃描檔 examples/scans/engine_bay.stl，幫我設計左右對稱一對 CNC 鋁合金引擎固定腳，要避開中間的水管，最後要出帶公差的 2D 工程圖跟 SolidWorks 可以改的 STEP 檔，欠缺的孔位跟尺寸先問我。
```

<details>
<summary>進階：一次給足參數版</summary>

```text
請參考掃描檔 examples/scans/engine_bay.stl（單位 mm），幫我設計一對左右對稱的 CNC 引擎固定腳（6061-T6 鋁合金，透明陽極，一般公差 ISO 2768-m，全銳角倒 C0.5 去毛邊）：
- 零件只貼合車架底面 (Z = 0) 與引擎鎖附面 (Y = 65)，與中間冷卻水管至少保持 3 mm 安全淨空。
- 每側底座 56 × 34 × 12 mm，鑽 2× M8 過孔（孔距 28 mm），確保內六角扳手好鎖。
- 引擎側法蘭 52 × 14 × 52 mm，中央鑽一個 Ø16.0 H7 襯套精密配合孔。
- 兩塊法蘭之間用平滑過渡臂跨過水管並完全融合成單一實體。
最後輸出預覽圖、SolidWorks 單件 STEP，以及含各件細節頁的 2D 工程圖 PDF。
```

</details>

---

### 情境 5：看完 `preview.png` 後的監工迭代修改句型

拿到預覽圖後，就像在螢幕旁指著圖面修改一樣，直接講哪裡不對即可：

```text
# 調整開孔方向 & 分開檢視零件
這塊板子的排針其實是朝上的，請把底蓋的開孔刪掉，改成在頂蓋開槽就好。另外幫我把上下蓋分開各出一張預覽圖，我想看清楚裡面止口長怎樣。
```

```text
# 壓縮體積 & 換固定方式
盒子現在太厚了，請在維持壁厚至少 2 mm、不撞板子的前提下盡量壓薄。固定耳片改成上下各一對（共 4 個）M2 一圓一腰，改好再給我看新預覽圖跟最終外框尺寸。
```

```text
# 修正檢核提醒並交出工廠最終檔
看起來立面螺絲孔離折彎處有點近，幫我把孔往上再移 6 mm 讓檢核全過，確認沒警告之後把最終 2D 工程圖、展開 DXF 跟單件 STEP 都匯出給我。
```

---

## English Guide & Starter Prompts

Once [`SKILL.md`](../SKILL.md) is mounted to your AI agent (Claude Code / Cursor / Antigravity), **you don't need to memorize any CLI flags, Python classes, or internal error codes**—just describe what you want in 1–2 plain sentences.

### How It Feels in Practice (Clarification-First)

> **You**: Design a 3D-printable two-piece case for `examples/scans/trial_board.step` that's easy to assemble.
>
> **Agent** *(automatically measures the `50.8 × 34.3 mm` board & upright headers, then asks)*:
> Before modeling, let me confirm 3 quick details:
> 1. PETG or PLA? Are 2.4 mm side walls and 2.0 mm floor/ceiling okay?
> 2. Screw-together lid with an alignment lip, or snap-fit? Do you need external mounting tabs?
> 3. Should the header slots open on the top lid with at least 1.0 mm clearance around the board and solder pins?
>
> **You**: PETG, those wall thicknesses are great. Use a step-lip lid with 4 compact M2 mounting tabs, headers facing up, and make the case as thin as possible!
>
> **Agent**: Builds the parts, automatically verifies screw standards, tool clearance, interferences, and board keep-out, then shows you `preview.png` along with 3D-print STLs and SolidWorks-ready `.step` files.

### 5 Ready-to-Use Everyday Prompts

#### 1. 3D-Printed PCB Enclosure (with a `.step` board reference)
> Reference: [`examples/pcb_enclosure.py`](../examples/pcb_enclosure.py)

```text
Design a split 3D-printable enclosure for examples/scans/trial_board.step that protects the board and is easy to open. Ask me about any missing details first, then show me a preview.
```

<details>
<summary>Advanced: All Specs Upfront (Plain Engineering English)</summary>

```text
Design a slim split PETG 3D-printed enclosure for examples/scans/trial_board.step (skip 2D drawings for now):
- Keep the jumper headers facing up with top-lid cutouts (~1 mm clearance all around).
- 2.4 mm side walls, 2.0 mm top/bottom plates, minimize overall height while keeping >= 1.0 mm clearance around the board and solder pins.
- Align top and bottom shells with a 1.2 mm wide × 1.5 mm tall step lip (0.12 mm fit gap).
- Add 4× M2.5 standoffs matching the PCB mounting holes, plus 4 compact external M2 mounting tabs (one round + one slot per pair).
Show me the assembly preview, separate previews for both halves, and export printable STLs.
```

</details>

#### 2. Parametric 3DP Sensor Mount (No Reference File Needed)
> Reference: [`examples/sensor_mount_3dp.py`](../examples/sensor_mount_3dp.py)

```text
Design a support-free 3D-printed L-bracket to hold a 12 mm cylindrical sensor and bolt onto aluminum extrusion. Ask me if you need any dimensions before starting.
```

<details>
<summary>Advanced: All Specs Upfront</summary>

```text
Design a single-piece, support-free PETG sensor mount (no scan file, skip 2D drawings):
- Base plate: 68 × 34 × 5 mm with a 44 mm pitch M4 one-round-one-slot mounting pair.
- Vertical face: 48 × 6 × 46 mm with a centered Ø12.0 (+0.2) sensor bore at Z = 26 mm and two flanking M3 holes at ±16 mm.
- Add 4 mm thick 45° side gusset ribs while keeping wrench access clear for both M3 and M4 screws.
Show me the preview image and export STL + STEP.
```

</details>

#### 3. Sheet Metal Bent Bracket (Laser Cut + Press Brake)
> Reference: [`examples/sheet_metal_bracket.py`](../examples/sheet_metal_bracket.py)

```text
Design a 90-degree aluminum sheet-metal mounting bracket about 70 mm wide for laser cutting and bending. I'll need a 2D drawing and a 1:1 flat pattern DXF—ask me for any missing specs first.
```

<details>
<summary>Advanced: All Specs Upfront</summary>

```text
Design a 90° Aluminum 5052-H32 sheet-metal L-bracket (qty 2, bead blast + clear chromate, deburred laser edges):
- 70 mm wide, 48 mm base leg, 56 mm vertical leg, 2.5 mm thick, R2.5 inner bend radius (R5.0 outer, K=0.40), R4 outer corner fillets.
- One-round-one-slot clearance holes (4 mm slot elongation) well clear of the bend:
  - Base flange (Y = 29 mm): 2× M6 on 36 mm pitch.
  - Vertical flange (Z = 34 mm): 2× M5 on 36 mm pitch.
Deliver the 3D preview, multi-page 2D PDF drawing, and a laser-ready 1:1 flat DXF with cutouts and bend line.
```

</details>

#### 4. CNC Machined Part + Toleranced 2D Drawing (with 3D Scan Obstacle)
> Reference: [`examples/engine_mount_pair.py`](../examples/engine_mount_pair.py)

```text
I have an engine-bay scan at examples/scans/engine_bay.stl. Design a symmetric pair of CNC aluminum engine mounts that clear the center coolant pipe, and generate toleranced 2D drawings plus SolidWorks-ready STEP files. Ask me for any missing hole sizes or dimensions first.
```

<details>
<summary>Advanced: All Specs Upfront</summary>

```text
Using examples/scans/engine_bay.stl (in mm), design a symmetric pair of CNC Aluminum 6061-T6 engine mounts (Clear Anodize, ISO 2768-m, C0.5 edge break):
- Mate only on the chassis pad (Z = 0) and engine face (Y = 65), keeping >= 3 mm clearance from the central coolant pipe.
- Base flange: 56 × 34 × 12 mm with 2× M8 clearance holes (28 mm pitch, wrench-accessible).
- Engine flange: 52 × 14 × 52 mm with a centered Ø16.0 H7 bushing bore.
- Bridge both flanges smoothly over the pipe as a single solid piece, then deliver the preview, per-part STEP files, and multi-page 2D PDF drawing.
```

</details>

#### 5. Visual Review & Iteration (After Checking `preview.png`)

```text
# Change cutout orientation & inspect parts separately
The headers actually point upward—please remove the bottom cutout and put the slots on the top lid instead. Also render separate previews for the top and bottom halves so I can inspect the inner lip.
```

```text
# Slim down the envelope & change mounting tabs
The enclosure is thicker than needed. Make it as slim as possible while keeping walls >= 2 mm and safe clearance around the board, and switch to 4 compact M2 one-round-one-slot tabs. Show me the updated preview and overall dimensions.
```

```text
# Fix verification warnings & export final shop package
The vertical holes look a bit close to the bend—shift them 6 mm higher so all checks pass with zero warnings, then export the final 2D PDF drawing, 1:1 flat DXF, and per-part STEP files.
```
