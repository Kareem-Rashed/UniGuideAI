#!/usr/bin/env bash
# Dev-only mutual-TLS material for Tool dispatch <-> mail-mcp (C-13, T-10; open question 1).
# Writes into ./certs (git-ignored), one folder per consumer so each container mounts only its own key:
#   certs/ca/ca.key                      never mounted
#   certs/mail-mcp/  ca.pem mail-mcp.pem mail-mcp.key            -> mail-mcp container
#   certs/dispatch/  ca.pem tool-dispatch.pem tool-dispatch.key  -> backend container
# Dev CA only. Never reuse outside this repo. Re-run with FORCE=1 to regenerate.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=certs
if [ -f "$OUT/dispatch/ca.pem" ] && [ "${FORCE:-0}" != "1" ]; then
  echo "certs/ already exists; FORCE=1 to regenerate" >&2
  exit 0
fi
rm -rf "$OUT"; mkdir -p "$OUT"; umask 077
export MSYS_NO_PATHCONV=1   # Git Bash on Windows would mangle the -subj paths

openssl ecparam -name prime256v1 -genkey -noout -out "$OUT/ca.key"
openssl req -x509 -new -key "$OUT/ca.key" -sha256 -days 365 -subj "/CN=uniguide-dev-ca" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -out "$OUT/ca.pem"

issue() {  # name, SAN list, extended key usage
  local name=$1 san=$2 eku=$3
  openssl ecparam -name prime256v1 -genkey -noout -out "$OUT/$name.key"
  openssl req -new -key "$OUT/$name.key" -subj "/CN=$name" -out "$OUT/$name.csr"
  printf 'basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=%s\nsubjectAltName=%s\n' \
    "$eku" "$san" > "$OUT/$name.ext"
  openssl x509 -req -in "$OUT/$name.csr" -CA "$OUT/ca.pem" -CAkey "$OUT/ca.key" -CAcreateserial \
    -sha256 -days 90 -extfile "$OUT/$name.ext" -out "$OUT/$name.pem"
  rm -f "$OUT/$name.csr" "$OUT/$name.ext"
}
issue mail-mcp "DNS:mail-mcp,DNS:localhost" serverAuth
issue tool-dispatch "DNS:tool-dispatch" clientAuth

rm -f "$OUT/ca.srl"
mkdir -p "$OUT/ca" "$OUT/mail-mcp" "$OUT/dispatch"
mv "$OUT/ca.key" "$OUT/ca/"
cp "$OUT/ca.pem" "$OUT/mail-mcp/"; mv "$OUT/mail-mcp.pem" "$OUT/mail-mcp.key" "$OUT/mail-mcp/"
mv "$OUT/ca.pem" "$OUT/dispatch/"; mv "$OUT/tool-dispatch.pem" "$OUT/tool-dispatch.key" "$OUT/dispatch/"
# The containers run as UID 10001 and read these through a read-only bind mount.
chmod 755 "$OUT" "$OUT/mail-mcp" "$OUT/dispatch"; chmod 644 "$OUT"/mail-mcp/* "$OUT"/dispatch/*
chmod 700 "$OUT/ca"; chmod 600 "$OUT/ca/ca.key"
echo "wrote $OUT/{mail-mcp,dispatch}/ (ca/ca.key stays local, never mounted)"
