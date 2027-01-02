#!/usr/bin/env bash
# Restore exactly the reviewed Shanghai image set. No migration or volume operations.
set -euo pipefail
root=/opt/adpp-cn
base=(docker compose --project-directory "$root" -p adpp-release-cn --env-file "$root/.env" -f "$root/compose.yml" -f "$root/compose.override.yml")
check_only=false
if [[ ${1:-} == --check ]]; then
  check_only=true
else
  backup=$(realpath -e "${1:?Pass the pre-deploy backup path or --check}")
  [[ $backup == /data/adpp-v1-backup/* ]]
  (cd "$backup" && sha256sum --strict -c SHA256SUMS)
  for file in .env compose.yml compose.override.yml; do
    cmp -s "$root/$file" "$backup/$file"
  done
fi
"${base[@]}" config --quiet
for pair in backend:badcase-p0 worker:worker embedding:embedding proxy:web-notes-v4; do
  service=${pair%:*}
  image=adpp-cn:${pair#*:}
  test "$("${base[@]}" config --images "$service" | grep -Fx "$image")" = "$image"
  id=$(docker image inspect -f '{{.Id}}' "$image")
  if [[ $check_only == false ]]; then
    grep -Fxq "$service $image $id" "$backup/images.txt"
  fi
  echo "$service $image $id"
done
if [[ $check_only == true ]]; then exit 0; fi
"${base[@]}" up -d --pull never --no-build --force-recreate --no-deps --wait --wait-timeout 180 embedding
"${base[@]}" up -d --pull never --no-build --force-recreate --no-deps --wait --wait-timeout 180 backend worker
"${base[@]}" up -d --pull never --no-build --force-recreate --no-deps --wait --wait-timeout 90 proxy
"${base[@]}" ps
curl -fsS --max-time 10 http://127.0.0.1:8018/api/v1/utils/health-check/
