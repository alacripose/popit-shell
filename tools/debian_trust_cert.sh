#!/bin/sh
# Trust the Popit phone certificate on the Debian machine, and say what refused it if it will not.
#
# The LAN views are HTTPS only, so a browser on that machine shows a security warning for every
# archive view until this certificate is a trusted root there and a trusted peer in the Firefox
# profile the archive window opens. Both stores are needed: curl and wget read /etc/ssl, and
# Firefox reads only its own NSS database.
#
#   sh debian_trust_cert.sh <pem> <profile-dir> [user] [nickname]
#
# Exit 0 prints `imported` and the store listing that holds the certificate. Any refusal prints
# the command and the line it answered and exits 1, so a caller records a name, not a warning page.
set -eu

PEM=${1:?the certificate path on this machine}
PROFILE=${2:?the Firefox profile directory}
USER_NAME=${3:-alacrity}
NICK=${4:-Popit phone}
CA_DIR=/usr/local/share/ca-certificates
CA_FILE=$CA_DIR/popit-phone.crt

[ -r "$PEM" ] || { echo "refused=unreadable-cert $PEM"; exit 1; }
[ -d "$PROFILE" ] || { echo "refused=profile-absent $PROFILE"; exit 1; }

install -m 644 "$PEM" "$CA_FILE"
# curl, wget and openssl read this store. Its output is the evidence the root was added.
if ! update-ca-certificates >/tmp/popit-ca.log 2>&1; then
    echo "refused=update-ca-certificates"; tail -3 /tmp/popit-ca.log; exit 1
fi
grep -c . /tmp/popit-ca.log >/dev/null 2>&1 || true

# Firefox keeps its own store. `P` marks this exact certificate a trusted peer, which is what a
# self-signed server certificate is; `C` alone is for a certificate that issues others.
if ! runuser -u "$USER_NAME" -- certutil -D -n "$NICK" -d "sql:$PROFILE" >/dev/null 2>&1; then
    : # no earlier copy, nothing to delete
fi
if ! runuser -u "$USER_NAME" -- certutil -A -n "$NICK" -t "P,," -i "$CA_FILE" \
        -d "sql:$PROFILE" >/tmp/popit-certutil.log 2>&1; then
    echo "refused=certutil-add sql:$PROFILE"
    cat /tmp/popit-certutil.log
    exit 1
fi

if ! runuser -u "$USER_NAME" -- certutil -L -d "sql:$PROFILE" | grep -q "$NICK"; then
    echo "refused=certutil-listing sql:$PROFILE"
    exit 1
fi

echo "imported $NICK"
runuser -u "$USER_NAME" -- certutil -L -d "sql:$PROFILE" | grep "$NICK"
