import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: editor
    property var viewState
    property bool annotationMode: true
    property string promptText: ""
    property string className: "object"
    readonly property int selectedBox: viewer.selectedBox
    function deleteSelectedBox() { if (viewer.selectedBox >= 0) backend.deleteBox(viewer.selectedBox) }
    signal backRequested()
    spacing: 12
    RowLayout {
        Layout.fillWidth: true
        ActionButton {
            objectName: "reviewBack"
            iconName: "arrow_back"; text: "Back to all images"; iconOnly: true
            onClicked: editor.backRequested()
        }
        Label { text: editor.viewState.current.original_filename || editor.viewState.current.filename || "Image"; font.pixelSize: 18; elide: Text.ElideMiddle; Layout.fillWidth: true }
    }
    RowLayout {
        Layout.fillWidth: true; Layout.fillHeight: true
        spacing: 16
        ColumnLayout {
            Layout.preferredWidth: 170; Layout.fillHeight: true
            Label { text: "Images · " + editor.viewState.visibleCount; font.bold: true }
            ListView {
                id: thumbnails
                objectName: editor.annotationMode ? "editorThumbnails" : "reviewThumbnails"
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 6
                model: backend.imagesModel
                currentIndex: editor.viewState.visibleIndex
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var imageData
                    required property int index
                    width: ListView.view.width; height: 136
                    highlighted: editor.viewState.current.id === imageData.id
                    onClicked: backend.select(imageData.dataset_index)
                    contentItem: ColumnLayout {
                        Item {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            Image { source: imageData.url; anchors.fill: parent; fillMode: Image.PreserveAspectFit; asynchronous: true }
                            Row {
                                anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 3; spacing: 4
                                SplitBadge { split: imageData.split || "train" }
                                AnnotationBadge { boxCount: imageData.box_count }
                            }
                        }
                        Label { text: imageData.display_name; elide: Text.ElideRight; Layout.fillWidth: true }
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
                    checkable: true; checked: !viewer.adding && !viewer.panning && viewer.samTool === ""
                    onClicked: { viewer.adding = false; viewer.panning = false; viewer.samTool = "" }
                }
                ActionButton {
                    objectName: "addBox"; visible: editor.annotationMode
                    iconName: "add_box"; text: "Add Box"; iconOnly: true
                    checkable: true; checked: viewer.adding
                    enabled: editor.viewState.index >= 0
                    onClicked: { viewer.adding = !viewer.adding; viewer.panning = false; viewer.samTool = ""; viewer.selectedBox = -1 }
                }
                ActionButton {
                    objectName: "samClick"; iconName: "touch_app"; text: "SAM 3: click an object"; iconOnly: true
                    checkable: true; checked: viewer.samTool === "point"; enabled: editor.viewState.index >= 0
                    onClicked: { viewer.samTool = viewer.samTool === "point" ? "" : "point"; viewer.adding = false; viewer.panning = false; viewer.selectedBox = -1 }
                }
                ActionButton {
                    objectName: "samExample"; iconName: "select_all"; text: "SAM 3: draw a positive example"; iconOnly: true
                    checkable: true; checked: viewer.samTool === "example"; enabled: editor.viewState.index >= 0
                    onClicked: { viewer.samTool = viewer.samTool === "example" ? "" : "example"; viewer.adding = false; viewer.panning = false; viewer.selectedBox = -1 }
                }
                ActionButton {
                    objectName: "panImage"; iconName: "pan_tool"; text: "Pan image"; iconOnly: true
                    checkable: true; checked: viewer.panning
                    onClicked: { viewer.panning = !viewer.panning; if (viewer.panning) { viewer.adding = false; viewer.samTool = "" } }
                }
                ActionButton { objectName: "deleteBox"; visible: editor.annotationMode; iconName: "delete"; text: "Delete Box (Del)"; iconOnly: true; enabled: viewer.selectedBox >= 0; onClicked: editor.deleteSelectedBox() }
                ActionButton { objectName: "undo"; visible: editor.annotationMode; iconName: "undo"; text: "Undo"; iconOnly: true; enabled: editor.viewState.canUndo; onClicked: backend.undo() }
                ActionButton { objectName: "redo"; visible: editor.annotationMode; iconName: "redo"; text: "Redo"; iconOnly: true; enabled: editor.viewState.canRedo; onClicked: backend.redo() }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: viewer.samTool === "point" ? "Click an object to add its box" : viewer.samTool === "example" ? "Draw around one example to find similar objects" : "Drag handles to resize · Ctrl+scroll to zoom"; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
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
                onBoxCommitted: function(boxId, x, y, width, height, color) { backend.saveBox(boxId, x, y, width, height, color, editor.className) }
                onPointRequested: function(x, y) { backend.samClick(x, y, editor.className) }
                onExampleRequested: function(x, y, width, height) { backend.samExample(x, y, width, height, editor.promptText, editor.className) }
            }
            RowLayout {
                ActionButton { objectName: "previousImage"; text: "Previous"; iconName: "arrow_back"; enabled: editor.viewState.visibleIndex > 0; onClicked: backend.selectVisible(editor.viewState.visibleIndex-1) }
                Label { text: editor.viewState.visibleIndex >= 0 ? (editor.viewState.visibleIndex+1) + " / " + editor.viewState.visibleCount : "Outside filters"; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter }
                ActionButton { objectName: "nextImage"; text: "Next"; iconName: "arrow_forward"; enabled: editor.viewState.visibleCount > 0 && editor.viewState.visibleIndex < editor.viewState.visibleCount-1; onClicked: backend.selectVisible(editor.viewState.visibleIndex+1) }
            }
        }
        ColumnLayout {
            Layout.preferredWidth: 230; Layout.fillHeight: true
            Label { text: "Image metadata"; font.bold: true; font.pixelSize: 18 }
            ScrollView {
                Layout.fillWidth: true; Layout.fillHeight: true
                TextArea {
                    objectName: "imageMetadata"
                    readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                    text: editor.viewState.current.filename ?
                        editor.viewState.current.filename + "\n\n" + editor.viewState.current.width + " × " + editor.viewState.current.height + " px\n" +
                        (editor.annotationMode ? editor.viewState.boxes.length + " boxes · " + editor.viewState.categoryName + "\n\n" : "\n") +
                        "Split: " + (editor.viewState.current.split === "valid" ? "Valid" : editor.viewState.current.split === "test" ? "Test" : "Train") + "\n\n" +
                        "Queries\n" + (editor.viewState.current.queries || []).join("\n") +
                        (editor.viewState.current.original_path ? "\n\nOriginal file\n" + editor.viewState.current.original_path : "") +
                        "\n\nSource page\n" + (editor.viewState.current.landing_page_url || "Unavailable") +
                        "\n\nCreator\n" + (editor.viewState.current.creator || "Unavailable") +
                        "\n\nSource\n" + (editor.viewState.current.source || "Unavailable") +
                        "\n\nLicense\n" + (editor.viewState.current.license || "Unavailable") + " " + (editor.viewState.current.license_version || "") + "\n" + (editor.viewState.current.license_url || "") : "Select an image"
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "finished"; visible: editor.annotationMode; text: "Finished"; iconName: "check"; onClicked: backend.navigate("manage") }
            }
        }
    }
}
