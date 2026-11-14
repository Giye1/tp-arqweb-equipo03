#!/bin/sh
set -eu
if [ -n "${MINIO_ROOT_USER_FILE:-}" ]; then
  MINIO_ROOT_USER=$(cat "$MINIO_ROOT_USER_FILE")
  export MINIO_ROOT_USER
fi
if [ -n "${MINIO_ROOT_PASSWORD_FILE:-}" ]; then
  MINIO_ROOT_PASSWORD=$(cat "$MINIO_ROOT_PASSWORD_FILE")
  export MINIO_ROOT_PASSWORD
fi
case "$CNA_MINIO_COMPONENT" in
  minio|mc) exec "/usr/local/bin/$CNA_MINIO_COMPONENT" "$@" ;;
  *) echo 'Componente MinIO no valido.' >&2; exit 1 ;;
esac
