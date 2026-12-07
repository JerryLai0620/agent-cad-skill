.PHONY: help setup doctor demo demo-cnc demo-sheet-metal demo-sensor test clean

VENV := .venv
PYTHON := $(shell command -v python3.12 || command -v python3.11 || command -v python3)
UV := $(shell command -v uv)

help:
	@echo "agent-cad-skill (headless-cad) commands:"
	@echo "  make setup            - Create .venv (uv or python3 venv), install deps, run cad-doctor"
	@echo "  make demo             - Run strict 3D-print PCB enclosure demo (--skip-drawing -> build_pcb/)"
	@echo "  make demo-cnc         - Run CNC engine mount pair + multi-page 2D drawing demo (-> build_v2/)"
	@echo "  make demo-sheet-metal - Run Aluminum 5052-H32 sheet-metal bracket + flat DXF demo (-> build_sm/)"
	@echo "  make demo-sensor      - Run scan-free parametric 3DP sensor mount demo (--skip-drawing -> build_sensor/)"
	@echo "  make doctor           - Verify headless build123d + matplotlib Agg environment"
	@echo "  make test             - Run full pytest verification suite"
	@echo "  make clean            - Remove generated build directories"

setup:
	@if [ -n "$(UV)" ]; then \
		echo "Using uv to create $(VENV) and install dependencies..."; \
		$(UV) venv --python 3.12 $(VENV); \
		$(UV) pip install --python $(VENV)/bin/python -e ".[dev]"; \
	else \
		echo "Using $(PYTHON) venv + pip to create $(VENV)..."; \
		$(PYTHON) -m venv $(VENV); \
		$(VENV)/bin/python -m pip install --upgrade pip; \
		$(VENV)/bin/pip install -e ".[dev]"; \
	fi
	$(VENV)/bin/cad-doctor

doctor:
	$(VENV)/bin/cad-doctor

demo:
	$(VENV)/bin/cad-run examples/pcb_enclosure.py --skip-drawing --out build_pcb/ --strict
	@echo ""
	@echo "Demo complete! Inspect outputs:"
	@echo "  - Preview (assembly): build_pcb/preview.png"
	@echo "  - Preview (parts):    build_pcb/parts/bottom_shell_preview.png, build_pcb/parts/top_lid_preview.png"
	@echo "  - 3D Print STLs:      build_pcb/parts/bottom_shell.stl, build_pcb/parts/top_lid.stl"
	@echo "  - SolidWorks STEPs:   build_pcb/pcb_enclosure.step, build_pcb/parts/*.step"

demo-cnc:
	$(VENV)/bin/cad-run examples/engine_mount_pair.py --out build_v2/ --strict

demo-sheet-metal:
	$(VENV)/bin/cad-run examples/sheet_metal_bracket.py --out build_sm/ --strict
	@echo ""
	@echo "Sheet-metal demo complete! Inspect outputs:"
	@echo "  - Preview:       build_sm/preview.png"
	@echo "  - 2D Drawing:    build_sm/sheet_metal_bracket.pdf (2 pages: Assembly + Part Detail)"
	@echo "  - 1:1 Flat DXF:  build_sm/parts/l_bracket_flat.dxf"
	@echo "  - SolidWorks:    build_sm/parts/l_bracket.step"

demo-sensor:
	$(VENV)/bin/cad-run examples/sensor_mount_3dp.py --skip-drawing --out build_sensor/ --strict
	@echo ""
	@echo "3DP sensor mount demo complete! Inspect outputs:"
	@echo "  - Preview:       build_sensor/preview.png"
	@echo "  - 3D Print STL:  build_sensor/parts/sensor_mount.stl"
	@echo "  - SolidWorks:    build_sensor/parts/sensor_mount.step"

test:
	$(VENV)/bin/pytest -v

clean:
	rm -rf build build_v2 build_pcb build_sm build_sensor .pytest_cache
