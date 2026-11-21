import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: root

    // Replaced with the real path by install-app.sh
    readonly property string script: "@APPDIR@/tsvpn_status.py"
    readonly property string cli: "@APPDIR@/../tsvpn"
    property var st: null
    // Commands in flight: source -> {kind, name}. Each run gets a unique source
    // (a numbered shell comment), so a command never collides with an earlier
    // one and late status results can be told apart and dropped.
    property var running: ({})
    property int seq: 0
    property int statusSeq: 0       // newest status check asked for
    // Actions in progress: name -> {deadline}. An action stays here until the
    // status shows its result (VPN actually connected, etc.), not just until
    // its command returns: expressvpnctl connect returns before the tunnel is up.
    property var pendingAction: ({})
    property bool ipBusy: false
    readonly property bool busy: Object.keys(pendingAction).length > 0 || ipBusy
    readonly property int waitLimitMs: 60000
    property string ipTitle: ""
    property string ipBody: ""
    property bool ipFailed: false

    // green: all good · yellow: Tailscale side not working · red: risk of leakage
    readonly property string level: st ? st.level : "warn"
    readonly property string iconPath: "@APPDIR@/icons/tsvpn-" + (level === "ok" ? "green" : (level === "bad" ? "red" : "yellow")) + ".svg"
    readonly property string iconName: "file://" + iconPath
    readonly property color okColor: "#27ae60"
    readonly property color warnColor: "#f1c40f"
    readonly property color badColor: "#da4453"

    function colorFor(l) { return l === "ok" ? okColor : (l === "bad" ? badColor : (l === "off" ? Kirigami.Theme.disabledTextColor : warnColor)) }

    Plasmoid.icon: iconPath
    Plasmoid.title: "Tailscale VPN Status"
    toolTipMainText: st ? st.summary : "Checking…"
    toolTipSubText: st && st.problems.length ? st.problems.join("\n") : (st ? (st.vpn.connected ? "ExpressVPN " + st.vpn.region : "Trusted network " + st.network.name) + " · " + st.host.name + " " + Math.round(st.host.rtt_ms || 0) + " ms" : "")

    preferredRepresentation: Plasmoid.formFactor === PlasmaCore.Types.Planar ? fullRepresentation : compactRepresentation
    // Show the full view whenever there's room for it; without these Plasma
    // uses the full view's minimum size and drops to the icon too eagerly
    switchWidth: Kirigami.Units.gridUnit * 14
    switchHeight: Kirigami.Units.gridUnit * 10

    // Rows come from tsvpn_status.py, so the widget, tray and CLI always agree
    function rows() { return st && st.rows ? st.rows : [] }

    function start(cmd, kind, name) {
        seq += 1
        var source = cmd + " # " + seq
        running[source] = {kind: kind, name: name || "", seq: seq}
        if (kind === "status") { statusSeq = seq; statusRunning += 1 }
        if (kind === "ip") ipBusy = true
        exec.connectSource(source)
    }
    property int statusRunning: 0
    // The timer skips a check while one is still running; after an action
    // the check is forced, and any older one still running is then ignored
    function refresh(force) {
        if (statusRunning > 0 && !force) return
        start("python3 -I '" + script + "'", "status")
    }
    function esc(t) { return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;") }
    function act(name) {
        if (pendingAction[name]) return          // already running: ignore the repeat click
        var p = Object.assign({}, pendingAction); p[name] = {deadline: Date.now() + waitLimitMs}; pendingAction = p
        start("python3 -I '" + script + "' action " + name, "action", name)
    }
    function checkIp() {
        ipTitle = "Looking up your IP…"; ipBody = ""; ipFailed = false
        start("python3 -I '" + script + "' ip --report", "ip")
    }
    function openWindow() { start("python3 -I '" + cli + "' window", "window") }
    function isPending(name) { return !!pendingAction[name] }
    function dropPending(name) {
        var p = Object.assign({}, pendingAction); delete p[name]; pendingAction = p
    }
    // Has the status caught up with what the action was meant to do?
    function reached(name, s) {
        if (!s) return false
        var vpnBusy = ["Connecting", "Reconnecting", "Interrupted", "DisconnectingToReconnect", "Disconnecting"].indexOf(s.vpn.state) >= 0
        switch (name) {
        case "vpn-connect": return s.vpn.connected
        case "vpn-disconnect": return !s.vpn.connected && !vpnBusy
        case "ts-up": return s.tailscale.state === "Running"
        case "ts-down": return s.tailscale.state !== "Running"
        case "trust": return s.network.trusted
        case "untrust": return !s.network.trusted
        default: return true     // repair: done when its command is
        }
    }
    function settle() {
        var now = Date.now()
        for (var name in pendingAction) {
            var a = pendingAction[name]
            if (a.commandDone && (reached(name, st) || now > a.deadline)) dropPending(name)
        }
    }

    P5Support.DataSource {
        id: exec
        engine: "executable"
        connectedSources: []
        onNewData: function (source, data) {
            disconnectSource(source)
            var job = root.running[source]
            delete root.running[source]
            if (!job) return
            if (job.kind === "ip") root.ipBusy = false
            if (job.kind === "status") {
                root.statusRunning = Math.max(0, root.statusRunning - 1)
                if (job.seq !== root.statusSeq) return   // an older check finished late: ignore it
                try { root.st = JSON.parse(data["stdout"]) } catch (e) { console.warn("tsvpn: bad status output", e) }
                root.settle()
            } else if (job.kind === "action") {
                var ok = false
                try { ok = JSON.parse(data["stdout"]).code === 0 } catch (e) {}
                if (!ok || !root.pendingAction[job.name]) {
                    root.dropPending(job.name)          // failed: stop waiting now
                } else {
                    var p = Object.assign({}, root.pendingAction)
                    p[job.name] = {deadline: p[job.name].deadline, commandDone: true}
                    root.pendingAction = p
                }
                root.refresh(true)
            } else if (job.kind === "ip") {
                try {
                    var r = JSON.parse(data["stdout"])
                    root.ipTitle = r.title; root.ipBody = r.body; root.ipFailed = !r.ok
                } catch (e) {
                    root.ipTitle = "IP lookup failed"; root.ipBody = data["stderr"] || ""; root.ipFailed = true
                }
            }
        }
    }

    Timer {
        // every second while an action is waiting for its result, else every 5
        interval: Object.keys(root.pendingAction).length > 0 ? 1000 : 5000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    compactRepresentation: MouseArea {
        onClicked: root.expanded = !root.expanded
        Kirigami.Icon {
            anchors.fill: parent
            source: root.iconName
            active: parent.containsMouse
        }
    }

    fullRepresentation: ColumnLayout {
        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Layout.preferredWidth: Kirigami.Units.gridUnit * 20
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: root.iconName
                Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                Layout.preferredHeight: Kirigami.Units.iconSizes.medium
            }
            PlasmaExtras.Heading {
                level: 4
                text: root.st ? root.st.summary : "Checking…"
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            PlasmaComponents3.BusyIndicator {
                running: root.busy
                opacity: running ? 1 : 0          // keeps its space, so nothing shifts
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
            }
        }

        GridLayout {
            columns: 3
            columnSpacing: Kirigami.Units.smallSpacing * 2
            rowSpacing: 2
            Layout.fillWidth: true
            Repeater {
                model: root.rows().length * 3
                delegate: PlasmaComponents3.Label {
                    readonly property var row: root.rows()[Math.floor(index / 3)]
                    readonly property int col: index % 3
                    text: col === 0 ? "●" : row[col]
                    color: col === 0 ? root.colorFor(row[0]) : Kirigami.Theme.textColor
                    opacity: col === 1 ? 0.75 : 1
                    elide: col === 2 ? Text.ElideRight : Text.ElideNone
                    Layout.fillWidth: col === 2
                }
            }
        }

        PlasmaComponents3.Label {
            visible: root.st && root.st.problems.length > 0
            text: root.st ? root.st.problems.map(function (p) { return "• " + p }).join("\n") : ""
            color: root.colorFor(root.level)
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        // IP check result; stays until closed
        RowLayout {
            visible: root.ipTitle !== ""
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            PlasmaComponents3.Label {
                text: root.ipBody ? "<b>" + root.esc(root.ipTitle) + "</b><br>" + root.esc(root.ipBody).split("\n").join("<br>") : root.esc(root.ipTitle)
                textFormat: Text.StyledText
                color: root.ipFailed ? root.warnColor : Kirigami.Theme.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            PlasmaComponents3.ToolButton {
                icon.name: "window-close"
                Layout.alignment: Qt.AlignTop
                PlasmaComponents3.ToolTip.text: "Hide"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: { root.ipTitle = ""; root.ipBody = "" }
            }
        }

        Item { Layout.fillHeight: true }

        // Width of the longest label each button can have, so the buttons
        // don't change size when their text flips
        TextMetrics { id: vpnText; text: "Disconnect VPN" }
        TextMetrics { id: tsText; text: "Tailscale off" }

        RowLayout {
            Layout.fillWidth: true
            PlasmaComponents3.Button {
                id: vpnButton
                readonly property bool on: !!(root.st && root.st.vpn.connected)
                readonly property bool working: root.isPending("vpn-connect") || root.isPending("vpn-disconnect")
                text: working ? (root.isPending("vpn-connect") ? "Connecting…" : "Disconnecting…") : (on ? "Disconnect VPN" : "Connect VPN")
                Layout.preferredWidth: vpnText.width + Kirigami.Units.gridUnit * 2
                onClicked: if (!working) root.act(on ? "vpn-disconnect" : "vpn-connect")
            }
            PlasmaComponents3.Button {
                readonly property bool on: !!(root.st && root.st.tailscale.state === "Running")
                readonly property bool working: root.isPending("ts-up") || root.isPending("ts-down")
                text: working ? "Working…" : (on ? "Tailscale off" : "Tailscale on")
                Layout.preferredWidth: tsText.width + Kirigami.Units.gridUnit * 2
                onClicked: if (!working) root.act(on ? "ts-down" : "ts-up")
            }
            Item { Layout.fillWidth: true }
            PlasmaComponents3.ToolButton {
                id: ipButton
                icon.name: "globe"
                PlasmaComponents3.ToolTip.text: "Show my IP and location (asks ipinfo.io)"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: root.checkIp()
            }
            PlasmaComponents3.ToolButton {
                readonly property bool trusted: !!(root.st && root.st.network.trusted)
                visible: !!(root.st && root.st.network.connected)
                icon.name: trusted ? "security-medium" : "security-high"
                checked: trusted              // shows the state; not checkable, so a click can't fight the binding
                PlasmaComponents3.ToolTip.text: trusted ? "Trusted network: click to stop trusting it" : "Trust this network (VPN may stay off here)"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: root.act(trusted ? "untrust" : "trust")
            }
            PlasmaComponents3.ToolButton {
                icon.name: "tools-wizard"
                PlasmaComponents3.ToolTip.text: "Repair helper services (asks for your password)"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: root.act("repair")
            }
            PlasmaComponents3.ToolButton {
                id: windowButton
                icon.name: "window-new"
                PlasmaComponents3.ToolTip.text: "Open the status window"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: root.openWindow()
            }
            PlasmaComponents3.ToolButton {
                icon.name: "view-refresh"
                PlasmaComponents3.ToolTip.text: "Refresh now"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: root.refresh(true)
            }
        }
    }
}
