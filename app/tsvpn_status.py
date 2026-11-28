#!/usr/bin/env python3
"""Status checker for Tailscale inside a VPN (ExpressVPN, ProtonVPN, ...
see app/vpn_providers.py). Shared by the tray app and the Plasma widget.
No root needed.

  tsvpn_status.py                 print status as JSON
  tsvpn_status.py --host NAME     check a different Tailscale device
  tsvpn_status.py --demo LEVEL    made-up status (ok | warn | bad | trusted | ts-off)
                                  for screenshots
  tsvpn_status.py action ACTION   vpn-connect | vpn-disconnect | ts-up | ts-down | repair |
                                  trust | untrust (the current network)
  tsvpn_status.py network         current network and whether it is trusted
  tsvpn_status.py vpn             the selected VPN provider's state and raw status output
  tsvpn_status.py provider        the id of the selected VPN provider, e.g. expressvpn
  tsvpn_status.py ip --report     the same as text for the widget: {title, body, ok}
  tsvpn_status.py ip              public IP and location (asks ipinfo.io, falls back to ifconfig.co)

Per-user settings (notifications, auto-connect, trusted networks) are kept in
~/.config/tsvpn/settings.json, outside this folder.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "README.md")
sys.path.insert(0, HERE)
import vpn_providers  # noqa: E402


def load_config():
    """Read KEY=VALUE lines from config.env (kept out of git). Env vars win."""
    cfg = {}
    try:
        with open(os.path.join(ROOT, "config.env")) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip().strip('"\'')
    except OSError:
        pass
    cfg.update({k: v for k, v in os.environ.items() if k.startswith("TSVPN_")})
    return cfg


# One VPN app per run: TSVPN_PROVIDER in config.env picks it, "auto" (and
# an empty value) takes the first installed provider in vpn_providers.PROVIDERS.
CONFIG = load_config()
DEFAULT_HOST = CONFIG.get("TSVPN_HOST", "")
PROVIDER = vpn_providers.select(CONFIG.get("TSVPN_PROVIDER", "auto"))

# config.env is the shared settings file next to the code (kept out of git).
CONFIG_FILE = os.path.join(ROOT, "config.env")


def stored_provider_setting():
    """TSVPN_PROVIDER from config.env as written ('auto' when missing). Unlike
    load_config(), env vars don't count: this is what the provider menus show."""
    try:
        with open(CONFIG_FILE) as f:
            for line in f:
                line = line.strip()
                if line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "TSVPN_PROVIDER":
                    return v.strip().strip("\"'") or "auto"
    except OSError:
        pass
    return "auto"


def write_config_value(key, value):
    """Set KEY=value in config.env, keeping everything else (creates the file
    with a one-line comment if it doesn't exist)."""
    lines = []
    try:
        with open(CONFIG_FILE) as f:
            replaced = False
            for line in f:
                stripped = line.strip()
                if not replaced and not stripped.startswith("#") and \
                        stripped.split("=", 1)[0].strip() == key:
                    lines.append("%s=%s\n" % (key, value))
                    replaced = True
                else:
                    lines.append(line if line.endswith("\n") else line + "\n")
            if not replaced:
                lines.append("%s=%s\n" % (key, value))
    except OSError:
        lines = ["# Local settings (ignored by git). See config.example.env.\n",
                 "%s=%s\n" % (key, value)]
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write("".join(lines))
    os.replace(tmp, CONFIG_FILE)
SERVICES = ["tailscaled", "tailscale-over-vpn", "tailscale-vpn-guard"]
SETTINGS_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                             "tsvpn", "settings.json")
DEFAULT_SETTINGS = {
    "notifications": True,   # tray pop-ups when something changes
    "autoconnect": True,     # tray connects the VPN on untrusted networks
    "trusted": [],           # [{"mac": router (gateway) MAC address, "name": last seen network name}]
}
# NetworkManager connection types that are a real local network
NETWORK_TYPES = ("802-11-wireless", "802-3-ethernet")


def load_settings():
    st = dict(DEFAULT_SETTINGS, trusted=[])
    try:
        with open(SETTINGS_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict):
            st.update({k: d[k] for k in DEFAULT_SETTINGS if k in d})
    except (OSError, ValueError):
        pass
    if not isinstance(st["trusted"], list):
        st["trusted"] = []
    return st


