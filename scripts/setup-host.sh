#!/usr/bin/env bash
# Turn a freshly installed Ubuntu LTS (26.04) or Debian stable (13) host,
# amd64 or arm64, into a lab host: Docker, containerlab, the containerlab API
# server, the containerlab web UI, Edgeshark (link capture) and the browser
# Wireshark image. Uses each project's official installer or documented
# command. Safe to re-run: finished steps are skipped.
#
#   sudo scripts/setup-host.sh [extra-user...]
#
# Run with sudo from the user who will use the lab: that user (and any extra
# users given) is added to the docker, clab_admins and clab_api groups.
set -euo pipefail

CLAB_VERSION=0.83.0       # containerlab (apt package version)
API_VERSION=v0.10.1       # clab-api-server release tag
WEB_VERSION=0.4.1         # ghcr.io/srl-labs/containerlab-web tag
WEB_IMAGE=ghcr.io/srl-labs/containerlab-web:$WEB_VERSION
WIRESHARK_IMAGE=ghcr.io/srl-labs/wireshark-vnc-docker:latest   # what the API server uses
EDGESHARK_COMPOSE=https://github.com/siemens/edgeshark/raw/main/deployments/wget/docker-compose.yaml

say() { printf '\n== %s\n' "$*"; }
die() { printf 'setup-host: %s\n' "$*" >&2; exit 1; }

# --- checks -----------------------------------------------------------------
[ "$(id -u)" = 0 ] || die "run with sudo: sudo $0"
LAB_USER="${SUDO_USER:-}"
[ -n "$LAB_USER" ] && [ "$LAB_USER" != root ] \
  || die "run with sudo from a normal user (the official installers need SUDO_USER)"
. /etc/os-release
case "${ID:-}" in ubuntu|debian) ;; *) die "Ubuntu or Debian only (found ${ID:-unknown})" ;; esac
case "$(dpkg --print-architecture)" in amd64|arm64) ;; *) die "amd64 or arm64 only" ;; esac
say "host: $PRETTY_NAME, $(dpkg --print-architecture), lab user: $LAB_USER"

# --- prerequisites ------------------------------------------------------------
say "prerequisites"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
# login: PAM 'login' service, used by the API server for web UI sign-in
apt-get install -y -q curl ca-certificates login openssl

# --- Docker + containerlab: containerlab's official quick setup ---------------
# https://containerlab.dev/install/#quick-setup . Its Docker step pins and
# downgrades Docker on every run, so it only runs when something is missing.
if ! command -v docker >/dev/null; then
  say "Docker + containerlab $CLAB_VERSION (quick setup: all)"
  curl -sL https://containerlab.dev/setup | CLAB_VERSION=$CLAB_VERSION bash -s all
elif ! command -v containerlab >/dev/null; then
  say "containerlab $CLAB_VERSION (quick setup: install-containerlab)"
  curl -sL https://containerlab.dev/setup | CLAB_VERSION=$CLAB_VERSION bash -s install-containerlab
else
  say "Docker and containerlab already installed"
fi
if [ "$(dpkg-query -W -f='${Version}' containerlab 2>/dev/null)" != "$CLAB_VERSION" ]; then
  say "pinning containerlab $CLAB_VERSION"
  apt-get install -y -q --allow-downgrades --allow-change-held-packages "containerlab=$CLAB_VERSION"
fi
apt-mark hold containerlab >/dev/null   # apt upgrade must not move it

# --- containerlab API server: official install.sh -----------------------------
# https://containerlab.dev/manual/api-server/ . Creates the groups, the env
# file with a generated JWT secret (kept on re-runs, never printed) and the
# systemd service.
if /usr/local/bin/clab-api-server -version 2>/dev/null | grep -q "version: $API_VERSION\$"; then
  say "API server $API_VERSION already installed"
else
  say "API server $API_VERSION"
  curl -fsSL https://raw.githubusercontent.com/srl-labs/clab-api-server/main/install.sh \
    | bash -s -- install --version "$API_VERSION" --start
fi
systemctl enable --now clab-api-server >/dev/null 2>&1 || true

# --- web UI: documented docker run (https://containerlab.app/install/web/) ----
if [ "$(docker inspect -f '{{.Config.Image}}' containerlab-app 2>/dev/null)" = "$WEB_IMAGE" ]; then
  say "web UI $WEB_VERSION already running"
  docker start containerlab-app >/dev/null
else
  say "web UI $WEB_VERSION"
  docker rm -f containerlab-app >/dev/null 2>&1 || true
  docker run -d --name containerlab-app --restart unless-stopped --network host "$WEB_IMAGE"
fi

# --- Edgeshark: official compose file (same as the web UI's Install button) ---
say "Edgeshark (link capture backend, port 5001)"
curl -sL "$EDGESHARK_COMPOSE" | DOCKER_DEFAULT_PLATFORM= docker compose -f - up -d

# --- browser Wireshark: pre-pull so the first capture does not wait ~1.2 GB ---
say "browser Wireshark image"
docker pull -q "$WIRESHARK_IMAGE"

# --- users ----------------------------------------------------------------------
say "groups docker, clab_admins, clab_api"
for u in "$LAB_USER" "$@"; do
  id "$u" >/dev/null 2>&1 || die "no such user: $u"
  usermod -aG docker,clab_admins,clab_api "$u"
  echo "  $u"
  if [ "$(passwd -S "$u" | awk '{print $2}')" != P ]; then
    echo "  WARNING: $u has no usable password; web UI sign-in uses it (set one with: sudo passwd $u)"
  fi
done

# --- done -------------------------------------------------------------------------
ip=$(hostname -I | awk '{print $1}')
cat <<EOF

Done. Log out and back in (or reboot) so the new groups apply, then deploy:
  scripts/start-lab.sh

Web pages (after deploy):
  containerlab web UI   https://$ip:3001   (sign in with your Linux user)
  Zabbix                http://$ip:8080    (Admin / zabbix)
  Looking glass         http://$ip:8081
  Uptime monitor        http://$ip:8082
  Edgeshark             http://$ip:5001

Link capture opens Wireshark in the browser. To use Wireshark on a Mac
instead, install it there (brew install --cask wireshark-app) and Siemens'
capture plugin:
  /bin/bash -c "\$(curl -fsSL https://github.com/siemens/cshargextcap/releases/latest/download/macos-install-handler.sh)"
EOF
