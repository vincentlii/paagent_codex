#!/usr/bin/env bash
set -euo pipefail

APP_DIR=/opt/pa-agent
POLICY_DIR=/etc/pa-agent-egress
ENV_PYTHON=/opt/miniconda3/envs/pa-agent/bin/python

if [ "$(id -u)" -ne 0 ]; then
  printf '%s\n' "Run this installer as root." >&2
  exit 2
fi
if [ "$#" -gt 1 ]; then
  printf '%s\n' "Usage: install_codex_egress.sh [exact-domain-file]" >&2
  exit 2
fi
for service in pa-agent-codex-worker.service pa-agent-codex-proxy.service; do
  if systemctl is-active --quiet "$service"; then
    printf '%s\n' "Pause and finish analysis deliveries before updating egress: $service is active." >&2
    exit 2
  fi
done
for executable in "$ENV_PYTHON" /usr/sbin/nft /usr/sbin/squid; do
  if [ ! -x "$executable" ]; then
    printf '%s\n' "Required egress executable is unavailable: $executable" >&2
    exit 2
  fi
done
command -v openssl >/dev/null
version=$(/usr/sbin/squid -v 2>/dev/null)
case "$version" in
  *"Version 5."*|*"Version 6."*|*"Version 7."*) ;;
  *) printf '%s\n' "This egress policy requires Squid 5, 6 or 7." >&2; exit 2 ;;
esac
case "$version" in
  *--with-openssl*) ;;
  *) printf '%s\n' "Squid must be built with OpenSSL for TLS ClientHello inspection." >&2; exit 2 ;;
esac
id pa-agent-codex >/dev/null

domains=$APP_DIR/deploy/egress/allowed-domains.txt
if [ -f "$POLICY_DIR/allowed-domains.txt" ]; then
  domains=$POLICY_DIR/allowed-domains.txt
fi
if [ "$#" -eq 1 ]; then
  domains=$1
fi
"$ENV_PYTHON" -m pa_agent.operations.codex_egress --domains "$domains"

stage=$(mktemp -d /etc/.pa-agent-egress.XXXXXX)
targets=(
  "$POLICY_DIR/allowed-domains.txt" "$POLICY_DIR/codex.nft" "$POLICY_DIR/squid.conf"
  "$POLICY_DIR/proxy.env" "$POLICY_DIR/peek-cert.pem" "$POLICY_DIR/peek-key.pem"
  /etc/systemd/system/pa-agent-codex-egress.service
  /etc/systemd/system/pa-agent-codex-proxy.service
  /etc/systemd/system/pa-agent-codex-worker.service.d/egress.conf
)
committing=0
cleanup() {
  result=$?
  trap - EXIT
  restore_failed=0
  if [ "$result" -ne 0 ] && [ "$committing" -eq 1 ]; then
    for index in "${!targets[@]}"; do
      target=${targets[$index]}
      if [ -f "$stage/backup-$index" ]; then
        cp -p -- "$stage/backup-$index" "$target" || restore_failed=1
      else
        rm -f -- "$target" || restore_failed=1
      fi
    done
    systemctl daemon-reload || restore_failed=1
  fi
  if [ "$restore_failed" -eq 0 ]; then
    case "$stage" in /etc/.pa-agent-egress.*) rm -rf -- "$stage" ;; esac
  else
    printf '%s\n' "Egress restore needs administrator review; backups retained at $stage." >&2
  fi
  exit "$result"
}
trap cleanup EXIT
for index in "${!targets[@]}"; do
  target=${targets[$index]}
  if [ -L "$target" ] || { [ -e "$target" ] && [ ! -f "$target" ]; }; then
    printf '%s\n' "Egress destination must be a regular file: $target" >&2
    exit 2
  fi
  if [ -f "$target" ]; then
    cp -p -- "$target" "$stage/backup-$index"
  fi
