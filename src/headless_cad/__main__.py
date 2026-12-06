"""Allow `python -m headless_cad` execution."""

from headless_cad.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
