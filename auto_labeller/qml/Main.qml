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
    property real savedReviewY: 0
    property int formRevision: -1
    property string selectionKey: s.selectedIndices.join(",")
    onSelectionKeyChanged: labelScope.currentIndex = 0
    onReviewDetailChanged: labelScope.currentIndex = 0
    onClosing: function(close) { close.accepted = !s.busy }
    Connections {
        target: backend
        function onChanged() {
            if (win.s.page !== "workspace" || win.s.images.length === 0) win.reviewDetail = false
            if (win.s.page === "collect" && win.formRevision !== win.s.collectionRevision) {
                datasetName.text = win.s.collectionName
                saveFolder.text = win.s.collectionRoot
                win.formRevision = win.s.collectionRevision
            }
        }
    }
    function requestDelete(selection) {
        savedReviewY = reviewGrid.contentY - reviewGrid.originY
        if (selection) backend.deleteSelectedImages()
        else backend.deleteImage()
        restoreReviewScroll()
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
    FolderDialog {
        id: localFolderDialog
        title: "Select folder containing images"
        onAccepted: localFolder.text = backend.localPath(selectedFolder.toString())
    }
    readonly property bool editingText: activeFocusItem !== null && activeFocusItem.cursorPosition !== undefined && !activeFocusItem.readOnly
    Shortcut {
        sequence: "Del"; autoRepeat: false
        enabled: win.s.page === "workspace" && !win.s.busy && !win.editingText && !splitDialog.visible && !splitMenu.visible
        onActivated: {
            if (win.reviewDetail && detailLoader.item && detailLoader.item.selectedBox >= 0)
                detailLoader.item.deleteSelectedBox()
            else win.requestDelete(!win.reviewDetail)
        }
    }
    Dialog {
        id: splitDialog; objectName: "autoSplitDialog"
        Material.elevation: 0
        anchors.centerIn: parent
        title: "Automatically split dataset"; modal: true; width: 540
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: ColumnLayout {
            spacing: 12
            Label { text: "Assign all " + win.s.images.length + " images. Existing annotations move with each image."; Layout.fillWidth: true; wrapMode: Text.Wrap }
            ComboBox {
                id: splitMode; objectName: "splitMode"; Layout.fillWidth: true
                model: ["Ratios / percentages", "Exact image counts"]
                onActivated: {
                    splitTrain.text = currentIndex === 0 ? "80" : String(win.s.images.length)
                    splitValid.text = currentIndex === 0 ? "10" : "0"
                    splitTest.text = currentIndex === 0 ? "10" : "0"
                }
            }
            GridLayout {
                columns: 3; Layout.fillWidth: true
                SplitBadge { split: "train" }
                SplitBadge { split: "valid" }
                SplitBadge { split: "test" }
                TextField { id: splitTrain; objectName: "splitTrain"; text: "80"; Layout.fillWidth: true; validator: DoubleValidator { bottom: 0; locale: "C" } }
                TextField { id: splitValid; objectName: "splitValid"; text: "10"; Layout.fillWidth: true; validator: DoubleValidator { bottom: 0; locale: "C" } }
                TextField { id: splitTest; objectName: "splitTest"; text: "10"; Layout.fillWidth: true; validator: DoubleValidator { bottom: 0; locale: "C" } }
            }
            Label { text: splitMode.currentIndex === 0 ? "Values are relative weights: 80 / 10 / 10 or 0.8 / 0.1 / 0.1. Counts are rounded to use every image." : "Enter whole numbers adding up to " + win.s.images.length + "."; wrapMode: Text.Wrap; Layout.fillWidth: true }
            RowLayout {
                Label { text: "Shuffle seed" }
                TextField { id: splitSeed; objectName: "splitSeed"; text: "42"; Layout.fillWidth: true; validator: IntValidator { bottom: 0 } }
            }
        }
        onAccepted: backend.autoSplit(splitMode.currentIndex === 0 ? "ratios" : "counts", splitTrain.text, splitValid.text, splitTest.text, splitSeed.text)
    }
    header: ToolBar {
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 16; anchors.rightMargin: 20
            ActionButton { objectName: "homeButton"; iconName: "home"; text: "Home"; iconOnly: true; enabled: !win.s.busy; onClicked: backend.navigate("main") }
            ActionButton { objectName: "headerNewDataset"; iconName: "add"; text: "New dataset"; iconOnly: true; enabled: !win.s.busy; onClicked: backend.navigate("collect") }
            ActionButton { objectName: "headerManageDatasets"; iconName: "photo_library"; text: "Manage datasets"; iconOnly: true; enabled: !win.s.busy; onClicked: backend.navigate("manage") }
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
        currentIndex: ["main", "collect", "workspace", "manage"].indexOf(win.s.page)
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
            enabled: !win.s.busy
            Label { text: win.s.appendMode ? "Add images to " + win.s.collectionName : "New Dataset"; font.pixelSize: 28; font.bold: true }
            GridLayout {
                columns: 3; Layout.fillWidth: true
                Label { text: "Dataset name" }
                TextField { id: datasetName; objectName: "datasetName"; Layout.columnSpan: 2; Layout.fillWidth: true; enabled: !win.s.appendMode; placeholderText: "My image dataset" }
                Label { text: "Dataset save folder" }
                TextField { id: saveFolder; objectName: "saveFolder"; Layout.fillWidth: true; enabled: !win.s.appendMode; placeholderText: "Separate folder for this dataset" }
                ActionButton { text: "Browse"; iconName: "folder_open"; enabled: !win.s.appendMode; onClicked: folderDialog.open() }
            }
            Label { text: "Image sources · choose either or both"; font.bold: true }
            CheckBox { id: useLocal; objectName: "useLocalImages"; text: "Saved images from a folder" }
            RowLayout {
                visible: useLocal.checked; Layout.fillWidth: true
                TextField { id: localFolder; objectName: "localImageFolder"; Layout.fillWidth: true; placeholderText: "Folder containing images (includes subfolders)" }
                ActionButton { text: "Browse"; iconName: "folder_open"; onClicked: localFolderDialog.open() }
            }
            CheckBox { id: useWeb; objectName: "useOpenverse"; text: "Fetch images from Openverse"; checked: true }
            RowLayout {
                visible: useWeb.checked; Layout.fillWidth: true
                Label { text: "Number to fetch" }
                TextField { id: imageCount; objectName: "imageCount"; Layout.preferredWidth: 100; text: "10"; validator: IntValidator { bottom: 1 } }
                Label { text: "Queries · one per line"; Layout.fillWidth: true }
            }
            ScrollView {
                visible: useWeb.checked; Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 80
                TextArea { id: queries; objectName: "queries"; placeholderText: "red apple\ngreen apple"; wrapMode: TextEdit.Wrap }
            }
            Item { visible: !useWeb.checked; Layout.fillHeight: true }
            Label { text: "Images are copied into the dataset. Adding images preserves existing images and annotations; duplicates are skipped."; wrapMode: Text.Wrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "cancelCollection"; text: "Back"; iconName: "arrow_back"; onClicked: backend.cancelCollection() }
                ActionButton {
                    objectName: "searchButton"; text: win.s.appendMode ? "Add Images" : "Load Images"; iconName: "add"
                    enabled: (useWeb.checked || useLocal.checked) && datasetName.text.trim().length > 0 && saveFolder.text.trim().length > 0
                    onClicked: backend.importImages(datasetName.text, imageCount.text, saveFolder.text, queries.text, localFolder.text, useWeb.checked, useLocal.checked)
                }
            }
        }
        ColumnLayout {
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Label { text: "Images & annotations · " + win.s.images.length; font.pixelSize: 26; font.bold: true; Layout.fillWidth: true; Layout.minimumWidth: 100; elide: Text.ElideRight }
                Label { visible: !win.reviewDetail; text: win.s.selectedCount + " selected" }
                ActionButton {
                    id: splitButton; objectName: "changeSplit"; text: "Change split"; iconName: "folder_open"
                    enabled: !win.s.busy && (win.reviewDetail ? win.s.index >= 0 : win.s.selectedCount > 0)
                    onClicked: splitMenu.open()
                    Menu {
                        id: splitMenu; y: splitButton.height
                        MenuItem { objectName: "moveToTrain"; text: "Train"; onTriggered: backend.setSplit("train", win.reviewDetail ? "current" : "selected") }
                        MenuItem { objectName: "moveToValid"; text: "Valid"; onTriggered: backend.setSplit("valid", win.reviewDetail ? "current" : "selected") }
                        MenuItem { objectName: "moveToTest"; text: "Test"; onTriggered: backend.setSplit("test", win.reviewDetail ? "current" : "selected") }
                    }
                }
                ActionButton { objectName: "autoSplit"; text: "Auto split"; iconName: "grid_view"; enabled: !win.s.busy && win.s.images.length > 0; onClicked: splitDialog.open() }
                ActionButton { objectName: "addMoreImages"; text: "Add Images"; iconName: "add"; enabled: !win.s.busy; onClicked: backend.addMoreImages() }
                ActionButton { objectName: "reviewDelete"; text: win.reviewDetail ? "Delete this image (Del)" : "Delete selected images (Del)"; iconName: "delete"; iconOnly: true; enabled: !win.s.busy && (win.reviewDetail ? win.s.index >= 0 : win.s.selectedCount > 0); onClicked: win.requestDelete(!win.reviewDetail) }
            }
            GridLayout {
                Layout.fillWidth: true; columns: 5; enabled: !win.s.busy
                Label { text: "Object class" }
                TextField { id: objectClass; objectName: "objectClass"; Layout.preferredWidth: 125; text: win.s.categoryName; placeholderText: "e.g. apple" }
                TextField { id: prompts; objectName: "samPrompts"; Layout.fillWidth: true; placeholderText: "SAM 3 prompts, comma-separated (e.g. apple, red apple)" }
                ComboBox {
                    id: labelScope; objectName: "labelScope"; Layout.preferredWidth: 180
                    model: win.reviewDetail ? ["This image", "All images (" + win.s.images.length + ")"] : win.s.selectedCount > 0 ? ["Selected (" + win.s.selectedCount + ")", "All images (" + win.s.images.length + ")"] : ["Shown images (" + win.s.visibleCount + ")", "All images (" + win.s.images.length + ")"]
                    property string scope: currentIndex === 1 ? "all" : win.reviewDetail ? "current" : win.s.selectedCount > 0 ? "selected" : "visible"
                }
                ActionButton { objectName: "autoLabel"; text: "Auto-label"; iconName: "auto_awesome"; enabled: win.s.images.length > 0 && prompts.text.trim().length > 0 && objectClass.text.trim().length > 0; onClicked: backend.autoLabel(prompts.text, objectClass.text, labelScope.scope) }
            }
            RowLayout {
                SplitBadge { split: "train" }
                Label { text: win.s.splitCounts.train }
                SplitBadge { split: "valid" }
                Label { text: win.s.splitCounts.valid }
                SplitBadge { split: "test" }
                Label { text: win.s.splitCounts.test }
                Item { Layout.fillWidth: true }
            }
            Label { text: win.reviewDetail ? "Auto-label replaces boxes for the chosen scope. Click and example tools add boxes to the open image." : "Ctrl+click to select multiple · Shift+click for a range · Double-click to edit · Auto-label replaces boxes only for the chosen scope"; wrapMode: Text.Wrap; Layout.fillWidth: true; font.pixelSize: 12 }
            ImageFilters { viewState: win.s; visible: !win.reviewDetail; enabled: !win.s.busy; Layout.fillWidth: true }
            GridView {
                id: reviewGrid; objectName: "reviewGrid"; visible: !win.reviewDetail
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true; cellWidth: 188; cellHeight: 176
                model: backend.imagesModel; currentIndex: -1
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var imageData
                    required property int index
                    objectName: "reviewTile_" + index
                    width: 182; height: 170; enabled: !win.s.busy; highlighted: imageData.selected
                    contentItem: ColumnLayout {
                        Item {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            Image { anchors.fill: parent; source: imageData.url; fillMode: Image.PreserveAspectFit; asynchronous: true }
                            Row {
                                anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 3; spacing: 4
                                SplitBadge { objectName: "splitTag_" + index; split: imageData.split || "train" }
                                AnnotationBadge { objectName: "annotationTag_" + index; boxCount: imageData.box_count }
                            }
                        }
                        Label { text: imageData.display_name; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: function(mouse) { reviewGrid.forceActiveFocus(); backend.reviewSelect(index, !!(mouse.modifiers & Qt.ControlModifier), !!(mouse.modifiers & Qt.ShiftModifier)) }
                        onDoubleClicked: { reviewGrid.forceActiveFocus(); backend.select(imageData.dataset_index); win.savedReviewY = reviewGrid.contentY - reviewGrid.originY; win.reviewDetail = true }
                    }
                }
                Label { anchors.centerIn: parent; visible: win.s.visibleCount === 0; text: win.s.images.length === 0 ? "No images yet · use Add Images" : "No images match these filters · try Reset" }
            }
            Loader {
                id: detailLoader
                Layout.fillWidth: true; Layout.fillHeight: true; visible: win.reviewDetail
                active: win.s.page === "workspace" && win.reviewDetail
                sourceComponent: Editor {
                    viewState: win.s; annotationMode: true; promptText: prompts.text; className: objectClass.text; enabled: !win.s.busy
                    onBackRequested: { win.reviewDetail = false; win.restoreReviewScroll() }
                }
            }
        }
        ColumnLayout {
            Label { text: "Manage Datasets"; font.pixelSize: 28; font.bold: true }
            Label { text: "Open a dataset to view images and edit annotations." }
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
                Label { anchors.centerIn: parent; visible: win.s.cards.length === 0; text: "No datasets yet" }
            }
        }
    }
}
