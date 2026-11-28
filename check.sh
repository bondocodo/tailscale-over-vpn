#!/bin/sh
# Tailscale inside a VPN — status check. No sudo needed, and nothing is
# sent to outside services: every check is local.
#   sh check.sh [host]      (default: TSVPN_HOST from config.env)
DIR="$(cd "$(dirname "$0")" && pwd)"
[ -f "$DIR/config.env" ] && . "$DIR/config.env"
HOST="${1:-${TSVPN_HOST:-}}"
ok()   { printf '  [ OK ] %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1"; }

# Trusted network (tsvpn trust): VPN off there is expected, not a failure.
NET=$(python3 -I "$DIR/app/tsvpn_status.py" network 2>/dev/null)
NET_NAME=$(printf '%s' "$NET" | python3 -Ic 'import json,sys; print(json.load(sys.stdin)["name"])' 2>/dev/null)
printf '%s' "$NET" | grep -q '"trusted": true' && TRUSTED=1 || TRUSTED=

echo "Network"
if [ -n "$TRUSTED" ]; then ok "on trusted network ${NET_NAME:-?} (VPN optional here)"
else printf '  [INFO] %s\n' "on untrusted network ${NET_NAME:-?}"; fi

VPN=$(python3 -I "$DIR/app/tsvpn_status.py" vpn 2>/dev/null)
VPN_NAME=$(printf '%s' "$VPN" | python3 -Ic 'import json,sys; print(json.load(sys.stdin)["name"])' 2>/dev/null)
VPN_TUNNELS=$(printf '%s' "$VPN" | python3 -Ic 'import json,sys; print(",".join(json.load(sys.stdin)["tunnels"]))' 2>/dev/null)
VPN_RAW=$(printf '%s' "$VPN" | python3 -Ic 'import json,sys; print(json.load(sys.stdin)["raw"])' 2>/dev/null)
printf '%s' "$VPN" | grep -q '"installed": true' && VPN_INSTALLED=1 || VPN_INSTALLED=
printf '%s' "$VPN" | grep -q '"connected": true' && VPN_UP=1 || VPN_UP=

echo "VPN${VPN_NAME:+ ($VPN_NAME)}"
[ -n "$VPN_RAW" ] && printf '%s\n' "$VPN_RAW" | grep -Ei 'connected|server|protocol|lock|switch' | sed 's/^/         /'
if [ -n "$VPN_UP" ]; then ok "VPN connected"
elif [ -z "$VPN_INSTALLED" ]; then bad "VPN app not installed or not in PATH"
elif [ -n "$TRUSTED" ]; then ok "VPN off (trusted network)"
else bad "VPN not connected"; fi
DEV=$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.*dev \([^ ]*\).*/\1/p')
THROUGH=
for t in $(printf '%s' "$VPN_TUNNELS" | tr ',' ' '); do
  [ "$DEV" = "$t" ] && THROUGH=1
done
if [ -n "$THROUGH" ]; then ok "internet traffic goes through the VPN ($DEV)"
elif [ -n "$TRUSTED" ]; then ok "internet traffic goes out directly (trusted network)"
else bad "internet traffic is NOT going through the VPN"; fi

echo "Services"
for s in tailscaled tailscale-over-vpn tailscale-vpn-guard; do
  [ "$(systemctl is-active $s.service)" = active ] && ok "$s running" || bad "$s not running"
done
ip rule | grep -q '^60:.*100.64.0.0/10 lookup 52' && ok "routing rule present" || bad "routing rule missing"

echo "Tailscale"
tailscale status >/dev/null 2>&1 && ok "Tailscale up" || bad "Tailscale down (run: tailscale up)"
if [ -z "$HOST" ]; then
  bad "no host set: copy config.example.env to config.env and set TSVPN_HOST, or pass a host name"
  exit 1
fi
IP=$(timeout 3 getent hosts "$HOST" | awk '{print $1; exit}')
[ -n "$IP" ] && ok "$HOST resolves to $IP" || { bad "$HOST does not resolve"; IP=$(tailscale ip -4 "$HOST" 2>/dev/null); }
if [ -n "$IP" ]; then
  ip route get "$IP" | grep -q 'dev tailscale0' && ok "$HOST routed via tailscale0" || bad "$HOST not routed via tailscale0"
  ping -c 2 -W 3 "$IP" >/dev/null 2>&1 && ok "$HOST answers ping" || bad "$HOST does not answer ping"
fi
