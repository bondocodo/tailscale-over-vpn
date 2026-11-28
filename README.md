# Tailscale inside a VPN

Lets a Linux machine on an untrusted network reach the devices on your Tailscale network
(your tailnet), with all of its traffic hidden inside a VPN app. Currently supported:
**ExpressVPN** and **ProtonVPN** (see [Supported VPN apps](#supported-vpn-apps)).

It isn't limited to one device. The routing and firewall changes cover Tailscale's whole
address range (`100.64.0.0/10`), so every device listed in `tailscale status` is
reachable, by its Tailscale name or IP. The status app watches one of them, which you
pick in `config.env`. In this README, `<device>` is any device on your tailnet and
`<device-ip>` is its Tailscale IP.

**Not covered:** subnet routes (other networks advertised through a Tailscale subnet
router) and exit nodes. Their addresses are outside `100.64.0.0/10`, so their traffic
still goes into the VPN.

> **Use at your own risk.** `setup.sh` runs as root and changes your routing, firewall
> and VPN settings. Read it before running it, and keep `uninstall.sh` handy.
>
> Not affiliated with or endorsed by ExpressVPN, ProtonVPN or Tailscale. Their names are
> used only to describe what this works with.

## Quickstart

Before you start, make sure your VPN app is installed and signed in (ExpressVPN, or
`protonvpn signin` for ProtonVPN), and Tailscale is installed and signed in
(`sudo tailscale up` once). See [Requirements](#requirements).

```bash
git clone https://github.com/bondocodo/tailscale-over-vpn.git
```
```bash
cd tailscale-over-vpn
```

1. **Pick the VPN and the device to watch.** Copy the config, then set `TSVPN_PROVIDER`
   (`auto`, `expressvpn` or `protonvpn` — auto uses the first installed one) and
   `TSVPN_HOST` to a machine name from `tailscale status`. Leave `TSVPN_HOST` empty to
   watch the first device found.
   ```bash
   cp config.example.env config.env
   ```
2. **Apply the system setup.** Read [`setup.sh`](setup.sh) first: it runs as root.
   ```bash
   ./tsvpn setup
   ```
3. **Install the `tsvpn` command, tray app and widget.** These are for your user
   only, so no sudo is needed.
   ```bash
   ./tsvpn install
   ```
4. **Check it.** A green ● means you're protected and the device is reachable.
   ```bash
   tsvpn
   ```
5. **Optional: add the desktop widget.** Right-click the desktop or panel, choose
   **Add Widgets**, and search for **Tailscale VPN Status**. Or open it in its own
   window with `tsvpn widget`.

To undo everything: `tsvpn remove`, then `tsvpn uninstall`.

## Command line: `tsvpn`

```text
$ tsvpn
● Protected · home-pc reachable
  ✓ ExpressVPN       Connected · germany-frankfurt-1
  ✓ Network Lock     enabled when connected
  ✓ Web traffic      through VPN
  ✓ Tailscale        Running · 100.64.0.2
  ✓ home-pc          100.64.0.10 · 42 ms · direct
  ✓ Name lookup      working
  ✓ Helper services  running
```

(With ProtonVPN the same rows read `✓ ProtonVPN  Connected · Zurich, Switzerland` and
`✓ Kill switch  standard`.)

| Command | What it does |
|---|---|
| `tsvpn` or `tsvpn status` | Show status. Add `--json` for machine-readable output, or `--host NAME` to check another device. |
| `tsvpn ip [--json]` | Show your public IP and location, and whether it's the VPN's. Asks ipinfo.io (ifconfig.co if that fails). |
| `tsvpn watch [--interval N]` | Live status in the terminal, refreshed every N seconds (default 5). |
| `tsvpn check` | Run the full local check (`check.sh`). |
| `tsvpn vpn on` / `off` | Connect or disconnect the VPN (`vpn-connect`/`vpn-disconnect` actions go to your provider's app). |
| `tsvpn tailscale on` / `off` | Turn Tailscale on or off (`ts` works too). |
| `tsvpn repair` | Restart the helper services. Asks for your password. |
| `tsvpn trust` / `untrust [NAME]` | Trust the current network, or stop trusting it (or the one called NAME). `tsvpn trust list` lists them. |
| `tsvpn autoconnect on` / `off` | Whether the tray app connects the VPN on untrusted networks (default on). |
| `tsvpn notify on` / `off` | Turn the tray app's pop-ups on or off (default on). |
| `tsvpn settings` | Show the current network, trusted networks and the two switches above. |
| `tsvpn provider [NAME]` | Show the VPN provider; with `auto`, `expressvpn` or `protonvpn`, switch it (writes `config.env`; the tray follows on its next refresh, the widget and other `tsvpn` commands on their next run). |
| `tsvpn tray` | Start the tray app. |
| `tsvpn window` | Open the status window. Starts the tray app if it isn't running. |
| `tsvpn widget` | Open the Plasma widget in its own window. |
| `tsvpn setup` / `uninstall [parts]` | Apply or undo the system setup (runs the scripts with sudo). Parts: `guard`, `routing`, `firewall`, `vpn`, `tailscale`. |
| `tsvpn install` / `remove` | Install or remove the `tsvpn` command, tray app and widget. |
| `tsvpn demo ok\|warn\|bad\|trusted` | Show made-up status, for screenshots and testing. |
| `tsvpn help` | List all commands. |

**Exit codes**, for scripts: `0` green, `1` yellow, `2` red, `3` usage error. For
example, to get a warning whenever your traffic might be exposed:

```bash
tsvpn status >/dev/null; [ $? -eq 2 ] && notify-send "VPN leak risk"
```

Colours are turned off when the output isn't a terminal, or when `NO_COLOR` is set.
`tsvpn install` links the command into `~/.local/bin`. If that isn't on your `PATH`,
run `./tsvpn` from this folder instead.

## Supported VPN apps

Set `TSVPN_PROVIDER` in `config.env` to force one, or leave it `auto` (the first
installed one wins; `expressvpnctl` wins over `protonvpn`). Each provider is an entry
in [`app/vpn_providers.py`](app/vpn_providers.py): what it calls for status, which
connect commands the buttons use, and which tunnel interface counts as protected.

| `TSVPN_PROVIDER` | App | Tunnel interface | Lock feature | State |
|---|---|---|---|---|
| `expressvpn` | ExpressVPN Linux app, `expressvpnctl` command | `tun0` | Network Lock | Tested on Ubuntu 26.04 |
| `protonvpn` | Proton VPN CLI for Linux (official, `protonvpn` command) | `proton0` | Kill switch (`standard`) | Tested on Ubuntu 26.04 (CLI 1.1.1, live) |

To add another VPN app, add an entry to `PROVIDERS` there — the status app, tray app,
widget, `check.sh` and the setup scripts pick it up from that one place.

Switch between them any time: **VPN provider** in the tray menu, the dropdown in the
status window, or `tsvpn provider NAME`. Switching writes `TSVPN_PROVIDER` into
`config.env` — the tray follows on its next refresh, the widget and `tsvpn` commands on
their next run. Disconnect a VPN left over from the previous provider first (two tunnels
routed at once will fight), and if this machine has never had `setup.sh` run for the
provider you switch to, run it once (`sudo sh setup.sh`) so its settings (Network Lock /
kill switch) are in place.

## Requirements

Tested on:

| Component | Version |
|---|---|
| OS | Ubuntu 26.04 LTS |
| Desktop | KDE Plasma 6.6 (Wayland), for the widget |
| ExpressVPN | Linux app 14.3, with the `expressvpnctl` command |
| ProtonVPN | CLI 1.1.1 + daemon 0.14.2 (official repo), `protun-smart` protocol |
| Tailscale | 1.104 |
| Python | 3.14, with PyGObject, GTK 3, Ayatana AppIndicator and libnotify, for the tray app |

The ProtonVPN support uses the
[official Proton VPN CLI for Linux](https://protonvpn.com/support/use-linux-cli)
(`protonvpn` 1.x, signed in with `protonvpn signin`). Both provider setups in the
version table above were exercised live on this system.

It also assumes:

- systemd, `ufw`, and `iptables` (nftables backend).
- The VPN app routes all traffic into its on-machine tunnel interface and keeps a
  firewall of its own while connected (ExpressVPN's Network Lock, ProtonVPN's kill
  switch). Providers name their tunnel: `tun0` (ExpressVPN) or `proton0` (ProtonVPN —
  also where Proton's kill-switch interface, `pvpnksintrf0`, lives alongside).
- Tailscale uses its default routing table (52) and interface (`tailscale0`).

Other distributions or desktops will probably work for the setup scripts. The tray app
needs a desktop with a system tray, and the widget needs Plasma 6.

## Screenshots

Shown with made-up demo data (`python3 app/tsvpn_status.py --demo ok|warn|bad|trusted|ts-off`).

**Status window:** green when everything checks out, yellow when the Tailscale side has
a problem, red when there's a risk of leakage. Tailscale you turned off yourself is
grey, not yellow: the badge stays green and the summary notes "Tailscale is off".

| All good | Watched device not answering | VPN off (leak risk) | Trusted network, VPN off |
|---|---|---|---|
| ![Status window, green](docs/screenshots/window-green.png) | ![Status window, yellow](docs/screenshots/window-yellow.png) | ![Status window, red](docs/screenshots/window-red.png) | ![Status window, trusted network](docs/screenshots/window-trusted.png) |

**Plasma widget:**

![Plasma widget](docs/screenshots/widget.png)

**Tray icons:**

![Green, yellow and red tray shields](docs/screenshots/tray-icons.png)

## Files in this folder

| File | What it does | Needs sudo |
|---|---|---|
| `setup.sh` | Applies the whole setup, for the VPN chosen by `TSVPN_PROVIDER`. Safe to run again. | Yes |
| `uninstall.sh` | Undoes all of it, or only the parts you name. | Yes |
| `tsvpn` | Command-line tool for everything below. | Only for `setup`, `uninstall` and `repair` |
| `check.sh` | Tests that everything is working. | No |
| `README.md` | This file. | |
| `LICENSE` | MIT licence. | |
| `config.example.env` | Template for `config.env`, which picks the VPN app and the watched device. `config.env` is not committed. | |
| `LOCAL.md` | Your own device names and IPs. Not committed. | |

## Privacy

Nothing here sends data anywhere. Every check runs locally: your VPN app's command
(`expressvpnctl` / `protonvpn`), `tailscale`, `ip`, `systemctl`, a ping to the watched
device over Tailscale, and a name lookup through Tailscale's own DNS. The app writes no
logs or files, apart from a lock file in `$XDG_RUNTIME_DIR`. Your device names and IPs
live only in `config.env` and `LOCAL.md`, which git ignores, so the repository holds no
personal values.

```bash
sh ~/tailscale-over-vpn/check.sh
```

## Status app and desktop widget (`app/`)

| File | What it is |
|---|---|
| `app/tsvpn_status.py` | Status checker shared by both. Prints JSON; no sudo. |
| `app/vpn_providers.py` | The supported VPN apps (status parsing, connect/disconnect commands, tunnel interfaces). Add a provider here. |
| `app/tsvpn_tray.py` | Tray app: shield icon, status menu, status window, notifications. |
| `app/plasmoid/` | Plasma 6 widget for the desktop or panel. |
| `app/install-app.sh` | Installs or updates the `tsvpn` command, tray app and widget, for your user only. `sh install-app.sh remove` uninstalls. Same as `tsvpn install` / `tsvpn remove`. |

**Tray app:** a shield in the system tray (it may be under the ^ arrow). Its colour:

| Colour | Meaning | Examples |
|---|---|---|
| Green ✓ | Everything checks out | VPN on, web traffic through it, watched device answering, helpers running |
| Yellow ! | Your traffic is protected, but something on the Tailscale side isn't working | Tailscale stopped, watched device not answering, a helper service down, name lookup failing, VPN reconnecting while the VPN's lock/kill switch blocks traffic |
| Red ✗ | Risk of leakage: web traffic is not going through the VPN on an untrusted network | VPN off or disconnected, or it says it's connected but traffic goes out another way |

Red is decided by one check: whether internet traffic from this machine is routed into
the VPN's tunnel (`tun0` for ExpressVPN, `proton0` for ProtonVPN). On a
[trusted network](#trusted-networks) it is never red: the VPN being off
there is expected, and the summary reads "Trusted network". The icons are in `app/icons/`.

Click the shield for the menu, or open **Tailscale VPN Status** from the app launcher for the full window. It
starts at login and sends a notification when the VPN connects or drops, you join a
network, or the watched device stops or starts answering. Switch these off with
**Notifications** in the menu or window (or `tsvpn notify off`); a failed button action
still shows a pop-up.

### Trusted networks

The VPN no longer connects by itself at startup. Instead, when you join a Wi-Fi or
wired network you haven't trusted, the tray app connects the VPN. On a trusted
network (your home Wi-Fi, say) it leaves the VPN off and the shield stays green.

- **Trust a network:** join it, then tick **Trust this network** in the tray menu or the
  window, click the shield button in the widget, or run `tsvpn trust`.
- **Turn auto-connect off:** untick **Connect VPN on untrusted networks** (or
  `tsvpn autoconnect off`). The shield then stays red on untrusted networks until you
  connect yourself.
- If you disconnect the VPN by hand on an untrusted network, the app leaves it off until you
  join a different network.
- You can still connect the VPN on a trusted network; nothing turns it off there.

A network is recognised by its router: the MAC address of the default gateway, not the
Wi-Fi name. Renaming your Wi-Fi keeps it trusted, and a hotspot that copies the name isn't
trusted, because its router is a different device. Replacing your router means trusting the
network again. If the router's MAC can't be found, the network can't be trusted and shows as
"router not identified". If more than one network is active (Wi-Fi and Ethernet), all of
them must be trusted. `tsvpn trust list` shows each trusted network with its router MAC. The list and the two switches
are kept per user in `~/.config/tsvpn/settings.json`, not in this folder.

**Widget:** right-click the desktop or panel, then **Add Widgets**, and search for
**Tailscale VPN Status**. On the desktop it shows the full status; on a panel it shows
the shield, and clicking it opens the details.

Both refresh every 5 seconds (the widget's interval is configurable) and have the same buttons:

- **Connect/Disconnect VPN:** your provider's connect/disconnect command
  (`expressvpnctl connect` / `disconnect`, `protonvpn connect` / `disconnect`)
- **Tailscale on/off:** `tailscale up` / `down`
- **Repair:** restarts the two helper services. It asks for your password.
- **Show my IP and location:** in the tray menu, **My IP** in the window, the globe in the widget (see below).
- **Trust this network:** a switch in the window, the shield in the widget.
- **VPN provider:** a menu in the tray, a dropdown in the window (see [Supported VPN apps](#supported-vpn-apps)).

The widget also has a button to open the status window. While a button's action runs,
its label says so ("Connecting…") and a spinner shows; clicking again meanwhile does
nothing, so one click is all it takes.

The widget can be edited two ways:
- **Edit Mode:** enter Edit Mode (right-click the desktop or panel, **Edit Mode**,
  or use the panel toolbox) and a small options box pops up next to the widget:
  drag **Translucency** for a frosted-glass look - the wallpaper behind it is
  blurred and the tint amount follows the slider; content stays fully readable -
  and set how often it checks status with **Refresh every**. Changes apply
  immediately.
- **Configure dialog:** right-click the widget, **Configure Tailscale VPN Status**,
  for the same settings (applied when you click OK).

**Show my IP and location** is a
quick check of the IP and location websites see, and whether that's the VPN or your
real connection. It's the only check that contacts an outside service (ipinfo.io, or
ifconfig.co if that fails), and only when you click it.

The app watches one device: `TSVPN_HOST` in `config.env` (copy `config.example.env` to
start). If it's empty, the first Tailscale device found is used. Your other devices work
just the same; the app just doesn't show them. After moving this folder, run
`sh app/install-app.sh` again, because the widget and launcher store its path.

## How it works

```
apps ──► tailscale0 ──(WireGuard)──► VPN tunnel (tun0 / proton0) ──► Wi-Fi ──► VPN server ──► internet ──► any tailnet device
web  ─────────────────────────────► VPN tunnel (tun0 / proton0) ──► Wi-Fi ──► VPN server ──► internet
```

- All traffic leaving the machine goes through the VPN. The local network only sees
  encrypted traffic to a VPN server, with no sign of Tailscale.
- Traffic to your Tailscale devices is encrypted twice: by Tailscale end to end, then by
  the VPN.
- Tailscale's own encrypted packets are not `100.x`, so they also go through the VPN —
  ExpressVPN blocks what Tailscale needs for direct links (Tailscale connects "via DERP"),
  and other providers may do the same. This works fine either way, but large transfers can
  be slower than at home.

## Your daily routine

Nothing. Log in: on an untrusted network the tray app connects the VPN and Tailscale
runs inside it; on a trusted network the VPN stays off. Either way every
device on your tailnet is reachable by its Tailscale name or IP. The only manual step is a hotel or café login
page: log in, let the VPN connect, then browse.

## What was changed, and why

### 1. VPN app settings

| Provider | Setting | Now | Why |
|---|---|---|---|
| ExpressVPN | `autoconnect` | **false** | The tray app connects on untrusted networks instead (see [Trusted networks](#trusted-networks)). |
| ExpressVPN | `background` | **enabled** | Lets `expressvpnctl` connect without the ExpressVPN app window open. |
| ExpressVPN | `allowlan` | **false** | Stops other devices on the local network reaching this machine. |
| ExpressVPN | `networklock` | **false** = "enabled when connected" | Blocks traffic if the VPN drops, but you can still disconnect on purpose. ("always enabled" means no internet at all whenever the VPN is off.) |
| ProtonVPN | `kill-switch` | **standard** | Blocks traffic if the VPN drops while connected, but lets you disconnect on purpose. |

### 2. Routing rule: `tailscale-over-vpn.service`

- Unit: `/etc/systemd/system/tailscale-over-vpn.service`
- Adds `ip rule … to 100.64.0.0/10 lookup 52 priority 60` (and the IPv6 equivalent for
  `fd7a:115c:a1e0::/48`) at every boot.
- **Why:** VPN apps route all traffic into their tunnel. ExpressVPN's routing rule
  (priority 102) runs before Tailscale's own rule (priority 5270). Without this rule,
  traffic for `100.x` addresses goes into the VPN instead of Tailscale. Table 52 is
  Tailscale's.
- Tailscale's own encrypted packets are not `100.x`, so they still go through the VPN.
- Has no effect when the VPN is off.

### 3. Firewall guard: `tailscale-vpn-guard.service`

- Unit: `/etc/systemd/system/tailscale-vpn-guard.service`
- Script: `/usr/local/sbin/tailscale-vpn-guard`
- Keeps `iptables -I OUTPUT 1 -o tailscale0 -j ACCEPT` (and the `ip6tables` equivalent)
  as the first rule, re-checking every 5 seconds.
- **Why:** while the VPN is connected, Network Lock (ExpressVPN) or the kill switch
  (ProtonVPN) rejects all outgoing traffic not going into the tunnel. That blocked every
  app's connection to tailnet devices and Tailscale's DNS (`100.100.100.100`). VPN apps
  rebuild their firewall on every reconnect, which would push a one-off rule below their
  block, so the guard puts it back on top.
- Only traffic to your own Tailscale devices is allowed. Everything else is still forced
  through the VPN.

### 4. Firewall: ufw

- Default deny incoming, allow outgoing, allow incoming on `tailscale0`, enabled at boot.
- **Why:** a VPN protects traffic leaving the machine, but doesn't stop devices on the
  same Wi-Fi from connecting to it. Your Tailscale devices can still connect.

### 5. Tailscale

- `tailscaled` enabled at boot, and `tailscale up`.
- Operator set to your user, so `tailscale up` and `tailscale down` work without sudo.

## Turning things on and off

For now (the tray app connects the VPN again next time you join an untrusted network):

```bash
tailscale down
```
```bash
expressvpnctl disconnect      # or: protonvpn disconnect
```
```bash
expressvpnctl connect         # or: protonvpn connect
```
```bash
tailscale up
```

For good (no longer start by themselves):

```bash
tsvpn autoconnect off
```
```bash
sudo systemctl disable --now tailscaled
```

Without the VPN your web traffic is visible to the local network again. Your
connections to tailnet devices stay encrypted by Tailscale either way.

## Undoing the setup

```bash
sudo sh ~/tailscale-over-vpn/uninstall.sh
```

Or undo only some parts: `guard`, `routing`, `firewall`, `vpn`, `tailscale`.
This doesn't remove the `tsvpn` command, tray app or widget. Use `tsvpn remove` for those.

```bash
sudo sh ~/tailscale-over-vpn/uninstall.sh guard routing
```

Removing `guard` or `routing` while you still use the VPN and Tailscale together
breaks access to your tailnet devices again. Re-apply with `sudo sh setup.sh`.

## Troubleshooting

Run `check.sh` first. Then:

| Symptom | Likely cause | Fix |
|---|---|---|
| `<device>` doesn't answer, `tailscale ping` does | Guard not running, so the VPN's lock/kill switch blocks apps | `sudo systemctl restart tailscale-vpn-guard` |
| `ip route get <device-ip>` shows `tun0` | Routing rule missing | `sudo systemctl restart tailscale-over-vpn` |
| No internet after disconnecting the VPN on purpose | ExpressVPN Network Lock set to "always enabled" | `sudo expressvpnctl set networklock false` |
| `<device>` doesn't resolve | Tailscale DNS blocked or Tailscale down | Use `<device-ip>`, then check the guard and `tailscale status` |
| "Unable to connect to the coordination server" right after boot | Tailscale started before the VPN was ready | Usually clears itself within a minute |
| Remote Desktop or SSH times out, ping works | That device isn't allowing it | Enable the service on that device and allow it through its firewall |
| `protonvpn` prints an error about settings/kill switch | Not signed in | `protonvpn signin`, then check again |

Useful commands:

```bash
expressvpnctl status          # or: protonvpn status
```
```bash
tailscale status
```
```bash
ip rule
```
```bash
ip route get <device-ip>
```
```bash
sudo iptables -S OUTPUT | head -3
```

## Reference

Your own device names and Tailscale IPs go in `LOCAL.md`, which git ignores.
Get them with `tailscale status` and `tailscale ip <device>`.

## Remaining risks

- **Captive portals:** traffic is unprotected while you log in, before the VPN connects.
- **Login gap:** the VPN is connected by the tray app, so until you log in and the tray
  starts (plus a few seconds), traffic on an untrusted network is not protected. ExpressVPN's
  Network Lock "enabled when connected" doesn't block anything before the first connect. If you
  need protection from boot, run `expressvpnctl set autoconnect true` (ExpressVPN); trusted networks
  then only stop the icon going red, and the VPN still connects there.
- **Trusted networks** are recognised by the router's MAC address. That's much harder to
  fake than a Wi-Fi name, but someone who knows your router's MAC could still copy it, so
  only trust networks with a password you control.
- **Visible metadata:** the network can see that you use a VPN, how much traffic you
  send, and this machine's MAC address and hostname.
- **Trust in the VPN provider:** it sees which websites you visit, but can't read your
  Tailscale traffic.
- **VPN app updates** could change their firewall chain names or rule layout. If
  tailnet devices stop answering after an update, check the guard first.
