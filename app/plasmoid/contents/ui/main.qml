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
    readonly property string statusCmd: "python3 -I '" + script + "'"
    property var st: null
    property bool busy: false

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

    function refresh() { exec.connectSource(statusCmd) }
    function act(name) {
        busy = true
        exec.connectSource("python3 -I '" + script + "' action " + name)
    }

    P5Support.DataSource {
        id: exec
        engine: "executable"
        connectedSources: []
        onNewData: function (source, data) {
            disconnectSource(source)
            if (source === root.statusCmd) {
                try { root.st = JSON.parse(data["stdout"]) } catch (e) { console.warn("tsvpn: bad status output", e) }
            } else {
                root.busy = false
                root.refresh()
            }
        }
    }

    Timer {
        interval: 5000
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

        Item { Layout.fillHeight: true }

        RowLayout {
            Layout.fillWidth: true
            enabled: !root.busy
            PlasmaComponents3.Button {
                text: root.st && root.st.vpn.connected ? "Disconnect VPN" : "Connect VPN"
                onClicked: root.act(root.st && root.st.vpn.connected ? "vpn-disconnect" : "vpn-connect")
            }
            PlasmaComponents3.Button {
                text: root.st && root.st.tailscale.state === "Running" ? "Tailscale off" : "Tailscale on"
                onClicked: root.act(root.st && root.st.tailscale.state === "Running" ? "ts-down" : "ts-up")
            }
            Item { Layout.fillWidth: true }
            PlasmaComponents3.ToolButton {
                readonly property bool trusted: !!(root.st && root.st.network.trusted)
                visible: !!(root.st && root.st.network.connected)
                icon.name: trusted ? "security-medium" : "security-high"
                checkable: true
                checked: trusted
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
                icon.name: "view-refresh"
                PlasmaComponents3.ToolTip.text: "Refresh now"
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: root.refresh()
            }
        }
    }
}
