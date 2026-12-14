#!/usr/bin/env bash
# Consistent release backup. Give it an explicit Compose project and fresh output directory.
set -Eeuo pipefail
umask 077

if [[ $# != 3 || ! "$1" =~ ^adpp-(release-[a-z0-9-]+|phase6-accept)$ ]]; then
  echo "Usage: backup.sh adpp-release-INSTANCE COMPOSE_ENV NEW_BACKUP_DIRECTORY" >&2
  exit 2
fi
project="$1"
config="$(realpath "$2")"
target="$(realpath -m "$3")"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo"
dc=(docker compose --env-file "$config" -p "$project" -f compose.release.yml)
db_id=$("${dc[@]}" ps --status running -q db)
backend_id=$("${dc[@]}" ps -a -q backend)
redis_id=$("${dc[@]}" ps --status running -q redis)
test -n "$db_id" && test -n "$backend_id" && test -n "$redis_id"
mkdir -m 0700 "$target"

# Quiesce ingress and both writers. PostgreSQL stays online solely for the dump.
"${dc[@]}" stop --timeout 100 proxy backend worker
test -z "$("${dc[@]}" ps --status running -q proxy backend worker)"
"${dc[@]}" exec -T db sh -ec 'exec pg_dump -Fc --no-owner --no-acl -U "$POSTGRES_USER" "$POSTGRES_DB"' >"$target/postgres.dump"
"${dc[@]}" exec -T db sh -ec 'exec psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select version_num from alembic_version"' >"$target/alembic.txt"
docker cp "$backend_id:/data/documents/." - >"$target/documents.tar"
"${dc[@]}" exec -T redis redis-cli SAVE | grep -qx OK
"${dc[@]}" stop redis
docker cp "$redis_id:/data/." - >"$target/redis.tar"
{
  date -Is
  git rev-parse HEAD
  sha256sum uv.lock bun.lock
  "${dc[@]}" images --format json
} >"$target/versions.txt"
(
  cd "$target"
  sha256sum postgres.dump documents.tar redis.tar alembic.txt versions.txt >SHA256SUMS
  sha256sum -c SHA256SUMS
)
echo "Backup complete. Ingress, database writers and Redis remain stopped."
