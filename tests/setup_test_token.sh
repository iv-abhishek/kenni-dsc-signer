#!/bin/bash
# Creates a throwaway SOFTWARE token (SoftHSM2) with a self-made test
# certificate, for running the tests without real hardware.
# Needs: softhsm2, opensc (pkcs11-tool), openssl.
#   Ubuntu/Debian: sudo apt-get install softhsm2 opensc
#   macOS:         brew install softhsm opensc
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)/.token"
rm -rf "$DIR"; mkdir -p "$DIR/tokens"

LIB="${SOFTHSM_LIB:-}"
for c in /usr/lib/softhsm/libsofthsm2.so /opt/homebrew/lib/softhsm/libsofthsm2.so /usr/local/lib/softhsm/libsofthsm2.so; do
  if [ -z "$LIB" ] && [ -f "$c" ]; then LIB="$c"; fi
done
[ -n "$LIB" ] || { echo "libsofthsm2 not found; set SOFTHSM_LIB"; exit 1; }

cat > "$DIR/softhsm2.conf" <<CONF
directories.tokendir = $DIR/tokens
objectstore.backend = file
log.level = ERROR
CONF
export SOFTHSM2_CONF="$DIR/softhsm2.conf"
PIN=123456

softhsm2-util --init-token --free --label "TESTTOKEN" --pin $PIN --so-pin 12345678 >/dev/null
cd "$DIR"
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 3650 \
  -subj "/C=IN/O=Test CA Org/CN=DSC Signer Test CA" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out user.key 2>/dev/null
openssl req -new -key user.key -out user.csr -subj "/C=IN/O=Personal/CN=TEST SIGNER ONE" 2>/dev/null
printf "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,nonRepudiation\n" > ext.cnf
openssl x509 -req -in user.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out user.pem -days 730 -extfile ext.cnf 2>/dev/null
openssl x509 -in user.pem -outform DER -out user.der
openssl x509 -in ca.pem -outform DER -out ca.der
openssl pkcs8 -topk8 -nocrypt -in user.key -out user.p8
softhsm2-util --import user.p8 --token TESTTOKEN --label signkey --id A1B2 --pin $PIN >/dev/null
pkcs11-tool --module "$LIB" --login --pin $PIN --write-object user.der --type cert --id A1B2 --label signkey >/dev/null 2>&1
pkcs11-tool --module "$LIB" --login --pin $PIN --write-object ca.der --type cert --id CA01 --label testca >/dev/null 2>&1
rm -f ca.key user.key user.p8 user.csr

echo "Test token ready. Now run:"
echo "  SOFTHSM2_CONF=$DIR/softhsm2.conf DSCSIGNER_EXTRA_DRIVERS=$LIB python3 tests/test_end_to_end.py"
