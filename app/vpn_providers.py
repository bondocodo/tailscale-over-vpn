#!/usr/bin/env python3
"""VPN provider adapters for the tsvpn status app.

tsvpn_status.py works with one VPN app at a time; this file describes each
one it supports. To support another VPN app, add an entry to PROVIDERS with:

  id          what TSVPN_PROVIDER takes to force this provider
  name        shown in status rows and notifications (e.g. "ProtonVPN")
  installed   callable: True when the app's command exists on this machine
  tunnels     tunnel interface names; web traffic counts as protected when
              its route goes out through any of them (e.g. "tun0")
  status()    reads the app's state, as a dict with keys
              installed, state, region, protocol, networklock, connected.
              state is free text shown as it is; region is the server or
              location ("" when unknown); networklock is the app's
              kill-switch / Network Lock setting ("" when unknown)
  lock_label  label for the lock row (ExpressVPN: Network Lock)
  cli         the app's command name (its status command is cli + "status")
  connect / disconnect   command lists for the Connect/Disconnect buttons
  demo_region / demo_protocol / demo_lock   values --demo shows

One provider is used at a time, picked when the app starts: TSVPN_PROVIDER
in config.env (or in the environment) when it names one, otherwise the first
installed one in the order the entries appear below.
"""
import re
import shutil
import subprocess


def run(cmd, timeout=4):
    """Same helper as tsvpn_status.run (own copy: this module stands alone)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return -1, ""


def expressvpn_status():
    """`expressvpnctl` state. The CLI prints e.g.
    "State: Connected · Protocol in use: LightwayUdp · Network Lock: ..."."""
    code, out = run(["expressvpnctl", "status"])
    v = {"installed": code != -1, "state": "Unknown", "region": "", "protocol": "", "networklock": ""}
    _, state = run(["expressvpnctl", "get", "connectionstate"])
    if state:
        v["state"] = state
    m = re.search(r"Connected to (\S+)", out)
    if m:
        v["region"] = m.group(1)
    m = re.search(r"Protocol in use: (\S+)", out)
    if m:
        v["protocol"] = m.group(1)
    m = re.search(r"Network Lock: (.+)", out)
    if m:
        v["networklock"] = m.group(1).strip()
    v["connected"] = v["state"] == "Connected"
    return v


def protonvpn_status():
    """`protonvpn` (the official CLI) state. `protonvpn status` prints e.g.
    "Status: Connected / Server: CH#1 in Zurich, Switzerland / Load: 42% /
    Protocol: wireguard" and just "Status: Disconnected" when off.
    The daemon starts on demand (D-Bus activation), which can take a while on
    a cold call: use a longer timeout than the 4 s default."""
    code, out = run(["protonvpn", "status"], timeout=15)
    v = {"installed": code != -1, "state": "Unknown", "region": "", "protocol": "", "networklock": ""}
    v["connected"] = bool(re.search(r"^Status: Connected\s*$", out, re.M))
    v["state"] = "Connected" if v["connected"] else "Disconnected"
    if v["connected"]:
        m = re.search(r"^Server: \S+ in (.+)$", out, re.M)
        v["region"] = m.group(1).strip() if m else ""
        m = re.search(r"^Protocol: (\S+)", out, re.M)
        v["protocol"] = m.group(1) if m else ""
        v["state"] = "Connected"
    _, cfg = run(["protonvpn", "config", "list"], timeout=15)
    m = re.search(r"^kill-switch\s+(\S+)", cfg, re.M)
    if m:
        v["networklock"] = m.group(1)
    return v


PROVIDERS = {
    "expressvpn": {
        "id": "expressvpn",
        "name": "ExpressVPN",
        "installed": lambda: shutil.which("expressvpnctl") is not None,
        "tunnels": ("tun0",),
        "status": expressvpn_status,
        "lock_label": "Network Lock",
        "cli": "expressvpnctl",
        "connect": ["expressvpnctl", "connect"],
        "disconnect": ["expressvpnctl", "disconnect"],
        "demo_region": "germany-frankfurt-1",
        "demo_protocol": "LightwayUdp",
        "demo_lock": "enabled when connected",
    },
    "protonvpn": {
        "id": "protonvpn",
        "name": "ProtonVPN",
        "installed": lambda: shutil.which("protonvpn") is not None,
        "tunnels": ("proton0",),   # WireGuard tunnel of the Proton VPN Linux app and CLI
        "status": protonvpn_status,
        "lock_label": "Kill switch",
        "cli": "protonvpn",
        "connect": ["protonvpn", "connect"],
        "disconnect": ["protonvpn", "disconnect"],
        "demo_region": "Zurich, Switzerland",
        "demo_protocol": "wireguard",
        "demo_lock": "standard",
    },
}


def select(wanted="auto"):
    """The provider to use: the TSVPN_PROVIDER value when it names one,
    otherwise the first installed one ('auto')."""
    wanted = (wanted or "auto").strip().lower()
    if wanted in PROVIDERS:
        return PROVIDERS[wanted]
    for p in PROVIDERS.values():
        if p["installed"]():
            return p
    return next(iter(PROVIDERS.values()))   # none installed: first entry
