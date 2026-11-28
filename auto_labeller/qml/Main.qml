import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Dialogs
import QtQuick.Layouts

ApplicationWindow {
    id: win
    objectName: "mainWindow"
    width: 1280; height: 850
    minimumWidth: 980; minimumHeight: 700
    visible: true
    title: "Dataset Auto-Labeler"
    Material.theme: Material.System
    Material.accent: Material.Teal
    property var s: backend.state
    property bool reviewDetail: false
    property bool deletingSelection: false
    property real savedReviewY: 0
    onClosing: function(close) { close.accepted = !s.busy }
    Connections {
        target: backend
        function onChanged() { if (win.s.page !== "review") win.reviewDetail = false }
    }
    function requestDelete(selection) {
        deletingSelection = selection
        savedReviewY = reviewGrid.contentY - reviewGrid.originY
        deleteDialog.open()
    }
    function restoreReviewScroll() {
        Qt.callLater(function() {
            reviewGrid.forceLayout()
            reviewGrid.contentY = reviewGrid.originY + Math.max(0, Math.min(savedReviewY, Math.max(0, reviewGrid.contentHeight-reviewGrid.height)))
        })
    }
    function dateText(value) {
        return value ? new Date(value).toLocaleString(Qt.locale(), "yyyy-MM-dd HH:mm") : "Unavailable"
    }
    FolderDialog {
        id: folderDialog
        title: "Select dataset folder"
        onAccepted: saveFolder.text = backend.localPath(selectedFolder.toString())
    }
    Dialog {
        id: deleteDialog
        objectName: "deleteImageDialog"
        anchors.centerIn: parent
        width: 500
        modal: true
        title: win.deletingSelection && win.s.selectedCount > 1 ? "Delete " + win.s.selectedCount + " images?" : "Delete image?"
        standardButtons: Dialog.Yes | Dialog.No
        Label {
            width: 440; wrapMode: Text.Wrap
            text: win.deletingSelection && win.s.selectedCount > 1
                ? "Are you sure you want to delete these " + win.s.selectedCount + " images? Their metadata entries and any annotations will be removed as well."
                : "Are you sure you want to delete this image? Its entry will be removed from the metadata file as well."
        }
        onAccepted: {
            if (win.deletingSelection) backend.deleteSelectedImages()
            else backend.deleteImage()
            win.restoreReviewScroll()
        }
    }
    header: ToolBar {
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 16; anchors.rightMargin: 20
            ActionButton { objectName: "homeButton"; iconName: "home"; text: "Home"; iconOnly: true; enabled: !win.s.busy; onClicked: backend.navigate("main") }
            Item { Layout.fillWidth: true }
            Label { visible: win.s.stub; text: "STUB INFERENCE"; color: Material.color(Material.Orange) }
        }
    }
    footer: Pane {
        ColumnLayout {
            anchors.fill: parent
            ProgressBar { Layout.fillWidth: true; visible: win.s.busy; indeterminate: true }
            Label { Layout.fillWidth: true; text: win.s.status; wrapMode: Text.Wrap }
            Label { objectName: "errorMessage"; Layout.fillWidth: true; visible: text.length > 0; text: win.s.error; color: Material.color(Material.Red); wrapMode: Text.Wrap }
        }
    }
    StackLayout {
        anchors.fill: parent; anchors.margins: 24
        currentIndex: ["main", "collect", "review", "editor", "manage"].indexOf(win.s.page)
        Item {
            ColumnLayout {
                anchors.centerIn: parent; spacing: 24
                Label { text: "Dataset Auto-Labeler"; font.pixelSize: 32; font.bold: true }
                Label { text: "Collect images, label objects, and refine your dataset." }
                ActionButton { objectName: "newDataset"; text: "New Dataset"; iconName: "add"; Layout.fillWidth: true; onClicked: backend.navigate("collect") }
                ActionButton { objectName: "manageDatasets"; text: "Manage Datasets"; iconName: "photo_library"; Layout.fillWidth: true; onClicked: backend.navigate("manage") }
            }
        }
        ColumnLayout {
            spacing: 12
            Label { text: "New Dataset"; font.pixelSize: 28; font.bold: true }
            GridLayout {
                columns: 3; Layout.fillWidth: true
                Label { text: "Dataset Name" }
                TextField { id: datasetName; objectName: "datasetName"; Layout.columnSpan: 2; Layout.fillWidth: true; enabled: !win.s.busy; placeholderText: "My image dataset" }
                Label { text: "Number of Images to Fetch" }
                TextField { id: imageCount; objectName: "imageCount"; Layout.columnSpan: 2; Layout.fillWidth: true; text: "10"; validator: IntValidator { bottom: 1 } enabled: !win.s.busy }
                Label { text: "Save Folder" }
                TextField { id: saveFolder; objectName: "saveFolder"; Layout.fillWidth: true; enabled: !win.s.busy; placeholderText: "Dataset directory" }
                ActionButton { text: "Browse"; iconName: "folder_open"; enabled: !win.s.busy; onClicked: folderDialog.open() }
            }
            Label { text: "Openverse Queries · one per line" }
            ScrollView {
                Layout.fillWidth: true; Layout.fillHeight: true
                TextArea { id: queries; objectName: "queries"; placeholderText: "red apple\ngreen apple"; enabled: !win.s.busy; wrapMode: TextEdit.Wrap }
            }
            Label { text: "Searching again replaces this collection after the new images are saved successfully."; wrapMode: Text.Wrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "searchButton"; text: "Search for Images"; iconName: "search"; enabled: !win.s.busy && !win.s.labeled; onClicked: backend.search(datasetName.text, imageCount.text, saveFolder.text, queries.text) }
                ActionButton { objectName: "collectionNext"; text: "Next"; iconName: "arrow_forward"; enabled: !win.s.busy && win.s.images.length > 0; onClicked: backend.navigate("review") }
            }
        }
        ColumnLayout {
            spacing: 12
            RowLayout {
                visible: !win.reviewDetail
                Label { text: "Review Images · " + win.s.images.length; font.pixelSize: 28; font.bold: true; Layout.fillWidth: true }
                Label { text: win.s.selectedCount + " selected" }
                ActionButton { objectName: "reviewDelete"; text: "Delete selected images"; iconName: "delete"; iconOnly: true; enabled: !win.s.busy && win.s.selectedCount > 0; onClicked: win.requestDelete(true) }
            }
            Label { visible: !win.reviewDetail; text: "Ctrl+click to select multiple · Ctrl+Shift+click for a range · Double-click to open"; wrapMode: Text.Wrap; Layout.fillWidth: true }
            GridView {
                id: reviewGrid
                objectName: "reviewGrid"
                visible: !win.reviewDetail
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true; cellWidth: 188; cellHeight: 166
                model: backend.imagesModel
                currentIndex: -1
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var imageData
                    required property int index
                    objectName: "reviewTile_" + index
                    width: 182; height: 160
                    enabled: !win.s.busy
                    highlighted: imageData.selected
                    contentItem: ColumnLayout {
                        Image { source: imageData.url; Layout.fillWidth: true; Layout.fillHeight: true; fillMode: Image.PreserveAspectFit; asynchronous: true }
                        Label { text: imageData.primary_query; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: function(mouse) { backend.reviewSelect(index, !!(mouse.modifiers & Qt.ControlModifier), !!(mouse.modifiers & Qt.ShiftModifier)) }
                        onDoubleClicked: { backend.select(index); win.savedReviewY = reviewGrid.contentY - reviewGrid.originY; win.reviewDetail = true }
                    }
                }
            }
            Loader {
                Layout.fillWidth: true; Layout.fillHeight: true
                visible: win.reviewDetail
                active: win.s.page === "review" && win.reviewDetail
                sourceComponent: Editor {
                    viewState: win.s; annotationMode: false
                    onDeleteImageRequested: win.requestDelete(false)
                    onBackRequested: { win.reviewDetail = false; win.restoreReviewScroll() }
                }
            }
            RowLayout {
                visible: !win.reviewDetail
                Label { text: "Object class" }
                TextField { id: objectClass; objectName: "objectClass"; text: "object"; placeholderText: "e.g. apple"; Layout.fillWidth: true; enabled: !win.s.busy && !win.s.labeled }
            }
            Label { visible: !win.reviewDetail; text: "SAM 3 Prompts · every prompt runs on every image" }
            ScrollView {
                visible: !win.reviewDetail
                Layout.fillWidth: true; Layout.preferredHeight: 90
                TextArea { id: prompts; objectName: "samPrompts"; placeholderText: "apple\nred apple"; enabled: !win.s.busy && !win.s.labeled; wrapMode: TextEdit.Wrap }
            }
            RowLayout {
                visible: !win.reviewDetail
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "autoLabel"; text: "Auto-Label"; iconName: "auto_awesome"; enabled: !win.s.busy && !win.s.labeled && win.s.images.length > 0 && prompts.text.trim().length > 0 && objectClass.text.trim().length > 0; onClicked: backend.autoLabel(prompts.text, objectClass.text) }
                ActionButton { objectName: "labelNext"; text: "Next"; iconName: "arrow_forward"; enabled: !win.s.busy && win.s.labeled; onClicked: backend.navigate("editor") }
            }
        }
        Loader {
            active: win.s.page === "editor"
            sourceComponent: Editor { viewState: win.s; onDeleteImageRequested: win.requestDelete(false) }
        }
        ColumnLayout {
            Label { text: "Manage Datasets"; font.pixelSize: 28; font.bold: true }
            Label { text: "Select a dataset to review its saved annotations." }
            GridView {
                objectName: "datasetCards"
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                cellWidth: 340; cellHeight: 270
                model: win.s.cards
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var modelData
                    objectName: "datasetCard"
                    width: 328; height: 258
                    onClicked: backend.openDataset(modelData.path)
                    contentItem: ColumnLayout {
                        spacing: 8
                        Label { text: modelData.name; font.pixelSize: 20; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
                        RowLayout {
                            objectName: "cardPreviews"
                            Repeater {
                                model: modelData.previews
                                delegate: Image { required property string modelData; source: modelData; Layout.preferredWidth: 90; Layout.preferredHeight: 62; fillMode: Image.PreserveAspectCrop; asynchronous: true }
                            }
                        }
                        Label { text: modelData.count + " images" }
                        Label { text: "Created  " + win.dateText(modelData.created_at); font.pixelSize: 12 }
                        Label { text: "Last edited  " + win.dateText(modelData.updated_at); font.pixelSize: 12 }
                        Label { text: modelData.path; Layout.fillWidth: true; elide: Text.ElideMiddle; font.pixelSize: 12 }
                        Label { text: modelData.available ? "Open dataset →" : "Folder unavailable · click for details" }
                    }
                }
                Label { anchors.centerIn: parent; visible: win.s.cards.length === 0; text: "No labeled datasets yet" }
            }
        }
    }
}