def save_settings(st):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def set_setting(key, value):
    st = load_settings()
    st[key] = value
    save_settings(st)
    return st


def run(cmd, timeout=4):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return -1, ""


def route_dev(ip):
    _, out = run(["ip", "route", "get", ip], timeout=2)
    m = re.search(r"\bdev (\S+)", out)
    return m.group(1) if m else None


def gateway_mac(device):
    """MAC address of the router (default gateway) on DEVICE, or "" if unknown.
    This identifies the network: it stays the same when the Wi-Fi is renamed,
    and a hotspot that copies the name has its own."""
    _, gw = run(["nmcli", "-g", "IP4.GATEWAY,IP6.GATEWAY", "device", "show", device], timeout=3)
    gws = [g.strip() for g in gw.splitlines() if g.strip()]
    for g in gws:
        for attempt in (0, 1):
            _, out = run(["ip", "neigh", "show", g, "dev", device], timeout=2)
            m = re.search(r"lladdr ((?:[0-9a-f]{2}:){5}[0-9a-f]{2})", out, re.I)
            if m and "FAILED" not in out:
                return m.group(1).lower()
            if attempt == 0:   # not in the neighbour table yet: say hello once
                run(["ping", "-c", "1", "-W", "1", "-I", device, g], timeout=3)
    return ""


def active_networks():
    """Active Wi-Fi/Ethernet connections: [{uuid, name, type, device, mac}],
    where mac is the router's MAC address ("" if it can't be found)."""
    _, out = run(["nmcli", "-t", "-f", "UUID,TYPE,DEVICE,NAME", "connection", "show", "--active"])
    nets = []
    for line in out.splitlines():
        parts = re.split(r"(?<!\\):", line, maxsplit=3)
        if len(parts) == 4 and parts[1] in NETWORK_TYPES:
            nets.append({"uuid": parts[0], "type": parts[1], "device": parts[2],
                         "name": parts[3].replace("\\:", ":"), "mac": gateway_mac(parts[2])})
    return nets


def trusted_entries(settings):
    return [t for t in settings["trusted"] if isinstance(t, dict) and (t.get("mac") or t.get("uuid"))]


def refresh_trusted(settings, nets):
    """Keep the trusted list current: give entries from older versions (matched
    by NetworkManager UUID) the router MAC, and update names that changed.
    Saves only when something changed."""
    changed = False
    for t in trusted_entries(settings):
        for n in nets:
            if not n["mac"]:
                continue
            if not t.get("mac") and t.get("uuid") == n["uuid"]:
                t["mac"] = n["mac"]
                t.pop("uuid", None)
                changed = True
            if t.get("mac") == n["mac"] and t.get("name") != n["name"]:
                t["name"] = n["name"]
                changed = True
    if changed:
        try:
            save_settings(settings)
        except OSError:
            pass


def network_status(settings=None):
    """The current local network and whether it is trusted. A network is
    recognised by its router's MAC address, not its name. It counts as trusted
    only if every active Wi-Fi/Ethernet connection is on the list."""
    settings = settings or load_settings()
    nets = active_networks()
    refresh_trusted(settings, nets)
    trusted = {t["mac"] for t in trusted_entries(settings) if t.get("mac")}
    return {
        "name": " + ".join(n["name"] for n in nets) or "none",
        "ids": [n["mac"] or n["uuid"] for n in nets],
        "connected": bool(nets),
        "identified": bool(nets) and all(n["mac"] for n in nets),
        "trusted": bool(nets) and all(n["mac"] and n["mac"] in trusted for n in nets),
    }


def trust_current(on=True):
    """Add (or remove) the current network(s) to the trusted list."""
    st = load_settings()
    nets = active_networks()
    if not nets:
        return 1, "not connected to a Wi-Fi or Ethernet network"
    if on and not all(n["mac"] for n in nets):
        return 1, "can't identify this network: its router's MAC address wasn't found"
    macs = {n["mac"] for n in nets if n["mac"]}
    uuids = {n["uuid"] for n in nets}
    st["trusted"] = [t for t in trusted_entries(st) if t.get("mac") not in macs and t.get("uuid") not in uuids]
    if on:
        st["trusted"] += [{"mac": n["mac"], "name": n["name"]} for n in nets]
    save_settings(st)
    names = ", ".join(n["name"] for n in nets)
    return 0, ("Trusted: " if on else "No longer trusted: ") + names


