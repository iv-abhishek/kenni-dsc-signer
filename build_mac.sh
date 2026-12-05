#!/bin/bash
# Builds "Kenni DSC Signer.app" into ./dist.
#
#   bash build_mac.sh          build the app
#   bash build_mac.sh --run    run from source without building
#   bash build_mac.sh --dmg    build the app and package it as a .dmg
#
# Optional, for a Developer ID signed and notarized build (see docs/RELEASING.md):
#   CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)"
#   NOTARY_PROFILE="name given to: xcrun notarytool store-credentials"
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

SIGN_ARGS=()
if [ -n "${CODESIGN_IDENTITY:-}" ]; then
  SIGN_ARGS=(--codesign-identity "$CODESIGN_IDENTITY" --osx-entitlements-file packaging/entitlements.plist)
  echo "Signing with: $CODESIGN_IDENTITY"
fi

rm -rf build dist
./.venv/bin/python -m PyInstaller --noconfirm --clean --windowed \
  --name "Kenni DSC Signer" \
  --osx-bundle-identifier "app.kenni.dscsigner" \
  --icon packaging/icon.icns \
  --add-data "dscsigner/ui:dscsigner/ui" \
  --collect-all pypdfium2 \
  --collect-all pypdfium2_raw \
  --collect-submodules pkcs11 \
  --collect-submodules pyhanko \
  --collect-data pyhanko \
  --collect-all pyhanko_certvalidator \
  --collect-data tzlocal \
  --hidden-import asn1crypto \
  ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} \
  run.py

APP="dist/Kenni DSC Signer.app"
echo
echo "Built: $(pwd)/$APP"

if [ "${1:-}" != "--dmg" ]; then
  echo "Open it with:  open \"$APP\""
  exit 0
fi

VERSION="$(./.venv/bin/python -c 'import dscsigner; print(dscsigner.__version__)')"
ARCH="$(uname -m)"
DMG="dist/Kenni-DSC-Signer-$VERSION-$ARCH.dmg"
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "Kenni DSC Signer" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
rm -rf "$STAGE"

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
  codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$DMG"
  if [ -n "${NOTARY_PROFILE:-}" ]; then
    echo "Sending to Apple for notarization (this can take a few minutes)..."
    xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$DMG"
  else
    echo "NOTARY_PROFILE not set: the DMG is signed but NOT notarized."
  fi
else
  echo "CODESIGN_IDENTITY not set: the DMG is NOT signed or notarized."
fi

( cd dist && shasum -a 256 "$(basename "$DMG")" > "$(basename "$DMG").sha256" )
echo
echo "DMG:      $(pwd)/$DMG"
echo "Checksum: $(cat "$DMG.sha256")"
