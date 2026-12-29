import QtQuick

// Shown while Plasma starts. KSplash counts "stage" up to 6.
Rectangle {
    id: root
    property int stage
    color: "#0B0F14"

    Image {
        id: logo
        anchors.centerIn: parent
        width: Math.min(root.width, root.height) * 0.18
        height: width
        sourceSize: Qt.size(width, height)
        source: "file:///usr/share/icons/NEX-Cyber/scalable/apps/nex-start.svg"
    }

    Rectangle {
        anchors { top: logo.bottom; topMargin: logo.height * 0.45; horizontalCenter: parent.horizontalCenter }
        width: logo.width * 1.2
        height: 4
        radius: 2
        color: "#1A2330"

        Rectangle {
            width: parent.width * Math.min(root.stage, 6) / 6
            height: parent.height
            radius: parent.radius
            color: "#00E5FF"
            Behavior on width { NumberAnimation { duration: 250 } }
        }
    }
}
