#!/bin/sh
# ---------------------------------------------------------------------------
# Read-only check of the ring server. Changes nothing, prints no secret values.
# Run on the server as root:      sh /opt/ring/server_audit.sh
# Paste the output to whoever is helping (it contains no keys or passwords).
# ---------------------------------------------------------------------------
APP=/opt/ring
hr() { printf '\n== %s\n' "$*"; }

hr "repository vs GitHub"
if cd "$APP" 2>/dev/null; then
  echo "running commit : $(git log -1 --format='%h  %ad  %s' --date=iso)"
  if GIT_SSH_COMMAND="ssh -i /root/.ssh/ring_deploy -o IdentitiesOnly=yes -o BatchMode=yes" git fetch -q origin 2>/dev/null; then
    echo "github main    : $(git log -1 --format='%h  %ad  %s' --date=iso origin/main)"
    echo "behind/ahead   : $(git rev-list --left-right --count HEAD...origin/main | awk '{print $2" behind, "$1" ahead"}')"
  else
    echo "github main    : could not fetch (check the deploy key)"
  fi
  echo "remote         : $(git remote get-url origin)"
  echo "-- files edited on the server or not in git (exports/ left out):"
  git status --porcelain | grep -v '^?? exports/$' || echo "   none"
else
  echo "no $APP"
fi

hr "secrets file /etc/ring.env (names only)"
[ -f /etc/ring.env ] && sed -E 's/=.*/=<set>/' /etc/ring.env || echo "missing"

hr "interpreters"
ls -l /usr/local/bin/ring-python 2>&1
/usr/local/bin/ring-python -c 'import sys; print("server python:", sys.implementation.name, sys.version.split()[0])' 2>&1
python3 -c 'import sys, numpy; print("python3:", sys.version.split()[0], "numpy", numpy.__version__)' 2>&1

hr "services and timer"
for u in ring ring-tunnel rockfield; do printf '%-22s %s / %s\n' "$u" "$(systemctl is-active $u 2>&1)" "$(systemctl is-enabled $u 2>&1)"; done
if grep -q 'command="/usr/local/bin/ring-update".*ring-github-action$' /root/.ssh/authorized_keys 2>/dev/null; then
  echo "deploy on push        : GitHub Action key installed (runs ring-update only)"
else
  echo "deploy on push        : GitHub Action key MISSING (run: bash $APP/setup.sh)"
fi
[ -f /etc/systemd/system/ring-autoupdate.timer ] && echo "old minute timer      : still installed (setup.sh removes it)"
echo "-- unit files:"; ls -1 /etc/systemd/system | grep -iE 'ring|cloudflared' || echo "   none"
echo "-- other cloudflared config:"; ls /etc/cloudflared 2>/dev/null || echo "   none (quick tunnel only)"
echo "-- helper commands:"; ls -1 /usr/local/bin | grep '^ring-' || echo "   none"

echo "rockfield proxy upstream: $(curl -fs -m 2 http://127.0.0.1:8020/health || echo unreachable)"

hr "public address"
command -v ring-url >/dev/null && ring-url || echo "ring-url missing"

hr "ssh keys (key material hidden)"
echo "-- may log in as root (/root/.ssh/authorized_keys):"
if [ -f /root/.ssh/authorized_keys ]; then
  sed -E 's/((ssh|ecdsa|sk)-[A-Za-z0-9@.-]+) [A-Za-z0-9+\/=]+/\1 <key>/' /root/.ssh/authorized_keys
else
  echo "   none"
fi
echo "-- deploy key (server -> GitHub):"
[ -f /root/.ssh/ring_deploy.pub ] && ssh-keygen -lf /root/.ssh/ring_deploy.pub || echo "   missing"

hr "exports (only copies of past STLs)"
if [ -d "$APP/exports" ]; then
  du -sh "$APP/exports"; echo "files: $(find "$APP/exports" -type f | wc -l)"
  ls -1t "$APP/exports" | head -5
fi

hr "anything else related outside the repo"
echo "-- cron:"; crontab -l 2>/dev/null || echo "   none"
echo "-- /root (top level):"; ls -A /root
echo "-- /opt:"; ls -A /opt

hr "system"
. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME"
echo "cpu: $(nproc)   $(free -m | awk '/Mem:/{print "ram MB: "$2" total, "$7" available"}')"
swapon --show --noheadings 2>/dev/null | awk '{print "swap: "$1" "$3}'
df -h / | awk 'NR==2{print "disk: "$3" used of "$2}'
ufw status 2>/dev/null | head -4

hr "last server log lines"
journalctl -u ring -n 15 --no-pager -o cat 2>/dev/null
