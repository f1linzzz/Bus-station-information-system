#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  if command -v python3.11 >/dev/null; then python3.11 -m venv .venv
  else python3 -m venv .venv; fi
fi
.venv/bin/python -c 'import PySide6.QtWidgets,reportlab,openpyxl' 2>/dev/null || .venv/bin/python -m pip install -r requirements.txt
exec .venv/bin/python main.py
