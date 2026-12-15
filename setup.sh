#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Ring site: one-time server setup.
# Ubuntu 24.04 / 26.04 (Vultr, DigitalOcean...) or Raspberry Pi OS 64-bit.
# Run as root from the cloned repo:   bash /opt/ring/setup.sh
# Safe to run again (it skips what is already done).
#
# What it does
#   1. 2 GB swap file (backup memory, so a 1 GB server never runs out)
#   2. a "ring" user that runs the server (not root)
#   3. PyPy for this CPU (falls back to the system Python if that fails)
#   4. a secret STL export key in /etc/ring.env
#   5. services: ring (the server) and ring-tunnel (free Cloudflare quick
#      tunnel -> https://<random>.trycloudflare.com); both start on boot
#      and restart if they crash
#   6. firewall: only SSH comes in (the tunnel only goes out)
#   7. helper commands: ring-url, ring-update, ring-logs
#   8. deploy on push: the GitHub Action (.github/workflows/deploy.yml) logs in
#      with the key in deploy/github_action.pub, which may ONLY run
#      ring-update (nothing else, no shell). Every push goes live in seconds.
#   9. numpy for regular Python (python3), used by designs that need it
#      (desert_ring.py runs in a helper process; Rock stays on PyPy)
# ---------------------------------------------------------------------------
set -euo pipefail

APP=/opt/ring
PYPY_DIR=/opt/pypy
PYPY_VERSIONS="3.12-v8.0.1 3.11-v8.0.1"      # tried in order (pypy.org/download.html)
ENV_FILE=/etc/ring.env

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
[ -f "$APP/server.py" ] || { echo "expected the repo in $APP (server.py not found)"; exit 1; }

case "$(uname -m)" in
  x86_64)  PYPY_ARCH=linux64; DEB_ARCH=amd64 ;;
  aarch64) PYPY_ARCH=aarch64; DEB_ARCH=arm64 ;;
  *) echo "unsupported CPU: $(uname -m)"; exit 1 ;;
esac

say "Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl ca-certificates bzip2 git ufw python3 python3-numpy python3-venv >/dev/null
python3 -c 'import numpy; print("numpy", numpy.__version__, "for", __import__("sys").executable)'

