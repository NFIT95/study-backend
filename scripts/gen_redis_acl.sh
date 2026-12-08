#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${1:-.env}"
ACL_FILE="${2:-confs/users.acl}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Error: '$ENV_FILE' not found." >&2
  exit 1
fi

set -a
source "$ENV_FILE"
set +a

required_vars=(
  REDIS_HEALTHCHECK_PASSWORD
  REDIS_CACHE_PASSWORD
  REDIS_RATE_LIMIT_PASSWORD
  REDIS_ADMIN_PASSWORD
)

for var in "${required_vars[@]}"; do
  if [[ -z "${!var:-}" ]]; then
    echo "Error: $var is not set in $ENV_FILE." >&2
    exit 1
  fi
done

hash_password() {
  printf '%s' "$1" | openssl dgst -sha256 | awk '{print $NF}'
}

HEALTHCHECK_HASH="$(hash_password "$REDIS_HEALTHCHECK_PASSWORD")"
CACHE_HASH="$(hash_password "$REDIS_CACHE_PASSWORD")"
RATE_LIMIT_HASH="$(hash_password "$REDIS_RATE_LIMIT_PASSWORD")"
ADMIN_HASH="$(hash_password "$REDIS_ADMIN_PASSWORD")"

mkdir -p "$(dirname "$ACL_FILE")"

cat > "$ACL_FILE" <<EOF
user default off
user healthcheck on #${HEALTHCHECK_HASH} resetkeys resetchannels -@all +ping
user cache_client on #${CACHE_HASH} resetkeys ~auth:study_backend:* ~non_auth:study_backend:* resetchannels -@all +get +set +setex +psetex +del +unlink +expire +pexpire +ttl +pttl +exists +select +ping +scan
user rate_limiter on #${RATE_LIMIT_HASH} resetkeys ~LIMITS:LIMITER/study_backend:ratelimiter/* ~LIMITER/study_backend:ratelimiter/* ~study_backend:ratelimiter:* resetchannels -@all +get +set +incr +incrby +decr +del +expire +pexpire +ttl +pttl +exists +zadd +zcard +zrange +zremrangebyscore +eval +evalsha +script|load +script|exists +select +ping
# local account not for api server
user admin on #${ADMIN_HASH} ~* &* +@all
EOF

chmod 644 "$ACL_FILE"

echo "==> Generated $ACL_FILE successfully."