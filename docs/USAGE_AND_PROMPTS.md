# Usage Guidelines & Starter Prompts / 使用規範與示範 Prompt

**繁體中文** | **[English](#english-guide--starter-prompts)**

本指南說明如何與掛載了 `headless-cad`（[`SKILL.md`](../SKILL.md)）的 AI Agent（Claude Code / Cursor / Antigravity）高效協作，並提供 **4 組可直接複製貼上的中英文實戰 Prompt**，涵蓋 3D 列印外殼、鈑金折彎、CNC 工程圖與看圖監工迭代。

---

## 一、使用規範（如何讓 AI 乖乖走 Clarification-First 流程）

`headless-cad` 內建 **HARD RULE #1：先澄清再開畫（Clarification-First Gate）**。在寫任何 `design.py` 之前，Agent 必須先整理 `brief.yaml` 並通過 `cad-check-brief brief.yaml` 檢查。

### 1. 下 Prompt 時務必涵蓋（或明確標記為待確認）的 5 大資訊

| 群組 | 必要欄位 | 範例填法 |
| :--- | :--- | :--- |
| **1. 零件數量與角色** | `part_count_and_roles` | 單件支架 (`l_bracket`)、上下分體外殼 (`bottom_shell` + `top_lid`)、或左右對稱雙件 (`mount_left`, `mount_right`) |
| **2. 製程與材料** | `process` + `material` | `fdm_3dp` (`PETG`/`PLA`)、`sheet_metal` (`Aluminum 5052-H32`/`SUS304`/`SPCC`)、`cnc` (`Aluminum 6061-T6`) |
| **3. 包絡尺寸與板厚／壁厚** | `width_mm`, `depth_mm`, `height_mm`, `thickness_mm` | 例如 `70 × 48 × 56 mm`，板厚 `2.5 mm`；若基於外部 `.step`/`.stl` 掃描檔，可請 Agent 先跑 `cad-inspect-scan` 再回報建議包絡 |
| **4. 安裝介面（孔徑／螺紋／孔距）** | `mounting_interfaces` | 明確指定 `M2`–`M12`、`clearance`（過孔）或 `tapped`（攻牙）、孔距/座標，以及是否採用「一圓一腰」防組裝公差干涉；軸承/感測器孔請註明為 `functional_bores`（例如 `Ø12.0 +0.2` 或 `Ø16.0 H7`） |
| **5. 3D 掃描或參考模型** | `scan_reference` | 明確回答 `has_scan: true/false`。若有檔案（`.stl`/`.obj`/`.ply`/`.step`/`.stp`），須提供路徑、確認單位 `mm`、最小安全淨空 `min_clearance_mm` 與允許貼合區域 `contact_zones` |

> **小技巧（善用 `cad-check-brief` 防瞎猜）**：
> - 如果你手邊有 `.step` 電路板或 3D 掃描檔但還沒決定外殼細節，**直接在 Prompt 寫「先用 `cad-inspect-scan` 探測尺寸，未確認的欄位請用 `cad-check-brief` 列清單問我，不要自行瞎猜」**。
> - 如果你已經想好全部規格，一次把 5 大項講清楚，Agent 驗證 `cad-check-brief` 綠燈後就會直接開始建模並輸出 `preview.png`。

<details>
<summary>展開參考：`brief.yaml` 最小合規範本（可供 `cad-check-brief` 驗證）</summary>

```yaml
project: sheet_metal_bracket
part_count_and_roles:
  count: 1
  roles:
    - name: l_bracket
      role: 90-degree Aluminum 5052-H32 mounting bracket
process: sheet_metal
material: Aluminum 5052-H32
envelope_and_thickness:
  width_mm: 70.0
  depth_mm: 48.0
  height_mm: 56.0
  thickness_mm: 2.5
mounting_interfaces:
  - name: base_flange
    thread_or_diameter: M6
    kind: clearance
    spacing_or_coords: "36 mm pitch, one round + one obround slot"
  - name: vertical_flange
    thread_or_diameter: M5
    kind: clearance
    spacing_or_coords: "36 mm pitch, one round + one obround slot"
scan_reference:
  has_scan: false
```

</details>

---

### 2. 常見防呆與 DFM 自動質檢規則速查

執行 `cad-run <design.py> --out <dir> --strict` 時，系統會依序跑四道閘門；只要任一 Gate 報 `FAIL`（或在 `--strict` 下出現工具干涉/掃描過近），系統會**阻擋輸出製造用 STEP/PDF**，但仍會產生 `preview.png` 與 `verification_report.json` 供排錯：

| 規則 / 錯誤碼 | 觸發條件 | 正確工程做法 |
| :--- | :--- | :--- |
| **單一連通實體** (`ERR_DISCONNECTED_SOLID`) | 同一零件出現 `> 1` 個懸空分離實體（例如 Loft 未與法蘭融合） | 確認 Loft/Rib 與主體重疊至少 `0.5 mm` 並以 `+` 聯集融合為單一 Solid |
| **ISO 262 / 273 標準孔與腰孔** (`NON_STANDARD_BORE` / `NON_STANDARD_SLOT_WIDTH`) | 孔徑或腰孔寬度偏離 ISO 273 標準值（超過 `±0.05 mm`） | 透過 `get_hole_diameter` / `get_process_clearance_diameter` 取孔徑；軸承/感測器/線孔等非螺絲孔須宣告在 `functional_bores` |
| **一圓一腰 + 製程過孔餘量** | 雙孔組裝受列印收縮或雷射公差影響 | 兩點安裝建議一側圓孔＋一側 `make_obround_slot` 腰孔；`fdm_3dp` 與 `sheet_metal` 過孔自動採用 **ISO 273 Coarse**（最高容許 `+5%` 加大；攻牙底孔則嚴格禁止加大） |
| **孔邊距保護** (`EDGE_MARGIN_TOO_SMALL`) | 孔心至最近外緣 `< 1.5 × D` | 加寬法蘭／耳片寬度或將孔位內移，避免撕裂與崩角 |
| **扳手／螺絲頭淨空** (`TOOL_ACCESS_OBSTRUCTED`) | ISO 4762 內六角螺絲頭 `+ 2.0 mm` 淨空圓柱撞到側壁、加強肋或其他零件 | 孔位遠離立牆與肋板至少 `head_D / 2 + 1.0 mm`（在 `--strict` 下會升級為 `FAIL`） |
| **實體干涉** (Gate 2) | 裝配中任意兩零件交集體積 `> 0.001 mm³` | 在止口／卡扣配合處保留 `0.10–0.20 mm` 間隙（可用 `make_step_lip_rabbet`） |
| **3D 掃描／STEP 避障** (Gate 3) | 設計件碰撞參考模型，或間隙 `< min_scan_clearance_mm` | 調整外殼腔體/支撐柱高度，並把合法接觸面加入 `ContactZone(...)` |
| **鈑金 DFM** (Gate 4) | 誤用 `6061`/`7075` 脆性鋁材、板厚 `>= 6.0 mm`、內折彎半徑 `R < 1.0 × t`、孔/腰孔邊緣到折彎線 `< 2 × t + R` | 改用 `Aluminum 5052-H32` / `SUS304` / `SPCC`，`R >= t`，孔邊遠離折彎線 `>= 2t + R`，並填妥 `SheetMetalInfo` 以產出 1:1 `*_flat.dxf` |
| **CNC 去除率警示** (`CNC_HIGH_MATERIAL_REMOVAL`) | 實體掏空率超過外接毛坯體積 `75%` | 評估改採 `sheet_metal` 折彎或雙件焊接以降低機加工成本 |
| **3D 列印快速迭代參數** (`--skip-drawing`) | 3DP 樣機初期不需 2D PDF/SVG/DXF 工程圖 | 加上 `--skip-drawing`，只輸出 `preview.png`、分件預覽圖、STL 與 STEP，大幅加速迭代 |

---

## 二、4 組可直接複製貼上的示範 Prompt（繁體中文）

### Prompt 1：PCB 3D 列印外殼（含 `.step` 避障掃描＋快速迭代）

> 對應實戰範例：[`examples/pcb_enclosure.py`](../examples/pcb_enclosure.py)（無掃描檔純參數 3DP 範例見 [`examples/sensor_mount_3dp.py`](../examples/sensor_mount_3dp.py)）

```text
請使用 headless-cad skill 幫我設計一個 3D 列印 PCB 保護殼（process="fdm_3dp"、材料 PETG）：
1. 請先用 cad-inspect-scan 檢查 examples/scans/trial_board.step 的外框尺寸、元件方向與安裝孔位置。
2. 確認 jumper socket 朝上 (+Z)，如果發現 STEP 檔倒置請設定 scan_rotation_deg 與 scan_translation 轉正。
3. 結構要求：
   - 兩件式上下殼（bottom_shell + top_lid），壁厚 2.4 mm、底板/頂板厚 2.0 mm。
   - 上下殼之間使用階梯止口（寬 1.2 mm、高 1.5 mm、配合間隙 0.12 mm）對齊。
   - 底部 4 支 M2.5 攻牙支撐柱對齊 PCB 安裝孔；外框採上下兩對（共 4 個）M2 Coarse 一圓一腰鎖附耳片。
   - 在 top_lid 頂面替朝上的 jumper socket 開設排針出線槽，PCB 周邊與焊腳至少保留 1.0 mm 淨空（Gate 3 檢查）。
4. 若還有任何未確認參數，先寫 brief.yaml 跑 cad-check-brief 向我確認；確認無誤後跑：
   cad-run design.py --skip-drawing --out build_pcb/ --strict
   完成後請展示 build_pcb/preview.png 與兩件分件預覽圖給我審核。
```

<details>
<summary>加碼：沒有外部 STEP 檔？空手純參數 3DP 固定座 Prompt（對應 <code>examples/sensor_mount_3dp.py</code>）</summary>

```text
請使用 headless-cad skill，不需要外部 3D 掃描檔（has_scan: false），幫我畫一個單件免支撐 3D 列印 PETG 感測器固定座（process="fdm_3dp"）：
- 底座 68 × 34 × 5 mm，開一組間距 44 mm 的 M4 Coarse 一圓一腰過孔（方便鎖上鋁擠型或面板）。
- 立板 48 × 6 × 46 mm，中心 Z=26 mm 處開 Ø12.0 +0.2 機能圓孔（請加入 functional_bores），左右 X=±16 mm 各開 1 個 M3 Coarse 定位過孔。
- 兩側加上 45° 免支撐加強肋（厚度 4 mm），注意不可擋到 M3 與 M4 的內六角扳手淨空。
先跑 cad-check-brief 確認規格無遺漏，再執行 cad-run --skip-drawing --out build_sensor/ --strict 並給我看 preview.png。
```

</details>

---

### Prompt 2：鈑金折彎支架（5052-H32＋一圓一腰＋2D 工程圖與 `*_flat.dxf`）

> 對應實戰範例：[`examples/sheet_metal_bracket.py`](../examples/sheet_metal_bracket.py)

```text
請使用 headless-cad skill 幫我設計一個單件 90° 鈑金折彎支架（l_bracket）：
- 製程與材料：process="sheet_metal"，Aluminum 5052-H32（不要用 6061），表面處理 Clear Chromate / Bead Blast，數量 2 件，無外部 3D 掃描檔（has_scan: false）。
- 外形尺寸：寬 70 mm、底邊外長 48 mm、立邊外高 56 mm、板厚 t = 2.5 mm、內折彎半徑 R = 2.5 mm（外半徑同心 R = 5.0 mm，K-factor = 0.40），四個自由外角倒 R4.0 圓角。
- 安裝孔（兩面皆採「一圓一腰」吸收組裝公差，並確保孔邊距 >= 1.5*D、孔到折彎線 >= 2*t + R）：
  - 底面：2× M6 Coarse 過孔，孔距 36 mm（左側圓孔、右側長腰孔伸長 4 mm），位於 Y = 29 mm。
  - 立面：2× M5 Coarse 過孔，孔距 36 mm（左側圓孔、右側長腰孔伸長 4 mm），位於 Z = 34 mm。
- 請在 SheetMetalInfo 中填妥折彎參數與 1:1 展開孔位（flat_circles / flat_slots），讓我拿到可直接雷射切割的 parts/l_bracket_flat.dxf。
先驗證 cad-check-brief，再跑 cad-run --out build_sm/ --strict，產出預覽圖、2 頁 2D PDF 工程圖與 1:1 展開 DXF 給我確認。
```

---

### Prompt 3：CNC 加工件＋帶公差 2D 工程圖（含 3D 掃描避障）

> 對應實戰範例：[`examples/engine_mount_pair.py`](../examples/engine_mount_pair.py)

```text
請使用 headless-cad skill 幫我設計一組左右對稱 CNC 引擎固定腳（mount_left + mount_right）：
- 製程與材料：process="cnc"，Aluminum 6061-T6，一般公差 ISO 2768-m，表面處理 Clear Anodize，所有銳角去毛邊 C0.5。
- 參考掃描檔：examples/scans/engine_bay.stl（單位 mm），請先用 cad-inspect-scan 探測座標，零件與中間冷卻水管至少保留 3.0 mm 安全淨空，並把車架底面 (Z=0) 與引擎側面 (Y=65) 標為合法 ContactZone。
- 幾何與配合孔：
  - 每側底座 56 × 34 × 12 mm，鑽 2× M8 Medium 過孔（孔距 28 mm），確保通過 1.5*D 孔邊距與 ISO 4762 扳手淨空檢查。
  - 引擎法蘭 52 × 14 × 52 mm，中央鑽 1× Ø16.0 H7 襯套精密配合孔（請宣告在 functional_bores 以便工程圖標註 Ø16.00 H7）。
  - 兩塊法蘭之間用平滑 Loft 過渡臂跨越冷卻水管，且必須融合為單一連通實體（不可觸發 ERR_DISCONNECTED_SOLID）。
先完成 cad-check-brief，再跑 cad-run --out build_v2/ --strict，交付 SolidWorks 可辨識特徵的單件 .step 與 3 頁多頁 PDF 工程圖。
```

---

### Prompt 4：看 `preview.png` 後的監工迭代修改句型（Human-in-the-Loop）

當 Agent 回傳 `preview.png`（或分件預覽圖 `parts/*_preview.png`）後，你可以直接複製下列句型精準下達修改指令：

```text
# 情境 A — 調整方向與開孔位置
我看完 preview.png 了，有兩個問題要改：
1. 參考板的 jumper socket 實際上是朝上 (+Z) 的，請移除底蓋開孔，改成在 top_lid 頂面開兩個出線槽，四周各留至少 1.0 mm 餘量。
2. 請同時輸出 bottom_shell 與 top_lid 的獨立預覽圖，方便我看清楚內部止口與支撐柱。
改完重跑 cad-run --skip-drawing --strict，確認 Gate 1~4 全綠後再給我看新版 preview.png。

# 情境 B — 極致收窄外框、調整固定方式
目前外盒太厚太大，請幫我收緊外型：
1. 在維持壁厚 >= 2.0 mm 與 Gate 3 掃描淨空 >= 1.0 mm 的前提下，把總高度壓縮到最小。
2. 固定方式改成上下兩對（共 4 個）M2 一圓一腰耳片，並加上 1.2 mm 寬 × 1.5 mm 高的階梯止口。
請更新 design.py 後重跑 --strict 驗證並回報最新外框尺寸。

# 情境 C — 排除驗證警告並匯出最終加工檔
verification_report.json 顯示立面孔位觸發 TOOL_ACCESS_OBSTRUCTED / SHEET_METAL_HOLE_NEAR_BEND：
請將孔位往遠離折彎線方向移 6 mm，確認 --strict 0 failures / 0 warnings 後，輸出完整的 2D PDF 工程圖、*_flat.dxf 展開圖與 SolidWorks 單件 .step。
```

---

## English Guide & Starter Prompts

### Usage Guidelines (Triggering Clarification-First Properly)

`headless-cad` enforces **HARD RULE #1 (Clarification-First)**: the agent must never invent missing geometry. Before writing `design.py`, it writes `brief.yaml` and runs `cad-check-brief brief.yaml` across 5 mandatory groups:

1. **Part count & roles** — single part, split enclosure (`bottom_shell` + `top_lid`), or symmetric pair (`mount_left`, `mount_right`).
2. **Process & material** — `cnc`, `sheet_metal` (prefer `Aluminum 5052-H32`, `SUS304`, `SPCC`; avoid brittle `6061`/`7075`), or `fdm_3dp` (`PETG`, `PLA`, `ABS`).
3. **Envelope & thickness** — `width_mm`, `depth_mm`, `height_mm`, `thickness_mm` (or ask the agent to run `cad-inspect-scan` on your `.step`/`.stl` reference first).
4. **Mounting interfaces** — ISO 262 preferred threads (`M2`–`M12`), `clearance` vs. `tapped`, hole pitch/coordinates, **One-Round-One-Slot** pairs where appropriate, and explicit `functional_bores` for non-fastener bores (e.g., `"16.0 H7"`, `"12.0 +0.2"`).
5. **3D scan / reference model** — explicitly state `has_scan: true` (with path, `units: mm`, `min_clearance_mm`, and `contact_zones`) or `has_scan: false`.

#### Key Automated Guardrails (`cad-run --strict`)

- **Gate 1 (ISO Fasteners, Connectivity, Slots & Access)**: Enforces single connected solids (`ERR_DISCONNECTED_SOLID`), ISO 273 bore & obround-slot widths (`fdm_3dp` / `sheet_metal` allow ISO Coarse up to `+5%` oversize; tap drills are never oversized), `>= 1.5 * D` hole edge margins, and ISO 4762 wrench tool clearance.
- **Gate 2 (OCCT Interference)**: Rejects any assembly overlap `> 0.001 mm³`.
- **Gate 3 (Scan / STEP Keep-Out)**: Checks collisions & minimum clearance against `.stl`/`.obj`/`.ply`/`.step`/`.stp` models outside declared `ContactZone`s.
- **Gate 4 (Process & Sheet Metal DFM)**: Flags CNC billet removal `> 75%`, brittle sheet-metal alloys (`6061`/`7075`), plates `>= 6 mm`, inner bend radius `< 1.0 * t`, and holes/slots closer than `2 * t + R` to a bend line.
- **Fast 3DP iteration**: Pass `--skip-drawing` to skip 2D PDF/SVG/DXF generation while keeping `preview.png`, per-part previews, STL, and STEP outputs.

---

### 4 Ready-to-Use English Starter Prompts

#### Prompt 1 — 3D-Printed Split PCB Enclosure (with `.step` Keep-Out & `--skip-drawing`)
> Reference example: [`examples/pcb_enclosure.py`](../examples/pcb_enclosure.py) (for scan-free parametric 3DP, see [`examples/sensor_mount_3dp.py`](../examples/sensor_mount_3dp.py))

```text
Using the headless-cad skill, design a split 3D-printable PETG enclosure (process="fdm_3dp") for examples/scans/trial_board.step:
1. Run cad-inspect-scan on examples/scans/trial_board.step first and orient the board so the jumper sockets face UP (+Z) via scan_rotation_deg / scan_translation.
2. Build bottom_shell + top_lid with 2.4 mm side walls, 2.0 mm floor/ceiling, a 1.2 mm wide × 1.5 mm tall step-lip rabbet (0.12 mm clearance), 4× M2.5 tapped PCB standoffs, and 4 compact M2 Coarse One-Round-One-Slot corner mounting tabs.
3. Cut upward-facing jumper socket openings in top_lid and maintain >= 1.0 mm Gate 3 clearance around the board and solder pins.
4. Confirm any missing parameters with cad-check-brief first, then run:
   cad-run design.py --skip-drawing --out build_pcb/ --strict
   and show me preview.png plus both per-part previews.
```

#### Prompt 2 — Sheet Metal Bent Bracket (`Aluminum 5052-H32`, One-Round-One-Slot, 2D Drawing & `*_flat.dxf`)
> Reference example: [`examples/sheet_metal_bracket.py`](../examples/sheet_metal_bracket.py)

```text
Using the headless-cad skill, design a single-piece 90-degree sheet-metal L-bracket (l_bracket, process="sheet_metal", material="Aluminum 5052-H32", quantity=2, has_scan=false):
- Envelope: 70 mm wide × 48 mm base leg × 56 mm vertical leg, thickness t = 2.5 mm, concentric 90° bend (inner R = 2.5 mm, outer R = 5.0 mm, K = 0.40), R4.0 outer corner fillets.
- Mounting holes (One-Round-One-Slot on both flanges, satisfying >= 1.5*D edge margin and >= 2*t + R bend distance):
  - Base flange: 2× M6 Coarse (36 mm pitch, round + 4 mm elongated slot) at Y = 29 mm.
  - Vertical flange: 2× M5 Coarse (36 mm pitch, round + 4 mm elongated slot) at Z = 34 mm.
- Populate SheetMetalInfo with bend specs and 1:1 flat_circles / flat_slots so parts/l_bracket_flat.dxf is laser-cut ready.
Verify brief.yaml with cad-check-brief, run cad-run --out build_sm/ --strict, and return preview.png, the 2-page PDF drawing, and the flat DXF path.
```

#### Prompt 3 — CNC Machined Part + Toleranced Multi-Page Engineering Drawing
> Reference example: [`examples/engine_mount_pair.py`](../examples/engine_mount_pair.py)

```text
Using the headless-cad skill, design a symmetric CNC engine mount pair (mount_left, mount_right) in Aluminum 6061-T6 (process="cnc", general_tolerance="ISO 2768-m", Clear Anodize, C0.5 deburr):
- Inspect examples/scans/engine_bay.stl (units: mm) with cad-inspect-scan, keep >= 3.0 mm clearance from the central coolant pipe, and define ContactZones on the chassis pad (Z=0) and engine boss (Y=65).
- Base flange: 56 × 34 × 12 mm with 2× M8 Medium clearance holes (28 mm pitch, passing 1.5*D edge margin & ISO 4762 wrench access).
- Engine flange: 52 × 14 × 52 mm with a central Ø16.0 H7 bushing bore declared in functional_bores.
- Connect the two flanges with a smooth Loft arm fused into a single connected solid (0 ERR_DISCONNECTED_SOLID).
Validate via cad-check-brief, run cad-run --out build_v2/ --strict, and deliver per-part SolidWorks STEP files plus the 3-page PDF engineering drawing.
```

#### Prompt 4 — Visual Review & Iteration Prompts (After Inspecting `preview.png`)

```text
# Pattern A — Fix cutout orientation & inspect individual parts
I reviewed preview.png and need two revisions:
1. Move the jumper socket cutouts from the bottom shell to top_lid (+Z) with at least 1.0 mm clearance on all sides.
2. Make sure per-part previews (parts/*_preview.png) are rendered so I can inspect the inner step-lip and standoffs clearly.
Re-run cad-run --skip-drawing --strict and show me the updated previews once all gates pass.

# Pattern B — Shrink envelope & refine fastening
The enclosure is taller than needed. Minimize overall Z height while keeping wall thickness >= 2.0 mm and Gate 3 scan clearance >= 1.0 mm, and switch the mounting ears to two pairs (4 total) of M2 One-Round-One-Slot tabs with a 1.2×1.5 mm step-lip rabbet. Re-run --strict and report the final bounding box.

# Pattern C — Resolve Gate warnings & export final manufacturing package
verification_report.json flagged TOOL_ACCESS_OBSTRUCTED / SHEET_METAL_HOLE_NEAR_BEND on the vertical flange. Shift the hole pair 6 mm away from the bend line, confirm 0 failures and 0 warnings under --strict, and export the final multi-page PDF, *_flat.dxf, and per-part SolidWorks STEP files.
```