say "Swap"
if [ "$(swapon --show --noheadings | wc -l)" -eq 0 ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "2 GB swap added"
else
  echo "swap already present"
fi

say "User"
id ring >/dev/null 2>&1 || useradd --system --home-dir "$APP" --shell /usr/sbin/nologin ring
mkdir -p "$APP/exports"
chown -R ring:ring "$APP/exports"

say "PyPy"
PY=""
if [ -x "$PYPY_DIR/bin/pypy3" ] && "$PYPY_DIR/bin/pypy3" -c 'import sys' 2>/dev/null; then
  PY="$PYPY_DIR/bin/pypy3"; echo "already installed"
else
  for v in $PYPY_VERSIONS; do
    for ext in tar.gz tar.bz2; do
      url="https://downloads.python.org/pypy/pypy$v-$PYPY_ARCH.$ext"
      echo "trying $url"
      if curl -fsSL "$url" -o /tmp/pypy.archive; then
        rm -rf "$PYPY_DIR" && mkdir -p "$PYPY_DIR"
        tar -xf /tmp/pypy.archive -C "$PYPY_DIR" --strip-components=1 && rm -f /tmp/pypy.archive
        if "$PYPY_DIR/bin/pypy3" -c 'import sys'; then PY="$PYPY_DIR/bin/pypy3"; break 2; fi
      fi
    done
  done
fi
if [ -z "$PY" ]; then
  echo "PyPy download failed; trying the distro package"
  apt-get install -y -qq pypy3 >/dev/null 2>&1 && PY="$(command -v pypy3)" || true
fi
if [ -z "$PY" ]; then
  PY="$(command -v python3)"
  echo "WARNING: using $PY (CPython). It works, just 3-5x slower than PyPy."
fi
ln -sf "$PY" /usr/local/bin/ring-python
echo "interpreter: $PY ($(ring-python -c 'import sys; print(sys.implementation.name, sys.version.split()[0])'))"

say "Export key"
if [ ! -f "$ENV_FILE" ]; then
  KEY="$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')"
  printf 'EXPORT_KEY=%s\nPORT=8000\n' "$KEY" > "$ENV_FILE"
  chmod 640 "$ENV_FILE"; chown root:ring "$ENV_FILE"
fi
KEY="$(sed -n 's/^EXPORT_KEY=//p' "$ENV_FILE")"

say "Python packages for the numpy helpers"
# Desert and Rock Field run on regular python3 (never PyPy). Extra packages from
# requirements.txt (e.g. manifold3d) go into a venv that also sees the apt numpy,
# because Ubuntu blocks pip on the system Python. A failure here is a warning:
# the site keeps running on plain python3.
VENV=/opt/ring-venv
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv --system-site-packages "$VENV" || echo "WARNING: could not create $VENV"
fi
if [ -x "$VENV/bin/pip" ] && "$VENV/bin/pip" install -q --disable-pip-version-check -r "$APP/requirements.txt" \
   && "$VENV/bin/python" -c 'import numpy'; then
  "$VENV/bin/pip" list --disable-pip-version-check 2>/dev/null | grep -iE '^(numpy|manifold3d|scipy) ' || true
  grep -q '^DESIGN_PYTHON=' "$ENV_FILE" || echo "DESIGN_PYTHON=$VENV/bin/python" >> "$ENV_FILE"
  echo "helpers use: $(sed -n 's/^DESIGN_PYTHON=//p' "$ENV_FILE")"
else
  echo "WARNING: installing requirements.txt failed; helpers stay on $(sed -n 's/^DESIGN_PYTHON=//p' "$ENV_FILE" | grep . || echo python3)"
fi

say "Ring server service"
cat > /etc/systemd/system/ring.service <<EOF
[Unit]
Description=Ring server
After=network-online.target
Wants=network-online.target

[Service]
User=ring
WorkingDirectory=$APP
EnvironmentFile=$ENV_FILE
ExecStart=/usr/local/bin/ring-python -u server.py
Restart=always
RestartSec=2
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$APP/exports

[Install]
WantedBy=multi-user.target
EOF

say "Cloudflare tunnel"
if ! command -v cloudflared >/dev/null; then
  curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$DEB_ARCH.deb" -o /tmp/cloudflared.deb
  dpkg -i /tmp/cloudflared.deb >/dev/null && rm -f /tmp/cloudflared.deb
fi
cloudflared --version | head -1
# free quick tunnel: random https address, changes when this service restarts.
# For your own domain later: create a tunnel in the Cloudflare dashboard, run
# its "cloudflared service install <token>" command here, then
#   systemctl disable --now ring-tunnel
cat > /etc/systemd/system/ring-tunnel.service <<EOF
[Unit]
Description=Cloudflare quick tunnel for the ring site
After=network-online.target ring.service
Wants=network-online.target

[Service]
DynamicUser=true
ExecStart=/usr/bin/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# a second quick tunnel with its own address that opens the slides deck (server.py sees
# Host: slides.ring and sends / to /slides/deck.html). Same server, same port.
cat > /etc/systemd/system/ring-slides-tunnel.service <<EOF
[Unit]
Description=Cloudflare quick tunnel for the slides deck
After=network-online.target ring.service
Wants=network-online.target

[Service]
DynamicUser=true
ExecStart=/usr/bin/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8000 --http-host-header slides.ring
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# a third quick tunnel that opens the full business plan slideshow (Host: plan.ring,
# server.py sends / to /slides/business_plan.html). Same server, same port.
cat > /etc/systemd/system/ring-plan-tunnel.service <<EOF
[Unit]
Description=Cloudflare quick tunnel for the business plan slideshow
After=network-online.target ring.service
Wants=network-online.target

[Service]
DynamicUser=true
ExecStart=/usr/bin/cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8000 --http-host-header plan.ring
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

say "Helper commands"
cat > /usr/local/bin/ring-url <<'EOF'
#!/bin/sh
# prints the current public address of the site; "ring-url slides" / "ring-url plan" print the others
# (only the tunnel's current run, so an old address is never shown)
UNIT=ring-tunnel; [ "${1:-}" = slides ] && UNIT=ring-slides-tunnel; [ "${1:-}" = plan ] && UNIT=ring-plan-tunnel
ID="$(systemctl show -p InvocationID --value "$UNIT" 2>/dev/null)"
[ -n "$ID" ] || exit 0
journalctl --no-pager -o cat _SYSTEMD_INVOCATION_ID="$ID" 2>/dev/null \
  | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | grep -v '^https://api\.' | tail -1
EOF
cat > /usr/local/bin/ring-update <<'EOF'
#!/bin/sh
# pull the latest files from GitHub and restart the server, whatever changed
# (HTML included). Run by the GitHub Action on every push; also fine by hand.
# Its output ends up in the public Action log: never print secrets here.
set -e
exec 9>/run/ring-update.lock
flock 9                                    # one update at a time; a second push waits its turn
cd /opt/ring
OLD="$(git rev-parse HEAD)"
GIT_SSH_COMMAND="ssh -i /root/.ssh/ring_deploy -o IdentitiesOnly=yes -o BatchMode=yes" git pull --ff-only -q
NEW="$(git rev-parse HEAD)"
if [ "$OLD" = "$NEW" ]; then
  echo "already up to date ($(git log -1 --format='%h %s'))"
  exit 0
fi
echo "changed:"; git diff --name-only "$OLD" "$NEW" | sed 's/^/  /'
if git diff --name-only "$OLD" "$NEW" | grep -qxE 'setup\.sh|deploy/github_action\.pub'; then
  echo "setup changed: re-running setup.sh"
  RING_FROM_UPDATE=1 exec bash /opt/ring/setup.sh
fi
systemctl restart ring
for i in $(seq 1 60); do curl -fs -m 1 http://127.0.0.1:8000/health >/dev/null && break; sleep 1; done
curl -fs -m 2 http://127.0.0.1:8000/health >/dev/null || { echo "server did not come back:"; journalctl -u ring -n 30 --no-pager -o cat; exit 1; }
echo "server restarted; now running $(git log -1 --format='%h %s')"
EOF
cat > /usr/local/bin/ring-logs <<'EOF'
#!/bin/sh
# live server log (Ctrl+C to leave)
journalctl -u ring -f -n 30 -o cat
EOF
chmod 755 /usr/local/bin/ring-url /usr/local/bin/ring-update /usr/local/bin/ring-logs

say "Deploy on push"
# the old every-minute timer is replaced by the GitHub Action
if [ -f /etc/systemd/system/ring-autoupdate.timer ]; then
  systemctl disable --now ring-autoupdate.timer >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/ring-autoupdate.timer /etc/systemd/system/ring-autoupdate.service /usr/local/bin/ring-autoupdate
  echo "removed the old every-minute timer"
fi
# the Action's key may only run ring-update: no shell, no forwarding
mkdir -p /root/.ssh && chmod 700 /root/.ssh
touch /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys
sed -i '/ring-github-action$/d' /root/.ssh/authorized_keys
if [ -f "$APP/deploy/github_action.pub" ]; then
  printf 'restrict,command="/usr/local/bin/ring-update" %s\n' "$(cat "$APP/deploy/github_action.pub")" >> /root/.ssh/authorized_keys
  echo "GitHub Action key installed (it can only run ring-update)"
fi

say "Firewall"
ufw allow OpenSSH >/dev/null
ufw --force enable >/dev/null
echo "incoming: SSH only"

say "Starting"
systemctl daemon-reload
systemctl enable --now ring.service >/dev/null 2>&1
systemctl restart ring.service
for i in $(seq 1 60); do curl -fs -m 1 http://127.0.0.1:8000/health >/dev/null && break; sleep 1; done
curl -fs -m 2 http://127.0.0.1:8000/health >/dev/null || { echo "server did not start:"; journalctl -u ring -n 30 --no-pager -o cat; exit 1; }
echo "server is up"
journalctl -u ring -n 20 --no-pager -o cat | grep -E "design|Ring server" || true
systemctl enable --now ring-tunnel.service ring-slides-tunnel.service ring-plan-tunnel.service >/dev/null 2>&1
URL=""; SURL=""; PURL=""
for i in $(seq 1 45); do URL="$(ring-url)"; SURL="$(ring-url slides)"; PURL="$(ring-url plan)"; [ -n "$URL" ] && [ -n "$SURL" ] && [ -n "$PURL" ] && break; sleep 1; done

say "Done"
if [ -n "${RING_FROM_UPDATE:-}" ]; then
  # run by ring-update from the GitHub Action: its log is public, so no studio key here
  echo "Your site:        ${URL:-starting, run ring-url in a minute}"
  echo "Slides:           ${SURL:-starting, run ring-url slides in a minute}"
  echo "Business plan:    ${PURL:-starting, run ring-url plan in a minute}"
  exit 0
fi
if [ -n "$URL" ]; then
  echo "Your site:        $URL"
  echo "Slides:           ${SURL:-starting, run ring-url slides in a minute}"
  echo "Business plan:    ${PURL:-starting, run ring-url plan in a minute}"
  echo "Studio (STL):     $URL/?studio=$KEY"
else
  echo "The tunnel is still starting. Run  ring-url  in a minute to see the address."
  echo "Studio (STL):     <address>/?studio=$KEY"
fi
echo
echo "Keep the studio link private. Useful commands:"
echo "  ring-url      show the public address (it changes if the server reboots)"
echo "  ring-url slides   the slides deck's own address"
echo "  ring-url plan     the business plan slideshow's own address"
echo "  (every push to GitHub main goes live by itself through the GitHub Action)"
echo "  ring-update   pull new files from GitHub right now"
echo "  ring-logs     watch the server log"
echo "  cd $APP && ring-python bench.py     speed test"