done
install -m 0644 "$domains" "$stage/allowed-domains.txt"
"$ENV_PYTHON" -m pa_agent.operations.codex_egress --domains "$stage/allowed-domains.txt"
install -m 0644 "$APP_DIR/deploy/egress/codex.nft" "$stage/codex.nft"
if ! getent group pa-agent-egress >/dev/null 2>&1; then
  groupadd --system pa-agent-egress
fi
if ! id pa-agent-egress >/dev/null 2>&1; then
  useradd --system --gid pa-agent-egress --home-dir /nonexistent --shell /usr/sbin/nologin pa-agent-egress
fi
if [ -f "$POLICY_DIR/peek-cert.pem" ] && [ -f "$POLICY_DIR/peek-key.pem" ]; then
  install -m 0644 "$POLICY_DIR/peek-cert.pem" "$stage/peek-cert.pem"
  install -m 0600 "$POLICY_DIR/peek-key.pem" "$stage/peek-key.pem"
elif [ -e "$POLICY_DIR/peek-cert.pem" ] || [ -e "$POLICY_DIR/peek-key.pem" ]; then
  printf '%s\n' "Egress TLS context pair is incomplete; restore it before installing." >&2
  exit 2
else
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj /CN=pa-agent-egress.local \
    -addext basicConstraints=critical,CA:FALSE -addext keyUsage=critical,digitalSignature,keyEncipherment \
    -keyout "$stage/peek-key.pem" -out "$stage/peek-cert.pem" 2>/dev/null
fi
chgrp pa-agent-egress "$stage" "$stage/peek-key.pem"
chmod 0750 "$stage"
chmod 0640 "$stage/peek-key.pem"
openssl x509 -in "$stage/peek-cert.pem" -checkend 0 -noout >/dev/null
cert_public=$(openssl x509 -in "$stage/peek-cert.pem" -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256)
key_public=$(openssl pkey -in "$stage/peek-key.pem" -pubout -outform DER | openssl dgst -sha256)
if [ "$cert_public" != "$key_public" ]; then
  printf '%s\n' "Egress TLS context certificate and key do not match." >&2
  exit 2
fi
# Validate a private copy before replacing the installed policy.
sed "s|/etc/pa-agent-egress/|$stage/|g" \
  "$APP_DIR/deploy/egress/squid.conf" > "$stage/squid.check.conf"
/usr/sbin/squid -k parse -f "$stage/squid.check.conf"
/usr/sbin/nft --check -f "$stage/codex.nft"

committing=1
install -d -o root -g root -m 0755 "$POLICY_DIR"
for name in allowed-domains.txt codex.nft; do
  install -o root -g root -m 0644 "$stage/$name" "$POLICY_DIR/$name"
done
install -o root -g root -m 0644 "$APP_DIR/deploy/egress/squid.conf" "$POLICY_DIR/squid.conf"
install -o root -g root -m 0644 "$APP_DIR/deploy/egress/proxy.env" "$POLICY_DIR/proxy.env"
install -o root -g root -m 0644 "$stage/peek-cert.pem" "$POLICY_DIR/peek-cert.pem"
install -o root -g pa-agent-egress -m 0640 "$stage/peek-key.pem" "$POLICY_DIR/peek-key.pem"
for unit in pa-agent-codex-egress.service pa-agent-codex-proxy.service; do
  install -o root -g root -m 0644 "$APP_DIR/deploy/systemd/$unit" "/etc/systemd/system/$unit"
done
install -d -o root -g root -m 0755 /etc/systemd/system/pa-agent-codex-worker.service.d
install -o root -g root -m 0644 "$APP_DIR/deploy/systemd/pa-agent-codex-egress.conf" \
  /etc/systemd/system/pa-agent-codex-worker.service.d/egress.conf
systemctl daemon-reload
committing=0
printf '%s\n' "Egress assets installed. Perform isolated Linux acceptance before enabling the v1 Worker."
