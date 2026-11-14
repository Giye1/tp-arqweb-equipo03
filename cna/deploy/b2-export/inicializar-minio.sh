#!/bin/sh
set -eu
set +x
umask 077
grep -Fxq '{"node":"cna-node1","source":"192.168.145.129","ports":[8083,9000,9001]}' /export-filter.json || {
  echo 'Falta preparar el filtro privado de S3 en VM-2.' >&2; exit 1;
}
root_user=$(cat /run/secrets/minio_root_user)
root_password=$(cat /run/secrets/minio_root_password)
access=$(cat /run/secrets/export_s3_access_key)
password=$(cat /run/secrets/export_s3_secret_key)
# mc no imprime credenciales: todo su stdout/stderr permanece privado.
mc alias set cna http://minio:9000 "$root_user" "$root_password" >/dev/null 2>&1 || {
  echo 'No fue posible inicializar la conexion administrativa MinIO.' >&2; exit 1;
}
unset root_user root_password
printf 'Paso: bucket privado exports.\n'
mc mb --ignore-existing cna/exports >/dev/null 2>&1
mc anonymous set none cna/exports >/dev/null 2>&1
cat > /tmp/export-policy.json <<'JSON'
{"Version":"2012-10-17","Statement":[
{"Effect":"Allow","Action":["s3:GetBucketLocation","s3:ListBucket"],"Resource":["arn:aws:s3:::exports"]},
{"Effect":"Allow","Action":["s3:GetObject","s3:PutObject"],"Resource":["arn:aws:s3:::exports/*"]}]}
JSON
printf 'Paso: cuenta y politica limitada de S3.\n'
mc admin user add cna "$access" "$password" >/dev/null 2>&1
mc admin policy create cna cna-export-only /tmp/export-policy.json >/dev/null 2>&1
mc admin policy attach cna cna-export-only --user "$access" >/dev/null 2>&1
unset access password
printf 'PASS: bucket exports privado y cuenta de S3 limitada a ese bucket.\n'
