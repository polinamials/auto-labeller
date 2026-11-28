import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: editor
    property var viewState
    property bool annotationMode: true
    signal deleteImageRequested()
    signal backRequested()
    spacing: 12
    RowLayout {
        Layout.fillWidth: true
        ActionButton {
            objectName: "reviewBack"
            visible: !editor.annotationMode
            iconName: "arrow_back"; text: "Back to all images"; iconOnly: true
            onClicked: editor.backRequested()
        }
        Label { text: editor.annotationMode ? "Annotation Editor" : "Review Image"; font.pixelSize: 26; font.bold: true; Layout.fillWidth: true }
    }
    RowLayout {
        Layout.fillWidth: true; Layout.fillHeight: true
        spacing: 16
        ColumnLayout {
            Layout.preferredWidth: 170; Layout.fillHeight: true
            Label { text: "Images · " + editor.viewState.images.length; font.bold: true }
            ListView {
                id: thumbnails
                objectName: editor.annotationMode ? "editorThumbnails" : "reviewThumbnails"
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 6
                model: backend.imagesModel
                currentIndex: editor.viewState.index
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var imageData
                    required property int index
                    width: ListView.view.width; height: 136
                    highlighted: editor.viewState.index === index
                    onClicked: backend.select(index)
                    contentItem: ColumnLayout {
                        Image { source: imageData.url; Layout.fillWidth: true; Layout.fillHeight: true; fillMode: Image.PreserveAspectFit; asynchronous: true }
                        Label { text: editor.annotationMode ? imageData.box_count + " boxes" : imageData.primary_query; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton {
                    objectName: "selectBox"; visible: editor.annotationMode
                    iconName: "near_me"; text: "Select boxes"; iconOnly: true
                    checkable: true; checked: !viewer.adding && !viewer.panning
                    onClicked: { viewer.adding = false; viewer.panning = false }
                }
                ActionButton {
                    objectName: "addBox"; visible: editor.annotationMode
                    iconName: "add_box"; text: "Add Box"; iconOnly: true
                    checkable: true; checked: viewer.adding
                    enabled: editor.viewState.index >= 0
                    onClicked: { viewer.adding = !viewer.adding; viewer.panning = false; viewer.selectedBox = -1 }
                }
                ActionButton {
                    objectName: "panImage"; iconName: "pan_tool"; text: "Pan image"; iconOnly: true
                    checkable: true; checked: viewer.panning
                    onClicked: { viewer.panning = !viewer.panning; if (viewer.panning) viewer.adding = false }
                }
                ActionButton { objectName: "deleteBox"; visible: editor.annotationMode; iconName: "delete"; text: "Delete Box"; iconOnly: true; enabled: viewer.selectedBox >= 0; onClicked: backend.deleteBox(viewer.selectedBox) }
                ActionButton { objectName: "undo"; visible: editor.annotationMode; iconName: "undo"; text: "Undo"; iconOnly: true; enabled: editor.viewState.canUndo; onClicked: backend.undo() }
                ActionButton { objectName: "redo"; visible: editor.annotationMode; iconName: "redo"; text: "Redo"; iconOnly: true; enabled: editor.viewState.canRedo; onClicked: backend.redo() }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: editor.annotationMode ? "Drag handles to resize · Ctrl+scroll to zoom" : "Ctrl+scroll or pinch to zoom · drag to pan"; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
                ActionButton { objectName: "zoomOut"; iconName: "zoom_out"; text: "Zoom out"; iconOnly: true; enabled: viewer.zoom > 1; onClicked: viewer.zoomOut() }
                Label { text: Math.round(viewer.zoom * 100) + "%"; Layout.preferredWidth: 42; horizontalAlignment: Text.AlignHCenter }
                ActionButton { objectName: "zoomIn"; iconName: "zoom_in"; text: "Zoom in"; iconOnly: true; enabled: editor.viewState.index >= 0 && viewer.zoom < 8; onClicked: viewer.zoomIn() }
                ActionButton { objectName: "zoomFit"; iconName: "fit_screen"; text: "Fit image"; iconOnly: true; enabled: editor.viewState.index >= 0; onClicked: viewer.fit() }
            }
            ImageViewer {
                id: viewer
                Layout.fillWidth: true; Layout.fillHeight: true
                annotationMode: editor.annotationMode
                currentImage: editor.viewState.current
                boxes: editor.annotationMode ? editor.viewState.boxes : []
                nextBoxColor: editor.viewState.nextBoxColor
                onBoxCommitted: function(boxId, x, y, width, height, color) { backend.saveBox(boxId, x, y, width, height, color) }
            }
            RowLayout {
                ActionButton { objectName: "previousImage"; text: "Previous"; iconName: "arrow_back"; enabled: editor.viewState.index > 0; onClicked: backend.select(editor.viewState.index-1) }
                Label { text: editor.viewState.index >= 0 ? (editor.viewState.index+1) + " / " + editor.viewState.images.length : "0 / 0"; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter }
                ActionButton { objectName: "nextImage"; text: "Next"; iconName: "arrow_forward"; enabled: editor.viewState.index >= 0 && editor.viewState.index < editor.viewState.images.length-1; onClicked: backend.select(editor.viewState.index+1) }
            }
        }
        ColumnLayout {
            Layout.preferredWidth: 230; Layout.fillHeight: true
            Label { text: "Image metadata"; font.bold: true; font.pixelSize: 18 }
            ScrollView {
                Layout.fillWidth: true; Layout.fillHeight: true
                TextArea {
                    readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                    text: editor.viewState.current.filename ?
                        editor.viewState.current.filename + "\n\n" + editor.viewState.current.width + " × " + editor.viewState.current.height + " px\n" +
                        (editor.annotationMode ? editor.viewState.boxes.length + " boxes · " + editor.viewState.categoryName + "\n\n" : "\n") +
                        "Queries\n" + editor.viewState.current.queries.join("\n") +
                        "\n\nSource page\n" + (editor.viewState.current.landing_page_url || "Unavailable") +
                        "\n\nCreator\n" + (editor.viewState.current.creator || "Unavailable") +
                        "\n\nSource\n" + (editor.viewState.current.source || "Unavailable") +
                        "\n\nLicense\n" + (editor.viewState.current.license || "Unavailable") + " " + (editor.viewState.current.license_version || "") + "\n" + (editor.viewState.current.license_url || "") : "Select an image"
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "editorDeleteImage"; text: "Delete Image"; iconName: "delete"; iconOnly: true; enabled: editor.viewState.index >= 0; onClicked: editor.deleteImageRequested() }
                ActionButton { objectName: "finished"; visible: editor.annotationMode; text: "Finished"; iconName: "check"; onClicked: backend.navigate("manage") }
            }
        }
    }
}
