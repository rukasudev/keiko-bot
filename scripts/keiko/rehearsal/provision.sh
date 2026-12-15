#!/usr/bin/env bash
# Docker CE as on the VPS, then the rehearsal's Mongo replica set and Redis; safe to run again.
. "$(dirname "$0")/lib.sh"
require_root

grep -q 'arm64.nosve' /proc/cmdline || [ "$(uname -m)" != aarch64 ] \
  || fail "the kernel still advertises SVE (OpenSSL dies with SIGILL): create the VM with vm.sh create"

mkdir -p "$TOOLS" "$SRC" "$IN" "$EVIDENCE" /opt/keiko/logs
chmod 700 "$IN"

if ! command -v docker >/dev/null 2>&1; then
  dnf -y -q install dnf-plugins-core
  dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
  if [ -n "${DOCKER_CE_VERSION:-}" ]; then
    dnf -y -q install "docker-ce-$DOCKER_CE_VERSION" "docker-ce-cli-$DOCKER_CE_VERSION" \
      containerd.io docker-buildx-plugin
  else
    dnf -y -q install docker-ce docker-ce-cli containerd.io docker-buildx-plugin
  fi
fi
systemctl enable --now docker >/dev/null

docker network inspect "$NETWORK" >/dev/null 2>&1 || docker network create "$NETWORK" >/dev/null

# Kept small: together about what the VPS's runner, Prometheus and nginx hold.
if ! docker container inspect "$MONGO_NAME" >/dev/null 2>&1; then
  docker run -d --name "$MONGO_NAME" --network "$NETWORK" --restart unless-stopped \
    --memory 768m --ulimit nofile=64000:64000 -v rehearsal-mongo-data:/data/db \
    "$MONGO_IMAGE" --replSet rs0 --bind_ip_all --wiredTigerCacheSizeGB 0.25 >/dev/null
fi
for _ in $(seq 60); do
  docker exec "$MONGO_NAME" mongosh --quiet --eval 'db.hello().ok' >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$MONGO_NAME" mongosh --quiet --eval '
  try { rs.status() } catch (error) {
    rs.initiate({_id: "rs0", members: [{_id: 0, host: "rehearsal-mongo:27017"}]}) }' >/dev/null
primary=false
for _ in $(seq 60); do
  primary=$(docker exec "$MONGO_NAME" mongosh --quiet --eval 'db.hello().isWritablePrimary')
  [ "$primary" = "true" ] && break
  sleep 1
done
[ "$primary" = "true" ] || fail "Mongo did not become a writable primary"

if ! docker container inspect "$REDIS_NAME" >/dev/null 2>&1; then
  docker run -d --name "$REDIS_NAME" --network "$NETWORK" --restart unless-stopped \
    --memory 128m -v rehearsal-redis-data:/data "$REDIS_IMAGE" >/dev/null
fi
for _ in $(seq 30); do
  [ "$(docker exec "$REDIS_NAME" redis-cli ping 2>/dev/null)" = "PONG" ] && break
  sleep 1
done

out=$(evidence_file provision)
{
  say "machine: $(cat /etc/almalinux-release), $(uname -m), $(nproc) vCPU, kernel $(uname -r), $(grep -o 'arm64.nosve arm64.nosme' /proc/cmdline || echo 'SVE on')"
  say "memory: $(free -m | awk '/^Mem:/ {print $2 " MiB total, " $7 " MiB available"}')"
  say "disk: $(df -h / | awk 'NR==2 {print $2 " total, " $4 " free"}')"
  say "docker: $(docker version --format 'server {{.Server.Version}}, client {{.Client.Version}}')"
  say "buildx: $(docker buildx version)"
  say "mongo: $MONGO_IMAGE $(docker exec "$MONGO_NAME" mongosh --quiet --eval 'db.version() + ", " + rs.status().members[0].stateStr')"
  say "redis: $REDIS_IMAGE $(docker exec "$REDIS_NAME" redis-cli ping)"
  say "python3 yaml: $(python3 -c 'import yaml; print(yaml.__version__)')"
} | tee "$out"
say "ok provision ($out)"
