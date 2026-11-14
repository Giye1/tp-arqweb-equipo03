#!/bin/sh
set -eu
umask 077
password=$(cat /run/secrets/export_redis_password)
case "$password" in
  ''|*[!0-9a-fA-F]*) echo 'Secreto Redis con formato inesperado.' >&2; exit 1 ;;
esac
mkdir -p /tmp/redis
cat > /tmp/redis/redis.conf <<EOF
bind 0.0.0.0
port 6379
protected-mode yes
requirepass $password
dir /data
appendonly yes
appendfsync always
maxmemory 64mb
maxmemory-policy noeviction
save ""
EOF
unset password
exec redis-server /tmp/redis/redis.conf