def untrust_name(name):
    """Remove a trusted network by its name or router MAC."""
    st = load_settings()
    keep = [t for t in trusted_entries(st) if name.lower() not in (str(t.get("name")).lower(),
                                                                  str(t.get("mac")), str(t.get("uuid")))]
    if len(keep) == len(st["trusted"]):
        return 1, "no trusted network called " + name
    st["trusted"] = keep
    save_settings(st)
    return 0, "No longer trusted: " + name


def should_autoconnect(s, settings=None):
    """True when the VPN ought to be connected but isn't: auto-connect is on,
    the machine is on a network, and that network is not trusted."""
    settings = settings or load_settings()
    n, v = s["network"], s["vpn"]
    busy = v["state"] in ("Connecting", "Reconnecting", "Interrupted", "DisconnectingToReconnect")
    return bool(settings["autoconnect"] and v["installed"] and n["connected"] and not n["trusted"]
                and not v["connected"] and not busy)


def vpn_status():
    """The selected provider's state, plus what the app and scripts need to
    know about it (name, tunnel interfaces, lock-row label, connect commands)."""
    v = PROVIDER["status"]()
    v["id"] = PROVIDER["id"]
    v["name"] = PROVIDER["name"]
    v["tunnels"] = tuple(PROVIDER["tunnels"])
    v["lock_label"] = PROVIDER["lock_label"]
    return v


def vpn_summary():
    """vpn_status() plus the raw status output of the app's own CLI (used by
    check.sh, which shows it under the VPN section)."""
    v = vpn_status()
    _, v["raw"] = run([PROVIDER["cli"], "status"])
    return v


def tailscale_status(host):
    code, out = run(["tailscale", "status", "--json"])
    t = {"state": "Stopped", "online": False, "self_ip": "", "health": []}
    h = {"name": host or "host", "found": False, "ip": "", "online": False, "path": "", "os": ""}
    try:
        d = json.loads(out) if out else {}
    except ValueError:
        d = {}
    if d:
        t["state"] = d.get("BackendState", "Unknown")
        me = d.get("Self") or {}
        t["online"] = bool(me.get("Online"))
        t["self_ip"] = (me.get("TailscaleIPs") or [""])[0]
        t["health"] = d.get("Health") or []
        for p in (d.get("Peer") or {}).values():
            names = {p.get("HostName", "").lower(), p.get("DNSName", "").split(".")[0].lower()}
            if not host or host.lower() in names:
                h["found"] = True
                h["name"] = p.get("DNSName", "").split(".")[0] or p.get("HostName", host)
                h["ip"] = (p.get("TailscaleIPs") or [""])[0]
                h["online"] = bool(p.get("Online"))
                h["os"] = p.get("OS", "")
                if p.get("CurAddr"):
                    h["path"] = "direct"
                elif p.get("Relay"):
                    h["path"] = "relay (" + p["Relay"] + ")"
                break
    return t, h


def ping(ip):
    code, out = run(["ping", "-c", "1", "-W", "1", ip], timeout=3)
    m = re.search(r"time=([\d.]+)", out)
    return code == 0, (float(m.group(1)) if m else None)


def collect(host=DEFAULT_HOST):
    s = {"time": int(time.time()), "docs": DOCS}
    s["vpn"] = vpn_status()
    s["network"] = network_status()
    s["web_route"] = route_dev("1.1.1.1") or "none"
    s["web_protected"] = s["web_route"] in s["vpn"]["tunnels"]
    s["tailscale"], s["host"] = tailscale_status(host)
    h = s["host"]
    h["route_dev"] = route_dev(h["ip"]) if h["ip"] else None
    h["reachable"], h["rtt_ms"] = ping(h["ip"]) if h["ip"] and s["tailscale"]["state"] == "Running" else (False, None)
    code, _ = run(["getent", "hosts", h["name"]], timeout=2) if h["found"] else (1, "")
    h["dns"] = code == 0
    _, out = run(["systemctl", "is-active"] + [x + ".service" for x in SERVICES])
    states = out.splitlines()
    s["services"] = {name: (states[i] if i < len(states) else "unknown") for i, name in enumerate(SERVICES)}
    _, rules = run(["ip", "rule"], timeout=2)
    s["routing_rule"] = bool(re.search(r"^60:.*100\.64\.0\.0/10 lookup 52", rules, re.M))
    return evaluate(s, host)


