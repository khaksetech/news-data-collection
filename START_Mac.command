#!/bin/bash
cd "$(dirname "$0")" || exit 1
if ! python3 --version >/dev/null 2>&1; then
  echo "Python is not on this computer yet. Install it from https://www.python.org/downloads/ and open this file again."
  open "https://www.python.org/downloads/"
  exit 1
fi
python3 app.py
