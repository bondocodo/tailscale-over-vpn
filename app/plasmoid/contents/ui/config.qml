import QtQuick
import QtQuick.Layouts
import org.kde.kcmutils as KCMUtils
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PlasmaComponents3

// Configure page shown by Plasma's "Configure …" dialog for the widget.
// cf. tsvpn: plasma applies cfg_* properties to the General group (config/main.xml)
KCMUtils.SimpleKCM {
    id: page

    property alias cfg_translucency: opacitySlider.value
    property alias cfg_refreshInterval: intervalSpin.value

    Kirigami.FormLayout {
        twinFormLabels: true

        RowLayout {
            Kirigami.FormData.label: "Translucency:"

            PlasmaComponents3.Slider {
                id: opacitySlider
                Layout.preferredWidth: Kirigami.Units.gridUnit * 12
                from: 30
                to: 100
                stepSize: 5
                snapMode: PlasmaComponents3.Slider.SnapAlways
            }
            PlasmaComponents3.Label {
                text: opacitySlider.value + " %"
                Layout.preferredWidth: Kirigami.Units.gridUnit * 4
            }
        }

        PlasmaComponents3.SpinBox {
            id: intervalSpin
            Kirigami.FormData.label: "Refresh every:"
            from: 2
            to: 60
            stepSize: 1
            editable: true
        }
    }
}
