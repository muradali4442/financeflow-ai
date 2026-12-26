#!/bin/sh
set -eu
case "${FLOW_COMPANY_ID:-}" in ''|*[!0-9]*) exit 2;; esac
root="$PWD/local/company-$FLOW_COMPANY_ID"
export FLOW_FEED=1
export no_proxy=localhost,127.0.0.1
if [ -f "$root/dex/tls.crt" ]; then
    export REQUESTS_CA_BUNDLE="$root/dex/tls.crt"
fi
exec gunicorn --bind 127.0.0.1:8443 --workers 1 --threads 6 --timeout 150 --certfile "$root/tls.crt" --keyfile "$root/tls.key" 'managed:create()'
