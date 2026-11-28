#!/usr/bin/env python3
"""Tray app for Tailscale inside a VPN: tray icon, status window,
quick actions, notifications when something changes (can be switched off),
trusted networks, and connecting the VPN on untrusted networks."""
import fcntl
import os
import signal
import subprocess
import sys
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
gi.require_version("Notify", "0.7")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import GLib, Gtk, Notify  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tsvpn_status as backend  # noqa: E402

REFRESH_SECONDS = 5
ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
# green: all good · yellow: Tailscale side not working · red: risk of leakage
ICONS = {"ok": "tsvpn-green", "warn": "tsvpn-yellow", "bad": "tsvpn-red"}
COLORS = {"ok": "#27ae60", "warn": "#f1c40f", "bad": "#da4453", "off": "#7f8c8d"}
Gtk.IconTheme.get_default().append_search_path(ICON_DIR)
APP_NAME = "Tailscale VPN Status"


def dot(level):
    return '<span foreground="%s">●</span>' % COLORS[level]


def esc(text):
    return GLib.markup_escape_text(str(text))


def rows_for(s):
    return backend.rows(s)


class StatusWindow(Gtk.Window):
    def __init__(self, app):
        super().__init__(title=APP_NAME)
        self.app = app
        self.set_default_size(460, -1)
        self.set_border_width(16)
        self.set_icon_name("tsvpn-green")
        self.connect("delete-event", lambda *a: self.hide() or True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(box)

        head = Gtk.Box(spacing=10)
        self.head_icon = Gtk.Image.new_from_icon_name("tsvpn-yellow", Gtk.IconSize.DIALOG)
        head.pack_start(self.head_icon, False, False, 0)
        self.summary = Gtk.Label(xalign=0)
        self.summary.set_line_wrap(True)
        head.pack_start(self.summary, True, True, 0)
        box.pack_start(head, False, False, 0)

        self.grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        box.pack_start(self.grid, False, False, 0)

        self.problems = Gtk.Label(xalign=0)
        self.problems.set_line_wrap(True)
        box.pack_start(self.problems, False, False, 0)

        buttons = Gtk.Box(spacing=6)
        self.vpn_btn = Gtk.Button(label="Disconnect VPN")
        self.vpn_btn.connect("clicked", lambda b: self.app.toggle_vpn())
        self.ts_btn = Gtk.Button(label="Tailscale off")
        self.ts_btn.connect("clicked", lambda b: self.app.toggle_tailscale())
        repair = Gtk.Button(label="Repair")
        repair.set_tooltip_text("Restart the routing and firewall helper services (asks for your password)")
        repair.connect("clicked", lambda b: self.app.action("repair"))
        refresh = Gtk.Button.new_from_icon_name("view-refresh", Gtk.IconSize.BUTTON)
        refresh.set_tooltip_text("Refresh now")
        refresh.connect("clicked", lambda b: self.app.refresh())
        self.ip_btn = Gtk.Button(label="My IP")
        self.ip_btn.set_tooltip_text("Show your public IP and location (asks ipinfo.io)")
        self.ip_btn.connect("clicked", lambda b: self.app.show_ip())
        for b in (self.vpn_btn, self.ts_btn, repair, self.ip_btn):
            buttons.pack_start(b, False, False, 0)
        buttons.pack_end(refresh, False, False, 0)
        box.pack_start(buttons, False, False, 0)

        # Settings switches; set_switch() changes them without firing the handlers
        self.switches = {}
        opts = Gtk.Grid(column_spacing=12, row_spacing=6)
        for i, (key, label, tip) in enumerate((
                ("trusted", "Trust this network",
                 "On a trusted network the VPN stays off and the icon isn't red"),
                ("autoconnect", "Connect VPN on untrusted networks",
                 "Connect the VPN when you join a network that isn't trusted"),
                ("notifications", "Notifications",
                 "Pop-ups when the VPN, web traffic or the watched device changes"))):
            name = Gtk.Label(label=label, xalign=0)
            name.set_tooltip_text(tip)
            sw = Gtk.Switch(halign=Gtk.Align.END)
            sw.set_tooltip_text(tip)
            sw.connect("notify::active", self.on_switch, key)
            opts.attach(name, 0, i, 1, 1)
            opts.attach(sw, 1, i, 1, 1)
            name.set_hexpand(True)
            self.switches[key] = sw
        box.pack_start(opts, False, False, 0)
        self.updating = False

        self.updated = Gtk.Label(xalign=0)
        self.updated.get_style_context().add_class("dim-label")
        box.pack_start(self.updated, False, False, 0)

    def on_switch(self, sw, _param, key):
        if not self.updating:
            self.app.set_option(key, sw.get_active())

    def set_switches(self, s, settings):
        self.updating = True
        self.switches["trusted"].set_active(s["network"]["trusted"])
        self.switches["trusted"].set_sensitive(s["network"]["connected"])
        self.switches["autoconnect"].set_active(settings["autoconnect"])
        self.switches["notifications"].set_active(settings["notifications"])
        self.updating = False

    def update(self, s):
        self.set_switches(s, self.app.settings)
        self.head_icon.set_from_icon_name(ICONS[s["level"]], Gtk.IconSize.DIALOG)
        self.summary.set_markup("<big><b>%s</b></big>" % esc(s["summary"]))
        for child in self.grid.get_children():
            self.grid.remove(child)
        for i, (level, label, value) in enumerate(rows_for(s)):
            d = Gtk.Label()
            d.set_markup(dot(level))
            name = Gtk.Label(label=label, xalign=0)
            val = Gtk.Label(label=value, xalign=0)
            self.grid.attach(d, 0, i, 1, 1)
            self.grid.attach(name, 1, i, 1, 1)
            self.grid.attach(val, 2, i, 1, 1)
        if s["problems"]:
            self.problems.set_markup("\n".join("• " + esc(p) for p in s["problems"]))
            self.problems.show()
        else:
            self.problems.hide()
        self.vpn_btn.set_label("Disconnect VPN" if s["vpn"]["connected"] else "Connect VPN")
        self.ts_btn.set_label("Tailscale off" if s["tailscale"]["state"] == "Running" else "Tailscale on")
        self.updated.set_text("Updated %s · refreshes every %ds" % (GLib.DateTime.new_now_local().format("%H:%M:%S"),
                                                                    REFRESH_SECONDS))
        self.grid.show_all()


class TrayApp:
    def __init__(self):
        Notify.init(APP_NAME)
        self.status = None
        self.busy = False
        self.settings = backend.load_settings()
        self.updating = False
        self.net_key = None       # current network(s); a change triggers auto-connect
        self.auto_pending = False
        self.ind = AppIndicator.Indicator.new_with_path("tsvpn-status", "tsvpn-yellow",
                                                        AppIndicator.IndicatorCategory.SYSTEM_SERVICES,
                                                        ICON_DIR)
        self.ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self.ind.set_title(APP_NAME)
        self.window = StatusWindow(self)
        self.build_menu()
        self.refresh()
        GLib.timeout_add_seconds(REFRESH_SECONDS, self.tick)

    def build_menu(self):
        m = Gtk.Menu()
        self.summary_item = Gtk.MenuItem(label="Checking…")
        self.summary_item.connect("activate", lambda i: self.show_window())
        m.append(self.summary_item)
        m.append(Gtk.SeparatorMenuItem())
        self.row_items = []
        for _ in range(8):
            it = Gtk.MenuItem(label="")
            it.set_sensitive(False)
            m.append(it)
            self.row_items.append(it)
        m.append(Gtk.SeparatorMenuItem())
        self.vpn_item = Gtk.MenuItem(label="Disconnect VPN")
        self.vpn_item.connect("activate", lambda i: self.toggle_vpn())
        m.append(self.vpn_item)
        self.ts_item = Gtk.MenuItem(label="Turn Tailscale off")
        self.ts_item.connect("activate", lambda i: self.toggle_tailscale())
        m.append(self.ts_item)
        repair = Gtk.MenuItem(label="Repair helper services…")
        repair.connect("activate", lambda i: self.action("repair"))
        m.append(repair)
        self.ip_item = Gtk.MenuItem(label="Show my IP and location")
        self.ip_item.connect("activate", lambda i: self.show_ip())
        m.append(self.ip_item)
        m.append(Gtk.SeparatorMenuItem())
        self.checks = {}
        for key, label in (("trusted", "Trust this network"),
                           ("autoconnect", "Connect VPN on untrusted networks"),
                           ("notifications", "Notifications")):
            it = Gtk.CheckMenuItem(label=label)
            it.connect("toggled", self.on_check, key)
            m.append(it)
            self.checks[key] = it
        m.append(Gtk.SeparatorMenuItem())
        for label, cb in (("Show status window", lambda i: self.show_window()),
                          ("Open documentation", lambda i: self.open_docs()),
                          ("Quit", lambda i: Gtk.main_quit())):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", cb)
            m.append(it)
        m.show_all()
        self.ind.set_menu(m)
        self.ind.set_secondary_activate_target(self.summary_item)

    def on_check(self, item, key):
        if not self.updating:
            self.set_option(key, item.get_active())

    def set_option(self, key, value):
        """Change a setting from the menu or the window, then re-check."""
        if key == "trusted":
            code, out = backend.trust_current(value)
            if code != 0:
                self.error("trust", out)
        else:
            self.settings = backend.set_setting(key, value)
        if key in ("trusted", "autoconnect"):
            self.auto_pending = True   # re-decide whether the VPN should be on
        self.refresh()

    def sync_options(self, s):
        self.updating = True
        self.checks["trusted"].set_active(s["network"]["trusted"])
        self.checks["trusted"].set_sensitive(s["network"]["connected"])
        self.checks["trusted"].set_label("Trust this network" + (
            " (%s)" % s["network"]["name"] if s["network"]["connected"] else ""))
        self.checks["autoconnect"].set_active(self.settings["autoconnect"])
        self.checks["notifications"].set_active(self.settings["notifications"])
        self.updating = False
        self.window.set_switches(s, self.settings)

    def auto_connect(self, s):
        """Connect the VPN once each time you join an untrusted network.
        Disconnecting by hand afterwards is respected until the network changes."""
        key = tuple(s["network"]["ids"])
        if key != self.net_key:
            self.net_key = key
            self.auto_pending = True
        if not self.auto_pending:
            return
        self.auto_pending = False
        if backend.should_autoconnect(s, self.settings):
            self.notify(s["summary"], "Untrusted network (%s): connecting %s"
                        % (s["network"]["name"], s["vpn"]["name"]), "warn")
            self.action("vpn-connect")

    def tick(self):
        self.refresh()
        return True

    def refresh(self):
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                s = backend.collect()
                settings = backend.load_settings()   # also picks up changes made with `tsvpn`
            except Exception as e:  # keep the tray alive whatever happens
                s = settings = None
                print("status check failed:", e, file=sys.stderr)
            GLib.idle_add(self.apply, s, settings)

        threading.Thread(target=work, daemon=True).start()

    def apply(self, s, settings=None):
        self.busy = False
        if s is None:
            return False
        old = self.status
        self.status = s
        self.settings = settings or self.settings
        self.sync_options(s)
        self.ind.set_icon_full(ICONS[s["level"]], s["summary"])
        self.ind.set_title(s["summary"])
        self.summary_item.set_label(s["summary"])
        rows = rows_for(s)
        for it, (level, label, value) in zip(self.row_items, rows):
            mark = {"ok": "✓", "warn": "!", "bad": "✗", "off": "·"}[level]
            it.set_label("%s  %s: %s" % (mark, label, value))
        self.vpn_item.set_label("Disconnect VPN" if s["vpn"]["connected"] else "Connect VPN")
        self.ts_item.set_label("Turn Tailscale off" if s["tailscale"]["state"] == "Running" else "Turn Tailscale on")
        if self.window.get_visible():
            self.window.update(s)
        if old:
            self.notify_changes(old, s)
        self.auto_connect(s)
        return False

    def notify_changes(self, old, s):
        msgs = []
        if old["vpn"]["connected"] and not s["vpn"]["connected"]:
            msgs.append("%s disconnected (%s)" % (s["vpn"]["name"], s["vpn"]["state"]))
        if not old["vpn"]["connected"] and s["vpn"]["connected"]:
            msgs.append("%s connected · %s" % (s["vpn"]["name"], s["vpn"]["region"]))
        if old["host"]["reachable"] and not s["host"]["reachable"]:
            msgs.append("%s stopped answering" % s["host"]["name"])
        if not old["host"]["reachable"] and s["host"]["reachable"]:
            msgs.append("%s is reachable again" % s["host"]["name"])
        if old["web_protected"] and not s["web_protected"] and not s["network"]["trusted"]:
            msgs.append("Web traffic is no longer going through the VPN")
        if old["network"]["ids"] != s["network"]["ids"] and s["network"]["connected"]:
            msgs.append("Joined %s (%s)" % (s["network"]["name"],
                                            "trusted" if s["network"]["trusted"] else "untrusted"))
        if msgs:
            self.notify(s["summary"], "\n".join(msgs), s["level"])

    def notify(self, title, body, level):
        """Status-change pop-up; skipped when notifications are switched off."""
        if not self.settings["notifications"]:
            return
        n = Notify.Notification.new(title, body, os.path.join(ICON_DIR, ICONS[level] + ".svg"))
        n.set_urgency(Notify.Urgency.CRITICAL if level == "bad" else Notify.Urgency.NORMAL)
        try:
            n.show()
        except GLib.Error:
            pass

    def show_ip(self):
        """Look up the public IP in the background, then show it in a dialog
        (a dialog, so it works with notifications switched off)."""
        if self.ip_item.get_label().startswith("Looking"):
            return
        self.ip_item.set_label("Looking up IP…")
        self.ip_item.set_sensitive(False)
        self.window.ip_btn.set_sensitive(False)

        def work():
            try:
                title, body = backend.ip_report(self.status)
            except Exception as e:
                title, body = "IP lookup failed", str(e)
            GLib.idle_add(self.ip_done, title, body)

        threading.Thread(target=work, daemon=True).start()

    def ip_done(self, title, body):
        self.ip_item.set_label("Show my IP and location")
        self.ip_item.set_sensitive(True)
        self.window.ip_btn.set_sensitive(True)
        failed = title == "IP lookup failed"
        d = Gtk.MessageDialog(transient_for=self.window if self.window.get_visible() else None,
                              message_type=Gtk.MessageType.WARNING if failed else Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.OK, text=title)
        d.set_title("My IP and location")
        d.format_secondary_text(body)
        d.connect("response", lambda dlg, r: dlg.destroy())
        d.show()
        d.present()
        return False

    def show_window(self):
        if self.status:
            self.window.update(self.status)
        self.window.show_all()
        if self.status and not self.status["problems"]:
            self.window.problems.hide()
        self.window.present()

    def open_docs(self):
        subprocess.Popen(["xdg-open", backend.DOCS])

    def toggle_vpn(self):
        connected = self.status and self.status["vpn"]["connected"]
        self.action("vpn-disconnect" if connected else "vpn-connect")

    def toggle_tailscale(self):
        running = self.status and self.status["tailscale"]["state"] == "Running"
        self.action("ts-down" if running else "ts-up")

    def action(self, name):
        def work():
            code, out = backend.do_action(name)
            if code != 0 and name != "repair":
                GLib.idle_add(self.error, name, out)
            GLib.idle_add(self.refresh)

        threading.Thread(target=work, daemon=True).start()

    def error(self, name, out):
        n = Notify.Notification.new("Action failed: " + name, out or "No output", "dialog-error")
        try:
            n.show()
        except GLib.Error:
            pass
        return False


def single_instance(want_window):
    """Only one tray app at a time. A second launch with --window asks the
    running one (via SIGUSR1) to open its status window, then exits."""
    path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "tsvpn-tray.lock")
    f = open(path, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.seek(0)
        pid = f.read().strip()
        if want_window and pid.isdigit():
            try:
                os.kill(int(pid), signal.SIGUSR1)
            except OSError:
                pass
        print("Already running.")
        sys.exit(0)
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    return f


if __name__ == "__main__":
    want_window = "--window" in sys.argv
    _lock = single_instance(want_window)
    app = TrayApp()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: app.show_window() or True)
    if want_window:
        GLib.timeout_add(800, lambda: app.show_window() or False)
    Gtk.main()
