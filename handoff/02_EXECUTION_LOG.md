# Headless CAD Pipeline — `02_EXECUTION_LOG` (v0.1 → v0.2.2)

**交接模式**：純本地 Repo 交接（`handoff/02_EXECUTION_LOG.md`，已停用 Google Drive 交接）  
**最後更新時間**：2026-12-07  
**本地工作區**：`<WORKSPACE>`  
**整體狀態**：✅ **v0.1 ~ v0.2.2（含 Task 1 ~ Task 6）全數完成，36/36 `pytest` PASS，`pcb_enclosure --strict` 全閘門通過，PII 脫敏通過並已建立單一乾淨本地 commit**

---

## 1. 執行環境（Environment）

* **作業系統 / 架構**：macOS 26.5.2 (`arm64`)
* **Python 環境**：`<WORKSPACE>/.venv` (`Python 3.12.16`)
* **核心套件版本**：
  * `build123d`: `0.14.0`
  * `cadquery-ocp-novtk`: `8.0.1.1.0`（純無頭 OpenCASCADE，無 Qt / X11 相依）
  * `trimesh`: `5.2.2`、`rtree`: `1.4.1`、`scipy`: `1.18.1`、`matplotlib`: `3.11.2`（`Agg` 純無頭後端）
  * `pydantic`: `2.14.4`、`pyyaml`: `6.0.4`、`ezdxf`: `1.4.5`、`svgwrite`: `1.4.3`、`reportlab`: `5.1.3`、`pytest`: `9.2.0`
* **CLI 指令**：`cad-build`、`cad-run`、`cad-check-brief`、`cad-inspect-scan`、`cad-doctor`

---

## 2. 版本演進摘要

### v0.1（Phase 1 — 13/13 tests）
* 建立規格驅動 CAD-as-Code 管線：`standards.py`（ISO 262 / ISO 273）、`schema.py`（Pydantic v2）、`builder.py`、`verify.py`（Gate 1 雙層孔徑審計 + Gate 2 寬／窄相干涉檢測）、`drawing.py`（OCCT HLR 正交投影至 SVG/PDF/DXF）與 `cli.py`（`cad-build`）。
* 修正 `specs/example_bracket.yaml` 中 `mating_spacer` 的右手定則旋轉座標（`[15.0, 6.0, 20.0]` → `[15.0, 14.0, 20.0]`）並過濾 R2 內圓角避免誤報。

### v0.2 / v0.2.1（Phase 2 — 29/29 tests）
* 升級為 Python-first `design_api.py`（`DesignBundle`、`ContactZone`、`FunctionalBoreSpec` 如 `"22.0 H7"`、`SheetMetalInfo`、分件 `.step`/`.stl` 導出）與統一入口 `cad-run`。
* 新增 Clarification-First 閘門 `intake.py`（`cad-check-brief`）、3D 掃描探測與 Gate 3 雙向避障檢查 `scan_verify.py`（`cad-inspect-scan`）、無頭 2×2 預覽渲染 `preview.py`、一鍵環境診斷 `doctor.py`（`cad-doctor`）及跨 Harness `SKILL.md` / `README.md`。
* 落實 v0.2.1 機械與鈑金 DFM：孔邊距 `< 1.5*D`、ISO 4762 扳手淨空、CNC 掏空率 `> 75%`、`sheet_metal` 6061/7075 與厚板／折彎半徑／孔距折彎檢查、1:1 展開圖 `*_flat.dxf`、可加工多頁工程圖（`H1..Hn` 十字中心線、Datum XY、板厚與製造備註）。

### v0.2.2（Task 1 ~ Task 6 — 36/36 tests）
1. **單體連通性防呆（`ERR_DISCONNECTED_SOLID`）與引擎腳修復**：
   * 定位 `examples/engine_mount_pair.py` 原 `Face(Rectangle(...))` 靜默產出空面導致 `loft` 體積為 0 的根因；修正為 `Rectangle(...).face().moved(...)` 並於 Gate 1 加入 `check_solid_connectivity()`，確認 `mount_left` / `mount_right` 均為單一連續實體並正確投影 `BSPLINE` 曲線。
2. **原生 `.step` / `.stp` 掃描匯入**：
   * `scan_verify.py` 的 `load_scan_mesh()` 支援透過 `build123d.import_step()` 載入並離散化 `.step` / `.stp`（並支援 `scan_rotation_deg` / `scan_translation` 變換），實測 `examples/scans/trial_board.step`：`50.80 × 34.29 × 11.60 mm`、`is_watertight: true`、3 實體（PCB + 2 排 1×10 排針）與 4 個不對稱 `Ø2.20 mm` 安裝孔。
