import QtQuick
import QtQuick.Controls

Rectangle {
    property int boxCount: 0
    implicitWidth: caption.implicitWidth + 14
    implicitHeight: 23
    radius: 4
    color: "#263b50"
    Accessible.name: boxCount + " annotation boxes"
    Label {
        id: caption
        anchors.centerIn: parent
        text: boxCount + (boxCount === 1 ? " box" : " boxes")
        color: "white"
        font.pixelSize: 11
        font.bold: true
    }
}