def evaluate(s, host=""):
    """Add level, problems and summary to raw check results."""
    h = s["host"]
    # Colour rules:
    #   bad  (red)    risk of leakage: web traffic is not going through the VPN
    #   warn (yellow) no leak, but something is not working (Tailscale, host, helpers)
    #   ok   (green)  everything checks out
    #   off  (grey)   switched off on purpose, so not a problem
    # On a trusted network, web traffic outside the VPN is expected, so it is
    # never red there; a VPN that says connected but leaks is still yellow.
    # Tailscale you turned off yourself is grey too: its host checks are not
    # meaningful then, the badge stays green and the summary notes it is off.
    problems = []
    v, t = s["vpn"], s["tailscale"]
    n = s.setdefault("network", {"name": "unknown", "ids": [], "connected": False,
                                     "identified": False, "trusted": False})
    trusted = n["trusted"]
    ts_off = t["state"] == "Stopped"
    leak = not s["web_protected"]
    transitional = v["state"] in ("Interrupted", "Reconnecting", "Connecting", "DisconnectingToReconnect")
    if v["connected"] and leak:
        problems.append("VPN says connected but web traffic is not going through it")
    elif transitional:
        if not leak:
            note = "; internet is blocked until it reconnects"
        else:
            note = "" if trusted else ": web traffic may be exposed"
        problems.append("VPN is " + v["state"].lower() + note)
    elif not v["connected"] and not trusted:
        problems.append("VPN is off: web traffic is visible to this network")
    if ts_off:
        pass    # Tailscale is off on purpose: its checks show grey, see rows()
    elif t["state"] != "Running":
        problems.append("Tailscale is " + t["state"].lower())
    elif not h["found"]:
        problems.append((host or "No device") + " not found in your tailnet")
    elif not h["reachable"]:
        problems.append(h["name"] + " is not answering" + ("" if h["online"] else " (Tailscale shows it offline)"))
    elif not h["dns"]:
        problems.append(h["name"] + " name does not resolve; use " + h["ip"])
    if not ts_off and h["ip"] and h["route_dev"] and h["route_dev"] != "tailscale0":
        problems.append("traffic to " + h["name"] + " goes via " + h["route_dev"] + ", not Tailscale (routing rule)")
    for name, st in s["services"].items():
        if st != "active":
            problems.append(name + " service is " + st)
    if not s["routing_rule"]:
        problems.append("Tailscale routing rule is missing")
    level = "bad" if leak and not trusted else ("warn" if problems else "ok")
    s["level"] = level
    s["problems"] = problems

    lead = "Trusted network" if trusted and not v["connected"] else "Protected"
    if level == "ok":
        s["summary"] = (lead + " · Tailscale is off" if ts_off
                        else lead + " · " + h["name"] + " reachable")
    else:
        first = problems[0][0].upper() + problems[0][1:]
        s["summary"] = (lead + " · " + problems[0]) if (level == "warn" and (v["connected"] or trusted)) else first
    s["rows"] = rows(s)
    return s


def demo(level="ok"):
    """Made-up status for screenshots and testing. Contains no real data.
    The VPN side shows the selected provider's demo values."""
    s = {
        "time": int(time.time()), "docs": DOCS,
        "vpn": {"installed": True, "state": "Connected", "region": PROVIDER["demo_region"],
                "protocol": PROVIDER["demo_protocol"], "networklock": PROVIDER["demo_lock"],
                "connected": True, "id": PROVIDER["id"], "name": PROVIDER["name"],
                "tunnels": tuple(PROVIDER["tunnels"]), "lock_label": PROVIDER["lock_label"]},
        "web_route": PROVIDER["tunnels"][0], "web_protected": True,
        "tailscale": {"state": "Running", "online": True, "self_ip": "100.64.0.2", "health": []},
        "host": {"name": "home-pc", "found": True, "ip": "100.64.0.10", "online": True, "path": "direct",
                 "os": "windows", "route_dev": "tailscale0", "reachable": True, "rtt_ms": 42.0, "dns": True},
        "services": {name: "active" for name in SERVICES},
        "routing_rule": True,
        "network": {"name": "Cafe Wi-Fi", "ids": ["demo"], "connected": True,
                    "identified": True, "trusted": False},
    }
    if level == "trusted":
        s["vpn"].update(state="Disconnected", connected=False, region="")
        s["web_route"], s["web_protected"] = "wlan0", False
        s["network"].update(name="Home Wi-Fi", trusted=True)
    elif level == "warn":
        s["host"].update(reachable=False, rtt_ms=None)
    elif level == "bad":
        s["vpn"].update(state="Disconnected", connected=False, region="")
        s["web_route"], s["web_protected"] = "wlan0", False
    elif level == "ts-off":
        # Trusted network, VPN off, Tailscale switched off on purpose
        s["vpn"].update(state="Disconnected", connected=False, region="")
        s["web_route"], s["web_protected"] = "wlan0", False
        s["network"].update(name="Home Wi-Fi", trusted=True)
        s["tailscale"].update(state="Stopped", online=False, self_ip="")
        s["host"].update(reachable=False, rtt_ms=None, dns=False, route_dev=None)
    return evaluate(s, "home-pc")


