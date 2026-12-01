import QtQuick
import QtQuick.Controls

Rectangle {
    id: viewer
    objectName: "imageViewer"
    color: "#192126"
    clip: true
    property var currentImage: ({})
    property var boxes: []
    property bool annotationMode: false
    property bool adding: false
    property bool panning: false
    property string samTool: ""
    property int selectedBox: -1
    property real zoom: 1
    property real minimumZoom: 1
    property real maximumZoom: 8
    property real baseScale: Math.min(width / (currentImage.width || 1), height / (currentImage.height || 1))
    property var preview: null
    property string previewColor: "#65e6b4"
    property string nextBoxColor: "#65e6b4"
    property var imageIdentity: currentImage.id
    signal boxCommitted(int boxId, real x, real y, real width, real height, string color)
    signal pointRequested(real x, real y)
    signal exampleRequested(real x, real y, real width, real height)
    onImageIdentityChanged: {
        selectedBox = -1
        preview = null
        fit()
    }
    onWidthChanged: Qt.callLater(clampPan)
    onHeightChanged: Qt.callLater(clampPan)
    onBoxesChanged: {
        if (!boxes.some(a => a.id === selectedBox)) selectedBox = -1
        overlay.requestPaint()
    }
    onSelectedBoxChanged: overlay.requestPaint()

    function fit() {
        zoom = 1
        flick.contentX = 0
        flick.contentY = 0
    }
    function clampPan() {
        flick.contentX = Math.max(0, Math.min(flick.contentX, Math.max(0, flick.contentWidth - flick.width)))
        flick.contentY = Math.max(0, Math.min(flick.contentY, Math.max(0, flick.contentHeight - flick.height)))
    }
    function zoomAt(factor, point) {
        const previous = zoom
        const next = Math.max(minimumZoom, Math.min(maximumZoom, previous * factor))
        if (next === previous || !currentImage.width) return
        const oldLeft = (flick.contentWidth - imageRect.width) / 2
        const oldTop = (flick.contentHeight - imageRect.height) / 2
        const imageX = (flick.contentX + point.x - oldLeft) / imageRect.width
        const imageY = (flick.contentY + point.y - oldTop) / imageRect.height
        zoom = next
        flick.contentX = (flick.contentWidth - imageRect.width) / 2 + imageX * imageRect.width - point.x
        flick.contentY = (flick.contentHeight - imageRect.height) / 2 + imageY * imageRect.height - point.y
        clampPan()
    }
    function zoomIn() { zoomAt(1.25, Qt.point(width / 2, height / 2)) }
    function zoomOut() { zoomAt(1 / 1.25, Qt.point(width / 2, height / 2)) }
    function boxColor(annotation) {
        // Old datasets get a stable pseudo-random hue; new boxes persist their color.
        return annotation.color || Qt.hsla(((annotation.id * 0.61803398875) % 1), 0.78, 0.65, 1)
    }

    Flickable {
        id: flick
        objectName: "imagePan"
        anchors.fill: parent
        contentWidth: Math.max(width, imageRect.width)
        contentHeight: Math.max(height, imageRect.height)
        boundsBehavior: Flickable.StopAtBounds
        interactive: viewer.panning || !viewer.annotationMode
        ScrollBar.horizontal: ScrollBar { policy: viewer.zoom > 1 ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
        ScrollBar.vertical: ScrollBar { policy: viewer.zoom > 1 ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
        Item {
            id: imageRect
            objectName: "renderedImageRect"
            width: (viewer.currentImage.width || 0) * viewer.baseScale * viewer.zoom
            height: (viewer.currentImage.height || 0) * viewer.baseScale * viewer.zoom
            x: (flick.contentWidth - width) / 2
            y: (flick.contentHeight - height) / 2
            property real sx: width / (viewer.currentImage.width || 1)
            property real sy: height / (viewer.currentImage.height || 1)
            Image {
                id: photo
                objectName: "editorImage"
                property bool ready: status === Image.Ready
                anchors.fill: parent
                source: viewer.currentImage.url || ""
                fillMode: Image.Stretch
                asynchronous: true
            }
            Canvas {
                id: overlay
                objectName: "boxOverlay"
                anchors.fill: parent
                visible: viewer.annotationMode
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                function handles(b) {
                    const x = b[0] * imageRect.sx, y = b[1] * imageRect.sy
                    const w = b[2] * imageRect.sx, h = b[3] * imageRect.sy
                    return [[x,y], [x+w/2,y], [x+w,y], [x+w,y+h/2],
                            [x+w,y+h], [x+w/2,y+h], [x,y+h], [x,y+h/2]]
                }
                onPaint: {
                    const ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    function draw(b, color, selected) {
                        ctx.strokeStyle = color
                        ctx.lineWidth = selected ? 3 : 2
                        ctx.strokeRect(b[0]*imageRect.sx, b[1]*imageRect.sy, b[2]*imageRect.sx, b[3]*imageRect.sy)
                        if (selected) {
                            for (let p of overlay.handles(b)) {
                                ctx.beginPath()
                                ctx.arc(p[0], p[1], 5, 0, Math.PI*2)
                                ctx.fillStyle = "#192126"
                                ctx.fill()
                                ctx.lineWidth = 2
                                ctx.stroke()
                            }
                        }
                    }
                    for (let a of viewer.boxes) {
                        if (!(viewer.preview && a.id === viewer.selectedBox))
                            draw(a.bbox, viewer.boxColor(a), a.id === viewer.selectedBox)
                    }
                    if (viewer.preview) draw(viewer.preview, viewer.previewColor, !viewer.adding)
                }
            }
            MouseArea {
                id: pointer
                objectName: "boxPointer"
                anchors.fill: parent
                enabled: viewer.annotationMode && !viewer.panning && photo.ready
                cursorShape: viewer.adding || viewer.samTool !== "" ? Qt.CrossCursor : Qt.ArrowCursor
                property bool editing: false
                property bool isNew: false
                property int handle: -1
                property var original: []
                property var start: []
                function pos(mouse) {
                    return [Math.max(0, Math.min(width, mouse.x))/imageRect.sx,
                            Math.max(0, Math.min(height, mouse.y))/imageRect.sy]
                }
                function updatePreview(mouse) {
                    const p = pos(mouse)
                    if (isNew) {
                        viewer.preview = [Math.min(start[0],p[0]), Math.min(start[1],p[1]), Math.abs(p[0]-start[0]), Math.abs(p[1]-start[1])]
                    } else if (handle === -2) {
                        viewer.preview = [Math.max(0, Math.min(viewer.currentImage.width-original[2], original[0]+p[0]-start[0])),
                                          Math.max(0, Math.min(viewer.currentImage.height-original[3], original[1]+p[1]-start[1])), original[2], original[3]]
                    } else {
                        let x1=original[0], y1=original[1], x2=x1+original[2], y2=y1+original[3]
                        if ([0,6,7].indexOf(handle) >= 0) x1 = p[0]
                        if ([2,3,4].indexOf(handle) >= 0) x2 = p[0]
                        if ([0,1,2].indexOf(handle) >= 0) y1 = p[1]
                        if ([4,5,6].indexOf(handle) >= 0) y2 = p[1]
                        viewer.preview = [Math.min(x1,x2), Math.min(y1,y2), Math.abs(x2-x1), Math.abs(y2-y1)]
                    }
                    overlay.requestPaint()
                }
                onPressed: function(mouse) {
                    viewer.forceActiveFocus()
                    const p = pos(mouse)
                    editing = false
                    isNew = viewer.adding || viewer.samTool === "example"
                    handle = -1
                    if (viewer.samTool === "point") { start = p; return }
                    if (isNew) {
                        viewer.selectedBox = -1
                        start = p
                        viewer.previewColor = viewer.nextBoxColor
                        viewer.preview = [p[0],p[1],0,0]
                        editing = true
                    } else {
                        for (let a of viewer.boxes) {
                            if (a.id !== viewer.selectedBox) continue
                            const points = overlay.handles(a.bbox)
                            for (let k=0; k<points.length; k++) {
                                if (Math.hypot(mouse.x-points[k][0], mouse.y-points[k][1]) <= 12) {
                                    handle = k
                                    original = a.bbox.slice()
                                    viewer.previewColor = viewer.boxColor(a)
                                    viewer.preview = original.slice()
                                    editing = true
                                    break
                                }
                            }
                        }
                        if (!editing) {
                            viewer.selectedBox = -1
                            for (let a of viewer.boxes.slice().reverse()) {
                                const b = a.bbox
                                if (p[0]>=b[0] && p[0]<=b[0]+b[2] && p[1]>=b[1] && p[1]<=b[1]+b[3]) {
                                    viewer.selectedBox = a.id
                                    handle = -2
                                    original = b.slice()
                                    start = p
                                    viewer.previewColor = viewer.boxColor(a)
                                    viewer.preview = original.slice()
                                    editing = true
                                    break
                                }
                            }
                        }
                    }
                    overlay.requestPaint()
                }
                onPositionChanged: function(mouse) {
                    if (pressed && editing) updatePreview(mouse)
                }
                onReleased: function(mouse) {
                    if (viewer.samTool === "point") {
                        const point = pos(mouse)
                        if (Math.hypot(point[0]-start[0], point[1]-start[1]) * imageRect.sx < 5)
                            viewer.pointRequested(Math.min(viewer.currentImage.width-1, point[0]), Math.min(viewer.currentImage.height-1, point[1]))
                        return
                    }
                    if (editing) updatePreview(mouse)
                    if (editing && viewer.preview && viewer.preview[2]*imageRect.sx>2 && viewer.preview[3]*imageRect.sy>2) {
                        const b = viewer.preview
                        if (viewer.samTool === "example")
                            viewer.exampleRequested(b[0],b[1],b[2],b[3])
                        else if (isNew || b.some((value, i) => Math.abs(value - original[i]) > 0.000001))
                            viewer.boxCommitted(isNew ? -1 : viewer.selectedBox, b[0],b[1],b[2],b[3],viewer.previewColor)
                    }
                    viewer.preview = null
                    editing = false
                    overlay.requestPaint()
                }
                onCanceled: { viewer.preview = null; editing = false; overlay.requestPaint() }
            }
        }
    }
    WheelHandler {
        id: wheelZoom
        objectName: "wheelZoom"
        target: null
        acceptedModifiers: Qt.ControlModifier
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: function(event) {
            let delta = event.angleDelta.y || event.pixelDelta.y
            viewer.zoomAt(Math.pow(1.0015, delta), Qt.point(event.x, event.y))
            event.accepted = true
        }
    }
    PinchHandler {
        id: pinch
        objectName: "pinchZoom"
        target: null
        acceptedDevices: PointerDevice.TouchPad | PointerDevice.TouchScreen
        property real lastScale: 1
        onActiveChanged: lastScale = 1
        onActiveScaleChanged: {
            if (active) {
                viewer.zoomAt(activeScale / lastScale, centroid.position)
                lastScale = activeScale
            }
        }
    }
    Label {
        anchors.centerIn: parent
        visible: !viewer.currentImage.url
        text: "No images remain"
        color: "white"
    }
}
