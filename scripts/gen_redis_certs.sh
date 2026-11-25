#!/usr/bin/env bash
set -euo pipefail

CERT_DIR="${1:-certs}"
DAYS="${DAYS:-365}"

mkdir -p "$CERT_DIR"

cleanup() {
  rm -f \
    "$CERT_DIR/ca.cnf" \
    "$CERT_DIR/redis.csr" \
    "$CERT_DIR/client.csr" \
    "$CERT_DIR/ca.srl" \
    "$CERT_DIR/server.ext" \
    "$CERT_DIR/client.ext"
}
trap cleanup EXIT

echo "==> Generating RFC 5280-compliant local Certificate Authority (CA)..."
openssl genrsa -out "$CERT_DIR/ca.key" 4096

cat > "$CERT_DIR/ca.cnf" <<EOF
[req]
distinguished_name = dn
x509_extensions = v3_ca
prompt = no

[dn]
CN = StudyBackend-Local-CA

[v3_ca]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always, issuer
EOF

openssl req -x509 -new -nodes -sha256 \
  -key "$CERT_DIR/ca.key" \
  -days "$DAYS" \
  -config "$CERT_DIR/ca.cnf" \
  -out "$CERT_DIR/ca.crt"

echo "==> Generating Redis server certificate..."
openssl genrsa -out "$CERT_DIR/redis.key" 2048
openssl req -new \
  -key "$CERT_DIR/redis.key" \
  -subj "/CN=redis" \
  -out "$CERT_DIR/redis.csr"

cat > "$CERT_DIR/server.ext" <<EOF
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
subjectAltName = DNS:redis, DNS:localhost, IP:127.0.0.1
EOF

openssl x509 -req \
  -in "$CERT_DIR/redis.csr" \
  -CA "$CERT_DIR/ca.crt" \
  -CAkey "$CERT_DIR/ca.key" \
  -CAcreateserial \
  -out "$CERT_DIR/redis.crt" \
  -days "$DAYS" \
  -sha256 \
  -extfile "$CERT_DIR/server.ext"

echo "==> Generating FastAPI client certificate..."
openssl genrsa -out "$CERT_DIR/client.key" 2048
openssl req -new \
  -key "$CERT_DIR/client.key" \
  -subj "/CN=study_backend_api" \
  -out "$CERT_DIR/client.csr"

cat > "$CERT_DIR/client.ext" <<EOF
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = clientAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid, issuer
EOF

openssl x509 -req \
  -in "$CERT_DIR/client.csr" \
  -CA "$CERT_DIR/ca.crt" \
  -CAkey "$CERT_DIR/ca.key" \
  -CAcreateserial \
  -out "$CERT_DIR/client.crt" \
  -days "$DAYS" \
  -sha256 \
  -extfile "$CERT_DIR/client.ext"

echo "==> Setting file permissions..."
chmod 600 "$CERT_DIR/ca.key"
chmod 644 \
  "$CERT_DIR/ca.crt" \
  "$CERT_DIR/redis.crt" \
  "$CERT_DIR/redis.key" \
  "$CERT_DIR/client.crt" \
  "$CERT_DIR/client.key"

echo "==> Done. Generated certificates in '$CERT_DIR/':"
ls -la "$CERT_DIR"