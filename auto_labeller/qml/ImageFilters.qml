import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: filters
    property var viewState
    readonly property var settings: viewState.imageView
    function apply(sort, descending, split, minimum, maximum, search) {
        backend.setImageView(sort, descending, split, minimum, maximum, search)
    }
    RowLayout {
        Layout.fillWidth: true
        Label { text: "Sort" }
        ComboBox {
            objectName: "imageSort"
            Layout.preferredWidth: 175
            model: ["Date added", "Alphabetical", "Number of boxes", "Resolution"]
            currentIndex: ["added", "name", "boxes", "resolution"].indexOf(filters.settings.sort)
            onActivated: filters.apply(["added", "name", "boxes", "resolution"][currentIndex], filters.settings.descending, filters.settings.split, filters.settings.minimum, filters.settings.maximum, filters.settings.search)
        }
        ComboBox {
            objectName: "imageSortDirection"
            Layout.preferredWidth: 140
            model: ["Ascending", "Descending"]
            currentIndex: filters.settings.descending ? 1 : 0
            onActivated: filters.apply(filters.settings.sort, currentIndex === 1, filters.settings.split, filters.settings.minimum, filters.settings.maximum, filters.settings.search)
        }
        TextField {
            objectName: "imageSearch"
            Layout.fillWidth: true
            placeholderText: "Search filename, query, creator or source"
            text: filters.settings.search
            onTextEdited: filters.apply(filters.settings.sort, filters.settings.descending, filters.settings.split, filters.settings.minimum, filters.settings.maximum, text)
        }
        Button { objectName: "resetImageFilters"; text: "Reset"; onClicked: backend.resetImageView() }
    }
    RowLayout {
        Layout.fillWidth: true
        Label { text: "Split" }
        ComboBox {
            objectName: "imageSplitFilter"
            Layout.preferredWidth: 140
            model: ["All splits", "Train", "Valid", "Test"]
            currentIndex: ["all", "train", "valid", "test"].indexOf(filters.settings.split)
            onActivated: filters.apply(filters.settings.sort, filters.settings.descending, ["all", "train", "valid", "test"][currentIndex], filters.settings.minimum, filters.settings.maximum, filters.settings.search)
        }
        Label { text: "Boxes" }
        RangeSlider {
            id: counts
            objectName: "annotationRange"
            Layout.fillWidth: true
            Layout.minimumWidth: 140
            from: 0
            to: Math.max(1, filters.viewState.maxBoxCount, filters.settings.minimum, filters.settings.maximum)
            stepSize: 1
            snapMode: RangeSlider.SnapAlways
            first.value: filters.settings.minimum
            second.value: filters.settings.maximum < 0 ? to : filters.settings.maximum
            first.onMoved: filters.apply(filters.settings.sort, filters.settings.descending, filters.settings.split, Math.round(first.value), filters.settings.maximum, filters.settings.search)
            second.onMoved: filters.apply(filters.settings.sort, filters.settings.descending, filters.settings.split, filters.settings.minimum, Math.round(second.value) === to ? -1 : Math.round(second.value), filters.settings.search)
            first.handle.objectName: "minimumBoxHandle"
            second.handle.objectName: "maximumBoxHandle"
            first.handle.Accessible.name: "Minimum annotation count"
            second.handle.Accessible.name: "Maximum annotation count"
        }
        Label {
            objectName: "annotationRangeLabel"
            text: filters.settings.maximum < 0 && filters.settings.minimum > 0 ? filters.settings.minimum + "+ boxes" : filters.settings.minimum + " – " + (filters.settings.maximum < 0 ? filters.viewState.maxBoxCount : filters.settings.maximum) + " boxes"
            Layout.preferredWidth: 90
        }
        Label { objectName: "visibleImagesCount"; text: filters.viewState.visibleCount + " / " + filters.viewState.images.length + " shown" }
        Button { objectName: "selectShownImages"; text: "Select shown"; enabled: filters.viewState.visibleCount > 0; onClicked: backend.selectShown() }
    }
}
