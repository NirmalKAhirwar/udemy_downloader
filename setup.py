#!/usr/bin/env python3
"""One-command setup for Windows and macOS.

Run from this folder:

    Windows: python setup.py
    macOS:   python3 setup.py

Add --launch to open the GUI after setup finishes.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
REQUIREMENTS = ROOT / "requirements.txt"
COOKIES = ROOT / "cookies.json"


def venv_python() -> Path:
    """Path to the interpreter inside the project virtual environment."""
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def run(command: list[str]) -> None:
    print("+ " + " ".join(command))
    subprocess.run(command, cwd=ROOT, check=True)


def verify_dependencies(python: Path) -> None:
    run(
        [
            str(python),
            "-c",
            "import requests, imageio_ffmpeg; print('Dependencies OK')",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up the downloader on Windows or macOS.")
    parser.add_argument(
        "--launch",
        action="store_true",
        help="launch the desktop GUI after setup",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="verify an existing setup without installing anything",
    )
    args = parser.parse_args(argv)

    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is required.", file=sys.stderr)
        return 1

    print(f"Project folder: {ROOT}")
    python = venv_python()

    try:
        if args.check_only:
            if not python.is_file():
                print("Virtual environment is missing. Run setup first.", file=sys.stderr)
                return 1
            verify_dependencies(python)
        else:
            if not REQUIREMENTS.is_file():
                print(f"Missing {REQUIREMENTS}", file=sys.stderr)
                return 1
            if not python.is_file():
                run([sys.executable, "-m", "venv", str(VENV_DIR)])
            run(
                [
                    str(python),
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "-r",
                    str(REQUIREMENTS),
                ]
            )
            verify_dependencies(python)
    except subprocess.CalledProcessError as exc:
        print(f"Setup failed while running: {' '.join(exc.cmd)}", file=sys.stderr)
        return 1

    if COOKIES.is_file():
        print("cookies.json found.")
    else:
        print("cookies.json missing — export your browser cookies before downloading.")

    if args.launch:
        run([str(python), str(ROOT / "udemy_gui.py")])
    else:
        gui_file = "udemy_gui.py"
        if os.name == "nt":
            start = f'"{VENV_DIR}\\Scripts\\python.exe" "{gui_file}"'
        else:
            start = f'"{VENV_DIR}/bin/python" "{gui_file}"'
        print(f"Setup complete. Start the GUI with: {start}")
        setup_cmd = "python" if os.name == "nt" else "python3"
        print(f"Or set up and open the GUI in one step: {setup_cmd} setup.py --launch")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
