import QtQuick
import QtQuick.Controls

Button {
    id: control
    property string iconName
    property bool iconOnly: false
    icon.source: iconName ? "../assets/icons/" + iconName + ".svg" : ""
    icon.width: 24
    icon.height: 24
    display: iconOnly ? AbstractButton.IconOnly : AbstractButton.TextBesideIcon
    Accessible.name: text
    ToolTip.visible: hovered && iconOnly
    ToolTip.text: text
}
