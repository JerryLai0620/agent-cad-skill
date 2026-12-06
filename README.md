# agent-cad-skill (`headless-cad` v0.2.2)

**English** | **[繁體中文](#繁體中文)**

An open-source, cross-harness AI Agent CAD skill and headless Python CAD-as-Code pipeline powered by `build123d` (OpenCASCADE / OCCT), `trimesh`, and `matplotlib` (`Agg` backend — zero GUI, Qt, or X11 dependencies).

Generate SolidWorks/FreeCAD-editable **B-Rep STEP AP214** models, **3D-printable STLs**, **2×2 orthographic previews**, and **multi-page 2D engineering drawings** with automated mechanical verification gates.

---

## Key Features

- **Clarification-First Gate (`cad-check-brief`)**: Blocks modeling if required dimensions, thicknesses, processes, or mounting interfaces are missing or `TBD`, returning a structured list of clarifying questions.
- **Dual Input Modes**:
  - **Python-first `design.py` (`DesignBundle`)**: Full parametric modeling (`Loft`, `Sweep`, multi-part assemblies, `make_obround_slot`, `make_step_lip_rabbet`) with automatic per-part export.
  - **Declarative `spec.yaml`**: Backward-compatible YAML workflow (`cad-build` or `cad-run`).
- **4 Automated Verification Gates**:
  - **Gate 1 (ISO Fasteners, Connectivity, Slots & Access)**: Single-solid connectivity (`ERR_DISCONNECTED_SOLID`), ISO 262 preferred threads (`M2`–`M12`), ISO 273 clearance/tap-drill B-Rep audit (with `fdm_3dp` / `sheet_metal` Coarse `+5%` clearance oversize & obround slot audit), hole edge margin (`>= 1.5*D`), and ISO 4762 screw-head + wrench clearance.
  - **Gate 2 (OCCT Interference Check)**: Broad-phase bounding-box culling + narrow-phase B-Rep boolean intersection (`vol <= 1e-3 mm³`).
  - **Gate 3 (3D Scan & STEP Keep-Out)**: Bidirectional collision and minimum clearance checks against `.stl`, `.obj`, `.ply`, `.step`, and `.stp` reference models (with `ContactZone` exemptions and rigid scan transforms).
  - **Gate 4 (Process & Sheet Metal DFM)**: CNC billet material removal ratio (`> 75%` warning), sheet-metal alloy (`6061`/`7075`) & thick-plate (`>= 6 mm`) checks, inner bend radius (`R >= 1.0*t`), hole-to-bend clearance (`>= 2.0*t + R`), and 1:1 flat-pattern DXF (`*_flat.dxf`).
- **Visual Supervision & Machinable Outputs**:
  - `preview.png` + per-part `parts/<part>_preview.png` (headless 2×2 ortho renders with scan overlay & red collision markers).
  - Assembly + individual `parts/<part>.step` / `.stl` files.
  - Multi-page A4 PDF (Assembly + Part Detail Sheets with `H1..Hn` crosshairs, Datum XY coordinates, functional bore tolerances like `16.0 H7`, and manufacturing notes), plus `.svg` and layered `.dxf`.

---

## 3-Step Quickstart

```bash
# 1. Create a Python 3.11/3.12 virtual environment and verify headless rendering
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/cad-doctor

# 2. Inspect a 3D scan or reference STEP model (e.g. a PCB assembly)
.venv/bin/cad-inspect-scan examples/scans/trial_board.step

# 3. Run verification gates and export 3D/2D deliverables
.venv/bin/cad-run examples/engine_mount_pair.py --out build_v2/
# Or fast 3D-printing mode (--skip-drawing skips PDF/SVG/DXF):
.venv/bin/cad-run examples/pcb_enclosure.py --skip-drawing --out build_pcb/ --strict
```

Legacy v0.1 YAML spec runner:

```bash
.venv/bin/cad-build specs/example_bracket.yaml --out build/
```

---

## CLI Reference

| Command | Description |
| :--- | :--- |
| `cad-doctor` | Check OS, Python, package versions, and run headless STEP / `Agg` self-tests |
| `cad-check-brief brief.yaml [--json]` | Enforce Clarification-First intake checks before modeling |
| `cad-inspect-scan <file>` | Inspect `.stl`/`.obj`/`.ply`/`.step`/`.stp` bounds, extents, centroid & watertightness |
| `cad-run <design.py \| spec.yaml> --out <dir> [--strict] [--skip-drawing] [--no-dxf]` | Run Gates 1–4, render assembly & per-part previews, export STEP/STL/PDF/SVG/DXF |
| `cad-build <spec.yaml> --out <dir> [--strict]` | Legacy v0.1 declarative YAML build pipeline |

---

## Importing `.step` into SolidWorks (FeatureWorks)

Every `cad-run` exports both a total assembly STEP (`<out>/<project>.step`) and individual part STEP files (`<out>/parts/<part_name>.step`) in B-Rep AP214 format:

1. In SolidWorks, go to **File → Open** and choose `<out>/parts/<part_name>.step` (or `<out>/<project>.step`).
2. Right-click the imported solid in the FeatureManager tree → **FeatureWorks → Recognize Features**.
3. Run **Automatic** or **Interactive** recognition to recover native editable extrusions, fillets, and holes for final refinement.

---

## Running Tests

```bash
.venv/bin/pytest -v
```

---

## 繁體中文

一套開源、跨 Agent Harness（可掛載於 Antigravity、LUNA 或其他 Coding Agent）的無頭（Headless）Python CAD-as-Code 工具與 Skill，底層採用 `build123d`（OpenCASCADE / OCCT）、`trimesh` 與 `matplotlib`（`Agg` 後端，完全不依賴 GUI、Qt 或 X11）。

從自然語言需求與 3D 參考模型出發，自動產出可在 SolidWorks / FreeCAD 編輯的 **B-Rep STEP AP214**、**3D 列印分件 STL**、**2×2 正交預覽圖** 與 **多頁可加工 2D 工程圖**，並內建四道自動化機械質檢閘門。

### 核心功能

- **先澄清再開畫（Clarification-First Gate — `cad-check-brief`）**：只要關鍵尺寸、壁厚、製程、安裝孔位或掃描檔資訊缺漏或標記 `TBD`，即阻擋建模並輸出結構化反問清單，嚴禁 AI 瞎猜尺寸。
- **雙模式輸入**：
  - **Python-first `design.py`（`DesignBundle`）**：支援自由參數化建模（`Loft`、`Sweep`、多零件裝配、`make_obround_slot` 腰型孔、`make_step_lip_rabbet` 上下殼階梯止口）並自動分件導出。
  - **聲明式 `spec.yaml`**：完整相容 v0.1 簡易參數規格檔（`cad-build` 或 `cad-run`）。
- **四大自動化質檢閘門**：
  - **Gate 1（ISO 標準件、單體連通、腰型孔與扳手淨空）**：單一零件連通性檢查（`ERR_DISCONNECTED_SOLID`，防浮空斷臂）、ISO 262 優先螺紋（`M2`–`M12`）、ISO 273 過孔／攻牙底孔 B-Rep 審計（支援 `fdm_3dp` / `sheet_metal` Coarse `+5%` 過孔餘量與腰型孔槽寬檢查）、孔邊距（`>= 1.5*D`）及 ISO 4762 螺絲頭／扳手淨空檢查。
  - **Gate 2（OCCT 實體干涉）**：BoundingBox 粗篩 + OCCT 實體布林交集精檢（`vol <= 1e-3 mm³`）。
  - **Gate 3（3D 掃描與 STEP 避障）**：直接讀取 `.stl`、`.obj`、`.ply`、`.step`、`.stp` 參考檔進行雙向穿透與最小安全間隙檢查，並支援 `ContactZone` 合法貼合區與剛體姿態變換。
  - **Gate 4（製程與鈑金 DFM）**：CNC 毛坯掏空率（`> 75%` 成本提醒）、鈑金 `6061`/`7075` 脆裂與厚板（`>= 6 mm`）防呆、內折彎半徑（`R >= 1.0*t`）、孔距折彎線（`>= 2.0*t + R`）及 1:1 展開圖（`*_flat.dxf`）。
- **視覺化監工與可加工交付物**：
  - 自動產出總裝疊加圖 `preview.png` 與各零件獨立預覽圖 `parts/<part>_preview.png`（支援半透明外殼疊加參考板／掃描檔與紅色碰撞標記）。
  - 總裝 + 分件 `parts/<part>.step` / `.stl`。
  - 多頁 A4 工程圖 PDF（第 1 頁裝配總圖 + 第 2..N 頁單件加工圖，含 `H1..Hn` 孔中心十字線、Datum XY 座標、機能孔公差如 `16.0 H7` 與標題欄製造備註），另輸出 `.svg` 與分層 `.dxf`。

### 3 步驟快速上手

```bash
# 1. 建立 Python 3.11/3.12 虛擬環境並執行無頭環境自檢
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/cad-doctor

# 2. 探測 3D 掃描檔或參考 STEP 模型（例如電路板）
.venv/bin/cad-inspect-scan examples/scans/trial_board.step

# 3. 跑完質檢閘門並導出 3D/2D 交付物
.venv/bin/cad-run examples/engine_mount_pair.py --out build_v2/
# 3D 列印快速迭代模式（--skip-drawing 跳過 2D PDF/SVG/DXF 投影）：
.venv/bin/cad-run examples/pcb_enclosure.py --skip-drawing --out build_pcb/ --strict
```

### 匯入 SolidWorks 並以 FeatureWorks 編修

每次執行 `cad-run` 皆會產出總裝 `<out>/<project>.step` 與單件 `<out>/parts/<part_name>.step`（B-Rep AP214 格式）：

1. 在 SolidWorks 中點選 **檔案 → 開啟**，選取 `<out>/parts/<part_name>.step`（或總裝 `.step`）。
2. 於左側 FeatureManager 設計樹對匯入實體按右鍵 → **FeatureWorks → 辨識特徵（Recognize Features）**。
3. 選擇 **自動（Automatic）** 或 **互動式（Interactive）**，即可將伸長、圓角與孔位還原為可自由修改的原生 SolidWorks 特徵。

### 專案目錄結構

```text
├── SKILL.md                   # Cross-harness Agent Skill 規範與工作流
├── pyproject.toml             # 套件設定與 5 個 CLI 入口
├── specs/example_bracket.yaml # v0.1 聲明式規格範例
├── examples/
│   ├── engine_mount_pair.py   # CNC 雙對稱 Loft 引擎腳避障範例
│   ├── pcb_enclosure.py       # 基於 trial_board.step 之階梯止口 3D 打印保護殼
│   └── scans/                 # 合成引擎室掃描與參考 PCB STEP 檔
├── src/headless_cad/          # 核心建模、驗證、出圖、預覽與 CLI 模組
├── tests/                     # 單元與端到端測試（36 項 pytest）
└── handoff/02_EXECUTION_LOG.md
```

### 執行測試

```bash
.venv/bin/pytest -v
```

### License

MIT License — see [LICENSE](LICENSE).
