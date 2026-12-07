# agent-cad-skill (`headless-cad` v0.2.2)

**English** | **[繁體中文](#繁體中文)**

An open-source, cross-harness **AI Agent CAD Skill** and headless Python **CAD-as-Code** pipeline powered by `build123d` (OpenCASCADE / OCCT), `trimesh`, and `matplotlib` (`Agg` backend — zero GUI, Qt, or X11 dependencies).

Turn natural-language prompts + reference 3D scans / `.step` boards into **SolidWorks / FreeCAD-editable STEP AP214**, **3D-printable STLs**, **2×2 orthographic previews**, and **multi-page 2D engineering drawings**—guarded by 4 automated mechanical verification gates.

| 3D-Printed Split PCB Enclosure (`pcb_enclosure.py`) | CNC Loft Engine Mount Pair + 2D Drawing (`engine_mount_pair.py`) |
| :---: | :---: |
| ![PCB Enclosure Preview with STEP Scan Keep-Out](docs/assets/pcb_enclosure_preview.png) | ![Engine Mount Pair 2D Engineering Drawing](docs/assets/engine_mount_drawing.png) |
| Split `bottom_shell` + `top_lid` (`57.8×57.7×15.2 mm`) with 1.2×1.5 mm step-lip rabbet, M2.5 standoffs, upward jumper cutouts & `trial_board.step` Gate 3 clearance check | Symmetric CNC Loft brackets avoiding a 3D scan coolant pipe, exported to SolidWorks AP214 `.step` + multi-page A4 PDF / SVG / DXF with `Ø16.00 H7` callout |

---

## 1-Liner Install & Demo

**Fastest (via `Makefile`)**:

```bash
git clone https://github.com/JerryLai0620/agent-cad-skill.git && cd agent-cad-skill && make setup && make demo
```

**With `uv` (1-liner)**:

```bash
uv venv --python 3.12 && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/cad-doctor
```

**With standard `python3` / `pip` (1-liner)**:

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/cad-doctor
```

Run the included demos anytime:

```bash
make demo              # Fast 3D-print PCB enclosure (--skip-drawing -> build_pcb/)
make demo-sheet-metal  # Aluminum 5052-H32 bent bracket + 2D drawing + 1:1 *_flat.dxf (-> build_sm/)
make demo-sensor       # Scan-free pure-parametric 3DP sensor mount (--skip-drawing -> build_sensor/)
make demo-cnc          # CNC engine mount pair + 3-page 2D engineering drawing (-> build_v2/)
make test              # Run full 41-test pytest verification suite
```

---

## Mount to Your AI Agent (Claude Code / Cursor / Antigravity)

This repository ships a cross-harness [`SKILL.md`](SKILL.md) with a **Clarification-First Gate** (forces the agent to confirm missing dimensions via `cad-check-brief` before writing any CAD code).

### Claude Code
```bash
mkdir -p .claude/skills/headless-cad && cp SKILL.md .claude/skills/headless-cad/SKILL.md
```

### Cursor
```bash
mkdir -p .cursor/skills/headless-cad && cp SKILL.md .cursor/skills/headless-cad/SKILL.md
```
*(Or copy `SKILL.md` into `.cursor/rules/headless-cad.mdc` if using Cursor Project Rules.)*

### Antigravity
```bash
mkdir -p .agents/skills/headless-cad && cp SKILL.md .agents/skills/headless-cad/SKILL.md
```
*(Or open this repository directly as your workspace—Antigravity reads `SKILL.md` natively.)*

### 1-Sentence Starter Prompt (Copy & Paste)

> Using the `headless-cad` skill, inspect `examples/scans/trial_board.step` with `cad-inspect-scan`, ask me to confirm any missing enclosure dimensions via `cad-check-brief`, then design a split 3D-printable PETG enclosure with a step-lip rabbet and run `cad-run --skip-drawing --strict` so I can review `preview.png`.

> **More Usage Guidelines & Ready-to-Use Prompts**: See [`docs/USAGE_AND_PROMPTS.md`](docs/USAGE_AND_PROMPTS.md) for Clarification-First best practices, DFM guardrails, and **4 bilingual copy-paste prompts** (PCB 3DP enclosure, 5052-H32 sheet-metal bracket, CNC toleranced drawing, and `preview.png` review/iteration patterns).

---

## Importing `.step` into SolidWorks / FreeCAD

Every `cad-run` exports both a full assembly (`<out>/<project>.step`) and per-part B-Rep files (`<out>/parts/<part_name>.step`):

- **SolidWorks (FeatureWorks)**: **File → Open** `<out>/parts/<part_name>.step` → right-click the imported body in the FeatureManager tree → **FeatureWorks → Recognize Features** (**Automatic** or **Interactive**) to recover native editable extrusions, fillets, and holes.
- **FreeCAD**: **File → Import** `<out>/<project>.step` (or any individual part in `parts/`)—clean B-Rep solids load directly into the Part / PartDesign workbench without mesh conversion.

---

## 4 Automated Verification Gates & CLI Reference

- **Gate 1 — ISO Fasteners, Connectivity, Slots & Access**: Single-solid connectivity (`ERR_DISCONNECTED_SOLID`), ISO 262 preferred threads (`M2`–`M12`), ISO 273 B-Rep bore & obround-slot audit (`fdm_3dp`/`sheet_metal` Coarse `+5%` clearance oversize), hole edge margin (`>= 1.5*D`), and ISO 4762 wrench clearance.
- **Gate 2 — OCCT Interference Check**: Broad-phase bounding-box culling + narrow-phase B-Rep boolean intersection (`vol <= 1e-3 mm³`).
- **Gate 3 — 3D Scan & STEP Keep-Out**: Bidirectional collision & minimum clearance check against `.stl`, `.obj`, `.ply`, `.step`, and `.stp` models (respecting `ContactZone` mating surfaces and scan transforms).
- **Gate 4 — Process & Sheet Metal DFM**: CNC billet removal ratio (`> 75%` warning), sheet-metal brittle alloy (`6061`/`7075`) & thick plate (`>= 6 mm`) checks, bend radius (`R >= 1.0*t`), hole-to-bend clearance (`>= 2.0*t + R`), and 1:1 flat-pattern DXF (`*_flat.dxf`).

| Command | Description |
| :--- | :--- |
| `cad-doctor` | Check OS, Python, package versions, and run headless STEP + `Agg` self-tests |
| `cad-check-brief brief.yaml [--json]` | Enforce Clarification-First intake checks before writing `design.py` |
| `cad-inspect-scan <file>` | Inspect `.stl`/`.obj`/`.ply`/`.step`/`.stp` bounds, extents, centroid & watertightness |
| `cad-run <design.py \| spec.yaml> --out <dir> [--strict] [--skip-drawing] [--no-dxf]` | Run Gates 1–4, render assembly & per-part previews, export STEP/STL/PDF/SVG/DXF |
| `cad-build <spec.yaml> --out <dir> [--strict]` | Legacy v0.1 declarative YAML build pipeline |

---

## 繁體中文

一套開源、跨 Agent Harness（支援 **Claude Code / Cursor / Antigravity**）的無頭（Headless）Python **CAD-as-Code** 工具與 Skill，底層採用 `build123d`（OpenCASCADE / OCCT）、`trimesh` 與 `matplotlib`（`Agg` 後端，完全不依賴 GUI、Qt 或 X11）。

從口語需求與 3D 掃描檔／`.step` 電路板出發，自動產出 **SolidWorks / FreeCAD 可直接編輯的 STEP AP214**、**3D 列印分件 STL**、**2×2 正交預覽圖** 與 **多頁可加工 2D 工程圖**，並內建四道自動化機械質檢閘門。

### 一行安裝與快速體驗

**最快方式（使用 `Makefile`）**：

```bash
git clone https://github.com/JerryLai0620/agent-cad-skill.git && cd agent-cad-skill && make setup && make demo
```

**使用 `uv`（一行安裝 + 環境自檢）**：

```bash
uv venv --python 3.12 && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/cad-doctor
```

**使用標準 `python3` / `pip`（一行安裝 + 環境自檢）**：

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/cad-doctor
```

常用一鍵指令：

```bash
make demo              # 一鍵跑通 3D 列印 PCB 保護殼範例（--skip-drawing -> build_pcb/）
make demo-sheet-metal  # 一鍵跑通 Aluminum 5052-H32 鈑金折彎支架＋2D 圖＋1:1 展開 DXF（-> build_sm/）
make demo-sensor       # 一鍵跑通免掃描檔純參數 3DP 感測器固定座（--skip-drawing -> build_sensor/）
make demo-cnc          # 一鍵跑通 CNC 雙對稱引擎腳＋3 頁 2D 工程圖範例（-> build_v2/）
make test              # 執行全部 41 項 pytest 驗證
```

### 掛載到 AI Agent（Claude Code / Cursor / Antigravity）

本專案根目錄附帶跨平台標準 [`SKILL.md`](SKILL.md)，內建 **先澄清再開畫（Clarification-First）** 規則，確保 AI 在動手寫 CAD 程式前先用 `cad-check-brief` 把缺漏尺寸問清楚。

- **Claude Code**：`mkdir -p .claude/skills/headless-cad && cp SKILL.md .claude/skills/headless-cad/SKILL.md`
- **Cursor**：`mkdir -p .cursor/skills/headless-cad && cp SKILL.md .cursor/skills/headless-cad/SKILL.md`（或複製到 `.cursor/rules/headless-cad.mdc`）
- **Antigravity**：`mkdir -p .agents/skills/headless-cad && cp SKILL.md .agents/skills/headless-cad/SKILL.md`（或直接開啟本 Repo 工作區即可自動讀取）

#### 一句話開箱即用範例 Prompt（直接複製貼上）

> 請使用 `headless-cad` skill，先用 `cad-inspect-scan` 探測 `examples/scans/trial_board.step` 的尺寸與孔位，若有未確認的壁厚、鎖附方式或接口餘量請先用 `cad-check-brief` 向我確認，接著建立附階梯止口的上下分體 PETG 外殼並執行 `cad-run --skip-drawing --strict` 產出 `preview.png` 讓我審核。

> **完整使用規範與 4 組實戰 Prompt**：詳見 [**`docs/USAGE_AND_PROMPTS.md`**](docs/USAGE_AND_PROMPTS.md)（包含 Clarification-First 提問觸發原則、常見防呆與 DFM 規則速查，以及 PCB 外殼／鈑金折彎／CNC 工程圖／看 `preview.png` 監工迭代的中英文示範句型）。

### 匯入 SolidWorks（FeatureWorks）與 FreeCAD

每次執行 `cad-run` 皆會同時輸出總裝 `<out>/<project>.step` 與單件 `<out>/parts/<part_name>.step`（B-Rep AP214 格式）：

- **SolidWorks**：**檔案 → 開啟** `<out>/parts/<part_name>.step` → 於左側 FeatureManager 對匯入實體按右鍵 → **FeatureWorks → 辨識特徵（自動／互動式）**，即可還原成可自由修改的原生特徵。
- **FreeCAD**：**檔案 → 匯入** `.step`，可直接於 Part / PartDesign 工作台進行 B-Rep 編輯。

### 專案目錄結構

```text
├── Makefile                       # make setup / demo / demo-sheet-metal / demo-sensor / demo-cnc / test
├── SKILL.md                       # 跨 Harness Agent Skill 規範與 4 階段工作流
├── docs/
│   ├── USAGE_AND_PROMPTS.md       # 使用規範、DFM 防呆速查與 4 組中英文示範 Prompt
│   └── assets/                    # README 展示預覽圖與 2D 工程圖 PNG
├── examples/
│   ├── engine_mount_pair.py       # CNC 雙對稱 Loft 引擎腳避障＋多頁 2D 工程圖範例
│   ├── pcb_enclosure.py           # 基於 trial_board.step 之階梯止口 3D 列印外殼
│   ├── sheet_metal_bracket.py     # Aluminum 5052-H32 鈑金折彎支架＋一圓一腰＋1:1 展開 DXF
│   ├── sensor_mount_3dp.py        # 無外部 STEP 檔之純參數免支撐 3DP 感測器固定座
│   └── scans/                     # 合成引擎室掃描與參考 PCB STEP 檔
├── specs/example_bracket.yaml     # v0.1 聲明式 YAML 規格範例
├── src/headless_cad/              # 核心建模、四道質檢閘門、出圖、預覽與 CLI
├── tests/                         # 41 項單元與端到端 pytest 測試
└── handoff/02_EXECUTION_LOG.md
```

### License

MIT License — see [LICENSE](LICENSE).
