#!/bin/bash
# Builds "Kenni DSC Signer.app" into ./dist. Run from Terminal:  ./build_mac.sh
set -euo pipefail
cd "$(dirname "$0")"

PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer is needed. Install it with:  brew install python@3.13"
  exit 1
fi
echo "Using $($PY --version)"

if [ ! -d .venv ]; then "$PY" -m venv .venv; fi
./.venv/bin/python -m pip install --quiet --upgrade pip
./.venv/bin/python -m pip install --quiet -r requirements.txt pyinstaller

if [ "${1:-}" = "--run" ]; then
  exec ./.venv/bin/python run.py
fi

rm -rf build dist
./.venv/bin/python -m PyInstaller --noconfirm --clean --windowed \
  --name "Kenni DSC Signer" \
  --osx-bundle-identifier "app.kenni.dscsigner" \
  --add-data "dscsigner/ui:dscsigner/ui" \
  --collect-all pypdfium2 \
  --collect-all pypdfium2_raw \
  --collect-submodules pkcs11 \
  --collect-submodules pyhanko \
  --collect-data pyhanko \
  --collect-all pyhanko_certvalidator \
  --collect-data tzlocal \
  --hidden-import asn1crypto \
  run.py

echo
echo "Built: $(pwd)/dist/Kenni DSC Signer.app"
echo "Open it with:  open \"dist/Kenni DSC Signer.app\""