3. **一圓一腰、製程過孔餘量與 `--skip-drawing`**：
   * 新增 `make_obround_slot()`、`extract_obround_slots()` / `audit_brep_slots()`（`NON_STANDARD_SLOT_WIDTH`）、`fdm_3dp`/`sheet_metal` ISO 273 Coarse +5% 過孔放行（攻牙底孔與 CNC 維持嚴格標準），並支援 `cad-run --skip-drawing`。
4. **上下殼階梯止口、朝上排針與極致收窄外框（`examples/pcb_enclosure.py`）**：
   * 於 `design_api.py` 新增 `make_step_lip_rabbet()`（寬 `1.2 mm`、高 `1.5 mm`、列印裝配餘量 `0.12 mm`），下殼公止口（`Z: 3.0 → 4.5 mm`）對齊上蓋母止口（Gate 2 零干涉）。
   * 翻正倒置匯出的 `trial_board.step`（`Rx(180°)` + 平移 `(0, 34.29, 1.51)`），讓 2 排 1×10 jumper socket 朝上並於 `top_lid` 開出精確插拔槽（四邊餘量 `1.12~1.14 mm`），移除底面錯誤開孔。
   * 維持側壁 `2.4 mm`、上下底面 `2.0 mm`（均 `>= 2.0 mm`）、底部焊腳淨空 `1.095 mm`、排針頂部內縮 `0.505 mm` 完整藏於盒內；搭配 4 支 M2.5 支撐柱（`Ø6.8 mm` / 底孔 `Ø2.05 mm`）與上下兩對共 4 個緊湊 M2 Coarse（`Ø2.6 mm`）一圓一腰四角鎖附耳，整盒壓縮至 **`57.8 × 57.7 × 15.2 mm`**。
   * 於 `preview.py` 修復面片抽稀破面問題並新增 `render_part_previews()`，除總裝疊加圖 `build_pcb/preview.png` 外，額外輸出 `build_pcb/parts/bottom_shell_preview.png` 與 `build_pcb/parts/top_lid_preview.png`。

---

## 3. 最終驗證與實跑結果

### 3.1 `.venv/bin/cad-run examples/pcb_enclosure.py --skip-drawing --out build_pcb/ --strict`

```text
Verification Report for 'pcb_enclosure' (strict=True): PASS
  [PASS] Gate 1: ISO Fasteners & Bore Audit (failures=0, warnings=0)
  [PASS] Gate 2: OCCT Interference Check (failures=0, warnings=0)
  [PASS] Gate 3: 3D Scan Clearance & Keep-Out (failures=0, warnings=0)
  [PASS] Gate 4: Process & Sheet Metal DFM (failures=0, warnings=0)
```

* 產出：`build_pcb/preview.png`、`build_pcb/parts/bottom_shell_preview.png`、`build_pcb/parts/top_lid_preview.png`、`build_pcb/parts/bottom_shell.stl`、`build_pcb/parts/top_lid.stl`、`build_pcb/pcb_enclosure.step`、`build_pcb/verification_report.json`（`--skip-drawing` 已略過 `.pdf`/`.svg`/`.dxf`）。

### 3.2 `.venv/bin/pytest -v`（36/36 PASSED）

```text
tests/test_dfm_v21.py:      4 passed
tests/test_intake.py:       4 passed
tests/test_interference.py: 5 passed
tests/test_pipeline_e2e.py: 3 passed
tests/test_scan_verify.py:  4 passed
tests/test_standards.py:    5 passed
tests/test_v22_features.py: 7 passed
tests/test_v2_e2e.py:       4 passed
---------------------------------------
Total: 36 passed in 51.84s (0 failed, 0 skipped)
```

---

## 4. 個資脫敏、`.gitignore` 與 Git 狀態

* **PII 脫敏稽核**：掃描全部擬提交檔案（含 `examples/scans/trial_board.step` 檔頭、`handoff/02_EXECUTION_LOG.md` 與 `git diff --cached`），結果為 **0 筆個人 email、0 筆本機絕對路徑、0 筆私人帳號或金鑰**。
* **`.gitignore` 檢查**：已確認排除 `.venv/`、`build/`、`build_v2/`、`build_pcb/`、`__pycache__/`、`.pytest_cache/`、`*.egg-info/`。
* **Git 提交與推送狀態**：以單一乾淨 commit 建於 `origin/main` (`c623bb2`) 之上（保留遠端 `LICENSE`，採無個資之 noreply author）並推送至 `https://github.com/JerryLai0620/agent-cad-skill`。