def rows(s):
    """(level, label, value) rows shared by the CLI, tray menu and window."""
    v, t, h = s["vpn"], s["tailscale"], s["host"]
    n = s.get("network") or {"name": "unknown", "connected": False, "trusted": False}
    rows = []
    rows.append(("ok" if n["trusted"] else "off", "Network",
                 (n["name"] + (" · trusted" if n["trusted"] else " · untrusted" if n.get("identified", True)
                               else " · untrusted (router not identified)")) if n["connected"] else "none"))
    if v["connected"]:
        rows.append(("ok", v["name"], "Connected · %s" % v["region"]))
    elif s["level"] == "bad":
        rows.append(("bad", v["name"], v["state"]))
    elif n["trusted"] and v["state"] in ("Disconnected", "Unknown", "Stopped"):
        rows.append(("off", v["name"], "Off (trusted network)"))
    else:
        rows.append(("warn", v["name"], v["state"]))
    rows.append(("ok" if v["networklock"] else "off", v["lock_label"], v["networklock"] or "unknown"))
    if s["web_protected"]:
        rows.append(("ok", "Web traffic", "through VPN"))
    elif n["trusted"]:
        rows.append(("ok", "Web traffic", "direct (%s, trusted network)" % s["web_route"]))
    else:
        rows.append(("bad", "Web traffic", "visible to this network (%s)" % s["web_route"]))
    ts_off = t["state"] == "Stopped"
    if t["state"] == "Running":
        rows.append(("ok", "Tailscale", t["state"] + (" · " + t["self_ip"] if t["self_ip"] else "")))
    else:
        rows.append(("off" if ts_off else "warn", "Tailscale", "Off" if ts_off else t["state"]))
    if ts_off:
        # Nothing tailnet-side can be checked while Tailscale is off
        rows.append(("off", h["name"], "not reachable · Tailscale is off"))
        rows.append(("off", "Name lookup", "not working · Tailscale is off"))
    else:
        if h["reachable"]:
            hv = "%s · %.0f ms · %s" % (h["ip"], h["rtt_ms"] or 0, h["path"] or "connected")
            rows.append(("ok", h["name"], hv))
        elif h["found"]:
            rows.append(("warn", h["name"], "not answering" + ("" if h["online"] else " · offline")))
        else:
            rows.append(("warn", h["name"], "not found"))
        rows.append(("ok" if h["dns"] else "warn", "Name lookup", "working" if h["dns"] else "not working"))
    bad_services = [n for n, st in s["services"].items() if st != "active"]
    rows.append(("ok" if not bad_services and s["routing_rule"] else "warn", "Helper services",
                 "running" if not bad_services and s["routing_rule"] else "needs repair"))
    return rows


# Asked only when you press "Show my IP and location": the one check that
# contacts an outside service. They see your public (VPN) IP, nothing else.
IP_SERVICES = [
    ("ipinfo.io", "https://ipinfo.io/json",
     lambda d: (d.get("ip"), d.get("city"), d.get("region"), d.get("country"), d.get("org"))),
    ("ifconfig.co", "https://ifconfig.co/json",
     lambda d: (d.get("ip"), d.get("city"), d.get("region_name"), d.get("country"), d.get("asn_org"))),
]


