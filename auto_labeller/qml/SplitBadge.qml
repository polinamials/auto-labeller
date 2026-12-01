import QtQuick
import QtQuick.Controls

Rectangle {
    id: badge
    property string split: "train"
    readonly property string label: split === "valid" ? "Valid" : split === "test" ? "Test" : "Train"
    implicitWidth: caption.implicitWidth + 14
    implicitHeight: 23
    radius: 4
    color: split === "valid" ? "#7b1fa2" : split === "test" ? "#2e7d32" : "#c62828"
    Accessible.name: label + " split"
    Label { id: caption; anchors.centerIn: parent; text: badge.label; color: "white"; font.pixelSize: 11; font.bold: true }
}
