#!/bin/sh
set -eu
set +x
umask 077
grep -Fxq '{"node":"cna-node1","source":"192.168.145.129","ports":[8084]}' /media-filter.json || {
  echo 'Falta filtro privado de S4 en VM-2.' >&2; exit 1;
}
root_user=$(cat /run/secrets/minio_root_user)
root_password=$(cat /run/secrets/minio_root_password)
access=$(cat /run/secrets/media_s3_access_key)
password=$(cat /run/secrets/media_s3_secret_key)
mc alias set cna http://minio:9000 "$root_user" "$root_password" >/dev/null 2>&1
unset root_user root_password
printf 'Paso: bucket privado media.\n'
mc mb --ignore-existing cna/media >/dev/null 2>&1
mc anonymous set none cna/media >/dev/null 2>&1
cat > /tmp/media-policy.json <<'JSON'
{"Version":"2012-10-17","Statement":[
{"Effect":"Allow","Action":["s3:GetBucketLocation","s3:ListBucket"],"Resource":["arn:aws:s3:::media"]},
{"Effect":"Allow","Action":["s3:GetObject","s3:PutObject"],"Resource":["arn:aws:s3:::media/*"]}]}
JSON
printf 'Paso: cuenta y politica limitada de S4.\n'
mc admin user add cna "$access" "$password" >/dev/null 2>&1
mc admin policy create cna cna-media-only /tmp/media-policy.json >/dev/null 2>&1
mc admin policy attach cna cna-media-only --user "$access" >/dev/null 2>&1
unset access password
printf 'PASS: bucket media privado y cuenta S4 limitada a su bucket.\n'