def public_ip(timeout=6):
    """Your public IP as the internet sees it: {ip, city, region, country, org,
    location, source} or {error}. Through the VPN this is the VPN server's IP."""
    errors = []
    for name, url, parse in IP_SERVICES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "tsvpn-status", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                ip, city, region, country, org = parse(json.loads(r.read().decode()))
            if not ip:
                raise ValueError("no IP in answer")
            place = ", ".join(x for x in (city, region, country) if x)
            return {"ip": ip, "city": city or "", "region": region or "", "country": country or "",
                    "org": org or "", "location": place or "unknown", "source": name}
        except Exception as e:  # network down, blocked, bad JSON: try the next one
            errors.append("%s: %s" % (name, e))
    return {"error": "could not look up your IP (" + "; ".join(errors) + ")"}


def ip_report(s=None):
    """(title, body) text for the IP check, with how the traffic is leaving."""
    info = public_ip()
    s = s or collect()
    if "error" in info:
        return "IP lookup failed", info["error"]
    v, n = s["vpn"], s.get("network") or {}
    if s["web_protected"]:
        how = "Through %s" % v.get("name", "the VPN") + (" (%s)" % v["region"] if v["region"] else "")
    elif n.get("trusted"):
        how = "Direct, trusted network (%s)" % n.get("name", "")
    else:
        how = "NOT through the VPN: this is your real IP"
    lines = ["IP: " + info["ip"], "Location: " + info["location"]]
    if info["org"]:
        lines.append("Provider: " + info["org"])
    lines += [how, "Looked up with " + info["source"]]
    return info["ip"] + " · " + info["location"], "\n".join(lines)


ACTIONS = {
    "vpn-connect": list(PROVIDER["connect"]),
    "vpn-disconnect": list(PROVIDER["disconnect"]),
    "ts-up": ["tailscale", "up"],
    "ts-down": ["tailscale", "down"],
    "repair": ["pkexec", "systemctl", "restart", "tailscale-over-vpn.service", "tailscale-vpn-guard.service"],
}


def apply_provider(name):
    """Change the provider this process reads and drives, without touching
    config.env (the tray uses it to follow switches made elsewhere)."""
    global PROVIDER
    PROVIDER = vpn_providers.select(name)
    ACTIONS["vpn-connect"] = list(PROVIDER["connect"])
    ACTIONS["vpn-disconnect"] = list(PROVIDER["disconnect"])
    return PROVIDER


def set_provider(name="auto"):
    """Switch the VPN app: writes TSVPN_PROVIDER to config.env and applies it
    here (the widget and CLI commands pick the file up on their next run).
    Returns the resolved provider dict, or None for an unknown name."""
    name = (name or "auto").strip().lower()
    if name != "auto" and name not in vpn_providers.PROVIDERS:
        return None
    write_config_value("TSVPN_PROVIDER", name)
    return apply_provider(name)


def provider_choices():
    """Known providers as (id, name), for menus and the CLI."""
    return [(p["id"], p["name"]) for p in vpn_providers.PROVIDERS.values()]


def do_action(name):
    if name in ("trust", "untrust"):
        return trust_current(name == "trust")
    if name not in ACTIONS:
        return 2, "unknown action " + name
    return run(ACTIONS[name], timeout=120)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["action"] and len(args) == 2:
        code, out = do_action(args[1])
        print(json.dumps({"action": args[1], "code": code, "output": out}))
        sys.exit(0 if code == 0 else 1)
    if args[:1] == ["network"]:
        print(json.dumps(network_status()))
        sys.exit(0)
    if args[:1] == ["provider"]:
        print(PROVIDER["id"])
        sys.exit(0)
    if args[:1] == ["vpn"]:
        print(json.dumps(vpn_summary()))
        sys.exit(0)
    if args[:2] == ["ip", "--report"]:
        title, body = ip_report()
        print(json.dumps({"title": title, "body": body, "ok": title != "IP lookup failed"}))
        sys.exit(0)
    if args[:1] == ["ip"]:
        info = public_ip()
        print(json.dumps(info))
        sys.exit(1 if "error" in info else 0)
    if args[:1] == ["--demo"]:
        print(json.dumps(demo(args[1] if len(args) > 1 else "ok")))
        sys.exit(0)
    host = DEFAULT_HOST
    if args[:1] == ["--host"] and len(args) == 2:
        host = args[1]
    print(json.dumps(collect(host)))
