#!/bin/sh
set -eu
CDPATH= cd -P "$(dirname "$0")"

if [ "${1-}" = --word-count ]; then
    set -- examples/word_count.py
else
    set -- hub.py --open "$@"
fi

if [ -d runtime ]; then
    python=./runtime/bin/python3
    if [ ! -x "$python" ]; then
        echo "Cannot run the bundled Python. Extract the full archive for this computer with tar -xzf." >&2
        exit 1
    fi
    # Standalone Python may have been built with a different OpenSSL directory.
    if [ -z "${SSL_CERT_FILE+x}" ]; then
        for ca in /etc/ssl/cert.pem /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt; do
            if [ -r "$ca" ]; then export SSL_CERT_FILE="$ca"; break; fi
        done
    fi
    set -- -E -s "$@"
else
    python=python3
    if ! command -v "$python" >/dev/null; then
        echo "The source package needs Python 3.10+. Download the Botzip package for your OS to run without installing Python." >&2
        exit 1
    fi
fi
exec "$python" -B -X utf8 "$@"
