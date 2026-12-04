import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Window

ApplicationWindow {
    id: root
    width: 1380; height: 880
    minimumWidth: 1100; minimumHeight: 720
    visible: true
    title: (root.appState.dirty ? "● " : "") + (root.appState.projectName || "Новый проект") + " — GeoTrace " + backend.releaseLabel
    color: "#e8ebef"
    palette.window:"#f3f5f8"
    palette.windowText:"#263445"
    palette.base:"#ffffff"
    palette.text:"#263445"
    palette.buttonText:"#303944"
    palette.button:"#f0f2f5"
    palette.placeholderText:"#7b8593"
    palette.highlight:"#356ac3"
    palette.highlightedText:"#ffffff"
    property alias mapViewport:viewport
    Material.theme: Material.Light
    Material.accent: "#356ac3"
    font.family: Qt.platform.os === "osx" ? "Helvetica Neue" : "Segoe UI"
    font.pixelSize: 13
    property var appState: backend.state
    readonly property bool workspaceMode: appState.workspaceEnabled===true
    readonly property bool lineEditing: workspaceMode && appState.lineMode===true && !viewing && !originalOnly
    property int lineColourPending: 0
    property bool layoutFrameMode: false
    property bool matchingHighlight:true
    property int lineSampleType:0
    property bool lineSampleSourceOnly:false
    property bool lineSampleOriginal:false
    function textInputFocused(){
        var item=root.activeFocusItem
        return !!item && item.visible && item.enabled && (typeof item.cursorPosition==="number" || typeof item.editable==="boolean" || (typeof item.value==="number" && typeof item.from==="number"))
    }
    function editGroup(identity){if(workspaceOverlay.item)workspaceOverlay.item.editGroup(identity)}
    function openWorkspacePanel(name) {if(workspaceOverlay.item)workspaceOverlay.item.openPanel(name)}
    property bool closingConfirmed: false
    property string pendingAction: ""
    property url pendingExternalFile
    property bool continueAfterSave: false
    readonly property bool updateLaunching: appState.updateState==="launching"
    readonly property bool canAutoOpenUpdate: appState.updateAutoOpen===true && !closingConfirmed &&
        visible && active && visibility!==Window.Minimized && workspaceTabs.currentIndex===0 &&
        !appState.rasterUrl && !appState.areaName && !appState.dirty && !appState.busy && !appState.tutorialActive &&
        !modalOpen && !polygonDialog.visible && !projectMenu.visible && !pendingExternalFile.toString()
    Timer {
        id: automaticUpdateTimer
        objectName: "automaticUpdateTimer"
        interval: 6000
        running: root.canAutoOpenUpdate
        onTriggered: { if (root.canAutoOpenUpdate) root.request("installUpdate") }
    }
    property bool webMapOpened: false
    property bool sidebarOpen: false
    property bool layersMode: false
    property bool attributesPinned: false
    property bool polygonInspector: false
    property bool statusNotice: true
    readonly property int statusSerial: appState.statusSerial || 0
    onStatusSerialChanged: {
        statusNotice=true
        statusTimer.restart()
    }
    Timer {id:statusTimer;interval:6500;onTriggered:root.statusNotice=false}
    function mapStatusText() {
        if(appState.error || appState.busy && !appState.backgroundAutosave)return appState.status
        if(!appState.rasterUrl)return statusNotice ? appState.status : ""
        if(originalOnly)return "Исходная карта"
        if(mapMouse.edgeDragging){
            var live=appState.connectionLive||{}
            if(live.message)return live.message
            if((live.sharedArcs||[]).length)return "Зелёным показана общая граница"
            return vertexTools ? "Перемещение вершин" : "Перемещение границы"
        }
        if(!viewing && (polygonDraw || polygonCut || lineEditing && appState.lineTool==="draw")) {
            var count=mapMouse.draftPoints.length
            return count ? "Точек: "+count+"  ·  ПКМ по точке — удалить, перетаскивание — переместить" :
                           "Укажите первую точку на карте"
        }
        if(!viewing && !appState.lineMode && modeTabs.currentIndex===2 && editTool.currentIndex===0 &&
                appState.editSelected.length)return "Выбрано полигонов: "+appState.editSelected.length
        if(!viewing && lineEditing && appState.lineTool==="select" && (appState.lineSelected||[]).length)
            return "Выбрано линий: "+appState.lineSelected.length
        if(statusNotice && appState.status)return appState.status
        if(attributeBrushMode){
            if(!attributeBrushSample.id)return "Кисть атрибутов · укажите полигон-образец"
            return "Образец № "+attributeBrushSample.id+" · щёлкайте по полигонам для переноса полей"
        }
        if(attributesPinned && appState.selection.object_id)return "Полигон № "+appState.selection.object_id
        return ""
    }
    property bool attributesDismissed: false
    property int lastSelectedId: -1
    readonly property bool attributesShown: attributesPinned
    property bool attributeBrushMode: false
    property var attributeBrushSample: ({})
    property var attributeBrushFields: []
    property bool attributeBrushOnlyEmpty: true
    readonly property bool attributeBrushAvailable: workspaceMode && !appState.lineMode && appState.count>0 &&
        !appState.busy && !appState.polygonsLocked && !appState.geometryReady && !rasterCanvas.showingAuto
    function clearAttributeBrushSample() {
        if(attributeBrushSample.id===appState.selection.object_id)backend.clearEditSelection()
        attributeBrushSample={}
        attributeBrushFields=[]
    }
    function stopAttributeBrush() {
        if(attributeBrushMode)clearAttributeBrushSample()
        attributeBrushMode=false
    }
    function chooseAttributeBrush() {
        if(attributeBrushMode){stopAttributeBrush();chooseView();return}
        if(!attributeBrushAvailable)return
        chooseView()
        backend.clearMapStatus()
        attributesPinned=false
        pickingDrawGroup=false
        originalOnly=false
        attributeBrushMode=true
        viewing=false
        viewport.forceActiveFocus()
    }
    function brushClick(x,y) {
        if(!attributeBrushAvailable)return
        if(!attributeBrushSample.id){
            var sample=backend.samplePolygonAttributes(x,y)
            if(!sample.id)return
            attributeBrushSample=sample
            brushDialog.open()
        }else if(!attributeBrushFields.length){
            brushDialog.open()
        }else{
            var fields=attributeBrushSample.fields, patch={}
            for(var field of fields)
                if(attributeBrushFields.includes(field.key))patch[field.key]=field.value
            backend.paintPolygonAttributes(x,y,attributeBrushSample.id,JSON.stringify(patch),attributeBrushOnlyEmpty)
        }
    }
    function toggleLayers() {
        layersMode=true
        sidebarOpen=!sidebarOpen
    }
    property bool originalOnly: false
    property bool pickingDrawGroup: false
    property bool drawSnap: false
    property point lastToolPoint: Qt.point(-1000,-1000)
    readonly property bool polygonCut: workspaceMode && !lineEditing && !viewing && modeTabs.currentIndex===2 && editTool.currentIndex===1
    readonly property bool polygonDraw: workspaceMode && !lineEditing && !viewing && modeTabs.currentIndex===2 && editTool.currentIndex===3
    readonly property bool capturesSnap: polygonCut || polygonDraw && drawSnap
    readonly property bool vertexTools: workspaceMode && !lineEditing && !viewing && modeTabs.currentIndex===2 && editTool.currentIndex===4
    function vertexCountLabel(count) {
        var ending=count%100
        if(ending>=11 && ending<=14)return count+" вершин"
        return count+(count%10===1?" вершину":count%10>=2 && count%10<=4?" вершины":" вершин")
    }
    function applyEditNow() {
        if (appState.busy) return
        if (lineEditing) { backend.finishLine(); return }
        if (vertexTools && appState.vertexMode==="erase") { backend.eraseMarkedVertices(); return }
        if (appState.geometryReady) { backend.acceptGeometry(); return }
        if (polygonCut) backend.previewAndApply("cut")
        else if (editTool.currentIndex===3) backend.previewAndApply("draw")
        else if (editTool.currentIndex===0 && appState.editSelected.length>1) backend.previewAndApply("merge")
    }
    property bool viewing: true
    readonly property string commandKey: Qt.platform.os === "osx" ? "⌘" : "Ctrl"
    readonly property string redoKey: Qt.platform.os === "osx" ? "⌘+Shift+Z" : "Ctrl+Y"
    readonly property bool mapEscapeEnabled: workspaceTabs.currentIndex===0 && !!appState.rasterUrl && !appState.busy && !modalOpen && !polygonDialog.visible && !projectMenu.visible && !root.textInputFocused()
    readonly property bool mapKeysEnabled: mapEscapeEnabled && !pointerEditActive
    property bool reviewOpen: false
    property int shownReviewCount: 0
    readonly property bool comparisonEnabled: root.visible && !root.closingConfirmed && !root.textInputFocused() && workspaceTabs.currentIndex===0 && !!appState.rasterUrl && !autosavePaused && !polygonDialog.visible
    onComparisonEnabledChanged: backend.setCompareShortcutEnabled(comparisonEnabled)
    Component.onDestruction: backend.prepareClose()
    function chooseTool(index, lasso) {
        stopAttributeBrush()
        if(workspaceMode && appState.lineMode) {
            chooseLineTool(({0:"select",1:"split",3:"draw",4:"vertex",5:"drag"})[index]||"select")
            return
        }
        backend.clearMapStatus()
        lastToolPoint=Qt.point(-1000,-1000)
        pickingDrawGroup=false
        if(workspaceMode && editTool.currentIndex!==index)backend.clearVertexMarks()
        viewing=false; modeTabs.currentIndex=2; editTool.currentIndex=index; lassoToggle.checked=lasso
        viewport.forceActiveFocus()
    }
    function chooseLineTool(tool) {
        if(tool==="draw" && !(appState.lineTypes||[]).length){openWorkspacePanel("lines");return}
        backend.clearMapStatus()
        lastToolPoint=Qt.point(-1000,-1000)
        backend.setLineTool(tool)
        viewing=false;viewport.forceActiveFocus()
    }
    function switchObjectTools(lines) {
        if(appState.busy || appState.lineMode===lines)return
        polygonInspector=false
        backend.setLineMode(lines)
        if(lines)reviewOpen=false
        chooseView()
        if(lines && !(appState.lineTypes||[]).length)openWorkspacePanel("lines")
    }
    function chooseView() {
        stopAttributeBrush()
        if(appState.editSelected.length)backend.clearEditSelection()
        else if(appState.error)backend.clearMapStatus()
        statusNotice=false
        lastToolPoint=Qt.point(-1000,-1000);modeTabs.currentIndex=0;viewing=true;viewport.forceActiveFocus()
    }
    function escapeMap() {
        if(attributeBrushMode){chooseView();return}
        if(pickingDrawGroup){pickingDrawGroup=false;return}
        if(workspaceMode && mapMouse.abortEditGesture())return
        if(vertexTools && (appState.vertexMarks||[]).length){backend.clearVertexMarks();return}
        if(lineSampleType){lineSampleType=0;originalOnly=lineSampleOriginal;return}
        if(appState.groupMatching===true){backend.endGroupMatching();return}
        if(workspaceMode && appState.lineMode){backend.clearLineDraft();layoutFrameMode=false;return}
        if(appState.editPoints.length) backend.clearEditLine()
        else { backend.clearEditSelection(); chooseView() }
    }
    function finishEdit() {
        if(lineEditing){backend.finishLine();return}
        if(vertexTools && appState.vertexMode==="erase"){if(!mapMouse.vertexBrush)backend.eraseMarkedVertices();return}
        if(appState.geometryReady) backend.acceptGeometry()
        else if(appState.autoReady && (!workspaceMode || showAutoPreview.checked)) backend.acceptAuto()
        else if(linePreviewButton.visible && linePreviewButton.enabled) linePreviewButton.clicked()
        else if(quickMergeButton.visible && quickMergeButton.enabled) quickMergeButton.clicked()
    }
    property var paletteModel: []
    property var groupNames: []
    property var groupChoices: []
    property var scopedGroupChoices: [{id:0,name:""}]
    property string groupChoicesKey: ""
    property string groupsJson: ""
    property string paletteJson: "[]"
    property var customFieldsModel: []
    property string fieldsJson: "[]"
    property string bulkFieldsJson: ""
    property var bulkFieldsModel: []
    property var fieldTypeCodes: ["text", "integer", "number", "boolean", "date", "choice"]
    property var fieldTypeNames: ["Текст", "Целое число", "Дробное число", "Да / Нет", "Дата", "Список"]
    function refreshFieldModel() {
        var names=root.appState.colors.map(function(c){return c.label})
        var groups=(appState.projectClasses||[]).length ? appState.projectClasses.map(function(row){
            return {id:row.id,name:row.name,color:row.style.fill}
        }) : appState.colors.map((row,index)=>({id:index+1,name:row.label,color:row.color}))
        var key=JSON.stringify(groups)
        if(key!==groupChoicesKey){
            groupChoicesKey=key;groupChoices=groups
            scopedGroupChoices=[{id:0,name:""}].concat(groups)
        }
        var encodedNames=JSON.stringify(names)
        if(encodedNames!==groupsJson){groupsJson=encodedNames;groupNames=names}
        var encodedPalette = JSON.stringify(root.appState.qualityPalette)
        if (encodedPalette !== paletteJson) { paletteJson=encodedPalette; paletteModel=root.appState.qualityPalette }
        var bulkEncoded = JSON.stringify(root.appState.bulkFields)
        if (bulkEncoded !== bulkFieldsJson) { bulkFieldsJson=bulkEncoded; bulkFieldsModel=root.appState.bulkFields }
        var encoded = JSON.stringify(root.appState.fields)
        if (encoded !== fieldsJson) {
            fieldsJson = encoded; customFieldsModel = root.appState.fields
            if(attributeBrushMode)clearAttributeBrushSample()
        }
    }
    function customValues() {
        var values = {}
        for (var i=0; i<attributeRepeater.count; i++) {
            var editor = attributeRepeater.itemAt(i)
            values[editor.field.key] = editor.readValue()
        }
        return JSON.stringify(values)
    }
    function editField(field) {
        fieldDialog.originalKey = field ? field.key : ""
        fieldDialog.fieldError = ""
        preset.currentIndex=0
        fieldKey.text = field ? field.key : ""
        fieldLabel.text = field ? field.label : ""
        fieldType.currentIndex = field ? fieldTypeCodes.indexOf(field.type) : 0
        fieldRequired.checked = field ? field.required : false
        fieldDefault.text = field && field.default !== null ? String(field.default) : ""
        fieldChoices.text = field ? field.choices.join("\n") : ""
        fieldDialog.open()
    }
    component AttributeInput: ColumnLayout {
        id: input
        required property var field
        property var currentValue
        property bool active: false
        property bool mixed: false
        property int resetToken: 0
        property bool edited: false
        property string initialText: ""
        property int initialIndex: 0
        function resetEditor() {
            if(!valueText || !valueChoice)return
            valueText.text=currentValue===undefined || currentValue===null ? "" : String(currentValue)
            valueChoice.currentIndex=currentValue===undefined || currentValue===null ? 0 : field.type==="boolean" ? (currentValue ? 1 : 2) : field.choices.indexOf(currentValue)+1
            initialText=valueText.text;initialIndex=valueChoice.currentIndex;edited=false
        }
        function isChanged() { if(mixed && (field.type==="boolean" || field.type==="choice") && valueChoice.currentIndex===0)return false; return edited || ((field.type==="boolean" || field.type==="choice") ? valueChoice.currentIndex!==initialIndex : valueText.text!==initialText) }
        onResetTokenChanged: resetEditor()
        onCurrentValueChanged: resetEditor()
        Component.onCompleted: resetEditor()
        function clearInput() { valueText.text=""; valueChoice.currentIndex=0 }
        function readValue() {
            var offset=mixed ? 1 : 0
            if (field.type === "boolean") return valueChoice.currentIndex<=offset ? null : valueChoice.currentIndex===offset+1
            if (field.type === "choice") return valueChoice.currentIndex<=offset ? null : field.choices[valueChoice.currentIndex-offset-1]
            return valueText.text
        }
        spacing: 4
        Label { text: input.field.label + (input.field.required ? " *" : ""); Layout.fillWidth: true; wrapMode: Text.WordWrap }
        TextField { implicitHeight: 34;
            id: valueText; objectName: "attribute_" + input.field.key
            Layout.fillWidth: true; enabled: input.active
            visible: input.field.type !== "boolean" && input.field.type !== "choice"
            text: input.currentValue === undefined || input.currentValue === null ? "" : String(input.currentValue)
            placeholderText: input.mixed ? "Разные значения" : input.field.type === "date" ? "ГГГГ-ММ-ДД" : "Не задано"
            onTextEdited: input.edited=true
        }
        ComboBox { implicitHeight: 34;
            id: valueChoice; objectName: "choice_" + input.field.key
            Layout.fillWidth: true; enabled: input.active
            visible: input.field.type === "boolean" || input.field.type === "choice"
            model: (input.mixed ? ["Разные значения", "Не задано"] : ["Не задано"]).concat(input.field.type==="boolean" ? ["Да","Нет"] : input.field.choices)
            onActivated: input.edited=true
            currentIndex: input.currentValue === undefined || input.currentValue === null ? 0 : input.field.type === "boolean" ? (input.currentValue ? 1 : 2) : input.field.choices.indexOf(input.currentValue)+1
        }
    }
    readonly property bool modalOpen: updateLaunching || brushDialog.visible || (workspaceOverlay.item && workspaceOverlay.item.modalOpen) || helpDialog.visible || autoOptions.visible || mapSettings.visible || webKeyDialog.visible || yandexKeyDialog.visible || basemapFileDialog.visible || areaFileDialog.visible || areaDialog.visible || openDialog.visible || saveDialog.visible || projectSaveDialog.visible || discard.visible || recoveryDialog.visible || busyDialog.visible || schemaManager.visible || fieldDialog.visible || deleteFieldDialog.visible || bulkConfirm.visible || paletteDialog.visible
    readonly property bool pointerEditActive: mapMouse.vertexDragging || mapMouse.edgeDragging || mapMouse.edgeFinishing || mapMouse.vertexBrush || mapMouse.selectingVertices || mapMouse.lineDragging || mapMouse.lassoDragging || mapMouse.draftIndex>=0
    readonly property bool autosavePaused: modalOpen || pointerEditActive
    onAutosavePausedChanged: backend.pauseAutosave(autosavePaused)
    function saveProject() {
        if (root.appState.busy) return
        if (root.appState.projectPath) backend.saveProject("")
        else projectSaveDialog.open()
    }
    Connections {
        target: backend
        function onChanged() {
            if(mapMouse.edgeFinishing && !root.appState.busy)Qt.callLater(mapMouse.completeEdgePreview)
            var oid=root.appState.selection.object_id || -1
            if (oid!==root.lastSelectedId) { root.lastSelectedId=oid;root.attributesDismissed=false }
            if(root.shownReviewCount!==root.appState.reviewCount){root.shownReviewCount=root.appState.reviewCount;root.reviewOpen=false}
            root.refreshFieldModel(); if (root.appState.error) root.continueAfterSave = false }
        function onCompareShortcut() { root.originalOnly=!root.originalOnly }
        function onMapLoaded() { root.chooseView();root.originalOnly=false;root.reviewOpen=false;root.attributesPinned=false;attributeTarget.currentIndex=0 }
        function onFocusPolygon(x0,y0,x1,y1) {
            viewport.fitMode=false
            viewport.zoom=Math.max(.1,Math.min(12,(viewport.usableWidth-80)/Math.max(1,x1-x0),(viewport.height-80)/Math.max(1,y1-y0)))
            viewport.contentX=Math.max(0,Math.min(viewport.contentWidth-viewport.width,(x0+x1)*viewport.zoom/2+rasterCanvas.x-viewport.usableWidth/2))
            viewport.contentY=Math.max(0,Math.min(viewport.contentHeight-viewport.height,(y0+y1)*viewport.zoom/2+rasterCanvas.y-viewport.height/2))
        }
        function onProjectSaved() {
            if (root.continueAfterSave) {
                root.continueAfterSave = false
                root.perform(root.pendingAction)
            }
        }
    }
    Component.onCompleted: { backend.setCompareShortcutEnabled(root.comparisonEnabled); refreshFieldModel(); if (root.appState.recoveries.length) recoveryDialog.open() }
    component ActionButton: Button {
        id: control
        hoverEnabled: true
        property string description: Accessible.name || text
        property string shortcutLabel: ""
        ToolTip.visible: hovered && !!description
        ToolTip.delay: 550
        ToolTip.text: description + (shortcutLabel ? " · " + shortcutLabel : "")
        implicitHeight: 30
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        leftPadding: 9; rightPadding: 9; topPadding: 5; bottomPadding: 5
        contentItem: Label {
            text: control.text; font: control.font
            color: !control.enabled ? "#939ba6" : control.highlighted ? "#ffffff" : "#303944"
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 3
            color: !control.enabled ? "#eef0f3" : control.highlighted ? (control.down ? "#28549c" : "#356ac3") : (control.hovered ? "#e2e8f1" : "#f0f2f5")
        }
    }
    component MapTool: ActionButton {
        id: tool
        property string iconName: "cursor"
        leftPadding: 5; rightPadding: 5; topPadding: 5; bottomPadding: 5
        contentItem: Image { source: Qt.resolvedUrl("icons/"+tool.iconName+".svg"); sourceSize.width: 22; sourceSize.height: 22; fillMode: Image.PreserveAspectFit; opacity: tool.enabled ? 1 : .4 }
        background: Rectangle { radius: 2; color: tool.highlighted ? "#e1eafa" : tool.hovered ? "#e8ebf0" : "transparent"; border.width: tool.highlighted ? 1 : 0; border.color: "#356ac3" }
    }
    function request(action) {
        if (root.appState.busy || root.updateLaunching) return
        if (action === "run") { perform(action); return }
        if (root.appState.dirty) { pendingAction = action; discard.open() }
        else perform(action)
    }
    function perform(action) {
        if(action==="installUpdate"){if(!backend.launchUpdate())root.openWorkspacePanel("updates");return}
        if(action==="external"){backend.openFile(pendingExternalFile);pendingExternalFile="";return}
        if (action === "open") openDialog.open()
        if (action === "newProject" || action === "closeProject") {
            backend.closeProject()
            root.chooseView()
            root.originalOnly=false
            root.reviewOpen=false
            if(action==="newProject") root.openWorkspacePanel("sheets")
        }
        if (action === "run") {
            if(root.workspaceMode){root.openWorkspacePanel("sheets");return}
            if (autoProfile.currentIndex === 2) backend.previewQuality()
            else backend.previewAuto(groups.currentValue, minimum.value, autoProfile.currentIndex === 1 ? "scan" : "baseline")
        }
        if (action === "close") { backend.discardRecovery(); closingConfirmed = true; root.close() }
    }
    onClosing: function(event) {
        if (root.updateLaunching) { event.accepted = false }
        else if (root.appState.busy) { event.accepted = false; busyDialog.open() }
        else if (root.appState.dirty && !closingConfirmed) { event.accepted = false; request("close") }
        if(event.accepted){root.closingConfirmed=true;backend.prepareClose();if(workspaceOverlay.item)workspaceOverlay.item.closeWindows()}
    }
    FileDialog {
        id: openDialog; objectName: "openFileDialog"
        title: "Открыть проект или привязанную карту"
        nameFilters: ["Карты и проекты (*.geotrace *.tif *.tiff)", "Проекты GeoTrace (*.geotrace)", "GeoTIFF (*.tif *.tiff)"]
        onAccepted: backend.openFile(selectedFile)
    }
    Dialog {
        id: yandexKeyDialog; objectName: "yandexKeyDialog"
        anchors.centerIn: parent; modal: true; width: 460; title: "Яндекс · ключ Tiles API"
        onClosed: yandexKey.text = ""
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "В приложении задан стандартный ключ. Здесь можно указать свой ключ пакета Tiles API. Свой ключ сохраняется на этом компьютере."
            }
            TextField { implicitHeight: 34;
                id: yandexKey; objectName: "yandexKey"; Layout.fillWidth: true
                placeholderText: root.appState.yandexKeyConfigured ? "Введите новый ключ для замены" : "Ключ Tiles API"
                echoMode: TextInput.Password; selectByMouse: true; maximumLength: 256
            }
            Label {
                Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#a43725"
                text: root.appState.yandexKeyError; visible: !!text
            }
            ActionButton {
                text: "Получить ключ"; onClicked: Qt.openUrlExternally("https://developer.tech.yandex.ru/")
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton {
                    text: "Стандартный"; objectName: "resetYandexKey"
                    onClicked: { if (backend.resetYandexKey()) yandexKeyDialog.close() }
                }
                ActionButton { text: "Отмена"; onClicked: yandexKeyDialog.close() }
                ActionButton {
                    text: "Сохранить"; objectName: "saveYandexKey"; highlighted: true; enabled: yandexKey.text.trim().length > 0
                    onClicked: { if (backend.setYandexKey(yandexKey.text)) yandexKeyDialog.close() }
                }
            }
        }
    }
    FileDialog {
        id: basemapFileDialog
        title: "Открыть снимок GeoTIFF"
        nameFilters: ["Цветной GeoTIFF (*.tif *.tiff)"]
        onAccepted: backend.openBasemapFile(selectedFile)
    }
    FileDialog {
        id: areaFileDialog
        title: "Обрезать карту по KML"
        nameFilters: ["Контуры KML (*.kml)"]
        onAccepted: backend.loadArea(selectedFile)
    }
    Dialog {
        id: areaDialog; objectName: "areaDialog"
        anchors.centerIn: parent; modal: true; width: 460
        title: root.workspaceMode?"Участок проекта · KML":"Обрезка по KML"
        onAboutToShow: { areaChoice.currentIndex = 0; backend.previewArea(0) }
        onClosed: backend.dismissArea()
        contentItem: ColumnLayout {
            spacing: 12
            ComboBox { implicitHeight: 34;
                id: areaChoice; objectName: "areaChoice"; Layout.fillWidth: true
                model: root.appState.areaOptions
                onActivated: backend.previewArea(currentIndex)
            }
            Label {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: root.workspaceMode?"Общий результат будет ограничен участком, включая вырезы. Полные листы и их палитры сохранятся для оцифровки. Если карты ещё не добавлены, их можно загрузить следующим шагом.":"Останется карта внутри выбранного контура, включая вырезы. Лишние части изображения и полигонов будут удалены из рабочей карты. Исходный файл сохранится. Доступна отмена."
            }
            Label {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                visible: root.appState.error; text: root.appState.error ? root.appState.status : ""; color: "#a43725"
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { text: "Отмена"; onClicked: areaDialog.close() }
                ActionButton {
                    text: root.workspaceMode?"Выбрать участок":"Обрезать"; objectName: "applyAreaButton"; highlighted: true
                    enabled: !root.appState.busy && (!!root.appState.areaDraftUrl || (root.workspaceMode&&!root.appState.rasterUrl&&root.appState.areaOptions.length>0))
                    onClicked: { backend.applyArea(areaChoice.currentIndex); areaDialog.close() }
                }
            }
        }
    }
    Connections { target: backend; function onAreaPrepared() { areaDialog.open() } }
    FileDialog {
        id: saveDialog
        title: root.workspaceMode?"Экспорт слоёв GeoPackage":"Сохранить новую версию полигонов"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "gpkg"
        nameFilters: ["GeoPackage (*.gpkg)"]
        onAccepted: backend.exportFile(selectedFile)
    }
    FileDialog {
        id: reviewSaveDialog
        title: "Сохранить журнал проверки"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "csv"
        nameFilters: ["Журнал (*.csv)"]
        onAccepted: backend.exportReviewLog(selectedFile)
    }
    FileDialog {
        id: projectSaveDialog; objectName: "projectSaveDialog"
        title: "Сохранить проект GeoTrace"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "geotrace"
        nameFilters: ["Проект GeoTrace (*.geotrace)"]
        onAccepted: backend.saveProject(selectedFile)
        onRejected: root.continueAfterSave = false
    }
    Dialog {
        id: recoveryDialog
        anchors.centerIn: parent; title: "Найдены рабочие копии"; modal: true
        standardButtons: Dialog.Ok | Dialog.Cancel
        ColumnLayout {
            width: 420; spacing: 16
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Можно восстановить работу из автоматической копии. Отмена оставит копии на диске." }
            ComboBox { implicitHeight: 34; id: recoveryChoice; Layout.fillWidth: true; model: root.appState.recoveries; textRole: "label" }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 11; color: "#687383"
                text: "После восстановления сохраните проект. История отмены начинается заново." }
        }
        onAccepted: {
            if (recoveryChoice.currentIndex >= 0)
                backend.restoreRecovery(root.appState.recoveries[recoveryChoice.currentIndex].path)
        }
    }
    Dialog {
        id: discard; objectName: "unsavedDialog"
        anchors.centerIn: parent
        title: "Есть несохранённый результат"
        modal: true
        standardButtons: Dialog.Save | Dialog.Discard | Dialog.Cancel
        Label { text: "Сохранить карту, полигоны, атрибуты и подсказки в проект?" }
        onAccepted: { root.continueAfterSave = true; root.saveProject() }
        onDiscarded: { root.continueAfterSave = false; root.perform(root.pendingAction) }
        onRejected: root.continueAfterSave = false
    }
    Dialog {
        objectName:"updateLaunchDialog"; anchors.centerIn:parent; modal:true
        visible:root.updateLaunching
        closePolicy:Popup.NoAutoClose
        title:"Обновление GeoTrace"
        background:Rectangle {color:"white";border.color:"#dce0e6";radius:4}
        ColumnLayout {
            Label {text:root.appState.updateMessage||""}
            ProgressBar {Layout.fillWidth:true;indeterminate:true}
        }
    }
    Dialog {
        id: busyDialog
        anchors.centerIn: parent; title: "Идёт обработка"; modal: true
        standardButtons: Dialog.Ok
        Label { text: "Дождитесь окончания операции перед закрытием программы." }
    }
    Dialog {
        id: schemaManager; objectName: "schemaManager"; anchors.centerIn: parent
        title: "Поля проекта"; modal: true; width: 600; height: 490
        background: Rectangle { color: "#ffffff"; radius: 4; border.color: "#dce0e6" }
        standardButtons: Dialog.Close
        ColumnLayout {
            anchors.fill: parent; spacing: 12
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Номер, группа, примечание, состояние проверки и происхождение есть у каждого полигона. Здесь можно добавить поля для своей задачи." }
            ActionButton { text: "Добавить поле"; objectName: "addFieldButton"; onClicked: root.editField(null) }
            ScrollView {
                id: fieldListScroll; Layout.fillWidth: true; Layout.fillHeight: true; contentWidth: availableWidth; clip: true
                ColumnLayout {
                    width: fieldListScroll.availableWidth
                    Repeater {
                        model: root.customFieldsModel
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            ColumnLayout {
                                Layout.fillWidth: true
                                Label { text: modelData.label + (modelData.required ? " *" : ""); font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
                                Label { text: modelData.key + " · " + root.fieldTypeNames[root.fieldTypeCodes.indexOf(modelData.type)]; font.pixelSize: 11; color: "#687383" }
                            }
                            ActionButton { text: "Изменить"; onClicked: root.editField(modelData) }
                            ActionButton { text: "Удалить"; onClicked: { deleteFieldDialog.fieldKey = modelData.key; deleteFieldDialog.fieldLabel = modelData.label; deleteFieldDialog.open() } }
                        }
                    }
                    Label { visible: !root.customFieldsModel.length; text: "Пользовательских полей пока нет."; color: "#687383" }
                }
            }
        }
    }
    Dialog {
        id: fieldDialog; objectName: "fieldDialog"; anchors.centerIn: parent; modal: true; width: 500
        title: originalKey ? "Изменить поле" : "Новое поле"
        background: Rectangle { color: "#ffffff"; radius: 4; border.color: "#dce0e6" }
        property string originalKey: ""
        property string fieldError: ""
        ColumnLayout {
            width: 460; spacing: 9
            ComboBox { implicitHeight: 34;
                id: preset; objectName: "fieldPreset"; Layout.fillWidth: true; visible: !fieldDialog.originalKey
                model: ["Своё поле"].concat(root.appState.suggestions.map(function(f){return f.label}))
                onActivated: {
                    var f = currentIndex ? root.appState.suggestions[currentIndex-1] : null
                    fieldKey.text = f ? f.key : ""; fieldLabel.text = f ? f.label : ""
                    fieldType.currentIndex = f ? root.fieldTypeCodes.indexOf(f.type) : 0
                    fieldChoices.text = f && f.choices ? f.choices.join("\n") : ""
                    fieldDefault.text = ""; fieldRequired.checked = false; fieldDialog.fieldError=""
                }
            }
            Label { text: "Название" }
            TextField { implicitHeight: 34; id: fieldLabel; objectName: "fieldLabel"; Layout.fillWidth: true; placeholderText: "Например, мощность пласта, м" }
            Label { text: "Код поля для ГИС" }
            TextField { implicitHeight: 34; id: fieldKey; objectName: "fieldKey"; Layout.fillWidth: true; readOnly: !!fieldDialog.originalKey; placeholderText: "thickness_m · латинские строчные буквы, цифры, _" }
            ComboBox { implicitHeight: 34; id: fieldType; objectName: "fieldType"; Layout.fillWidth: true; model: root.fieldTypeNames }
            CheckBox { implicitHeight: 30; id: fieldRequired; text: "Обязательно перед экспортом" }
            Label { text: "Значение по умолчанию · можно оставить пустым"; font.pixelSize: 12 }
            TextField { implicitHeight: 34; id: fieldDefault; objectName: "fieldDefault"; Layout.fillWidth: true; placeholderText: fieldType.currentIndex === 4 ? "ГГГГ-ММ-ДД" : fieldType.currentIndex === 3 ? "Да или Нет" : "Не задано" }
            Label { text: "Варианты списка · один на строку"; visible: fieldType.currentIndex === 5 }
            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 90; visible: fieldType.currentIndex === 5
                TextArea { id: fieldChoices; objectName: "fieldChoices"; wrapMode: Text.WordWrap }
            }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; visible: !!fieldDialog.fieldError; text: fieldDialog.fieldError; color: "#a43725" }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { text: "Отмена"; onClicked: fieldDialog.close() }
                ActionButton { text: "Сохранить поле"; objectName: "saveFieldButton"; highlighted: true
                    onClicked: {
                        var definition = {key:fieldKey.text.trim(),label:fieldLabel.text.trim(),type:root.fieldTypeCodes[fieldType.currentIndex],
                            required:fieldRequired.checked,default:fieldDefault.text,
                            choices:fieldChoices.text.split(/\r?\n/).map(function(v) {return v.trim()}).filter(function(v) {return !!v})}
                        if (backend.saveField(JSON.stringify(definition),fieldDialog.originalKey)) fieldDialog.close()
                        else fieldDialog.fieldError = backend.state.schemaError
                    }
                }
            }
        }
    }
    Dialog {
        id: deleteFieldDialog; anchors.centerIn: parent; modal: true; title: "Удалить поле?"
        background: Rectangle { color: "#ffffff"; radius: 4; border.color: "#dce0e6" }
        property string fieldKey: ""
        property string fieldLabel: ""
        standardButtons: Dialog.Ok | Dialog.Cancel
        Label { width: 400; wrapMode: Text.WordWrap; text: "Поле «" + deleteFieldDialog.fieldLabel + "» и его значения у всех полигонов будут удалены. Действие можно отменить." }
        onAccepted: backend.removeField(fieldKey)
    }
    Dialog {
        id: polygonDialog; objectName: "polygonDialog"; anchors.centerIn: parent; modal: true
        title: "Таблица полигонов"; width: Math.min(root.width-48,1220); height: Math.min(root.height-48,760)
        background: Rectangle { color: "#ffffff"; radius: 4; border.color: "#dce0e6" }
        standardButtons: Dialog.Close
        function filterNow() { backend.filterTable(tableSearch.text,["all","unreviewed","accepted","edited"][reviewFilter.currentIndex],missingFilter.checked,tableGroup.currentIndex) }
        onOpened: filterNow()
        onClosed: viewport.forceActiveFocus()
        ColumnLayout {
            anchors.fill: parent; spacing: 10
            RowLayout {
                Layout.fillWidth: true
                TextField { implicitHeight: 34; id: tableSearch; objectName: "tableSearch"; Layout.fillWidth: true; placeholderText: "Поиск по номеру и всем атрибутам"; onTextEdited: searchDelay.restart() }
                Timer { id: searchDelay; interval: 250; onTriggered: polygonDialog.filterNow() }
                ComboBox { implicitHeight: 34; id: tableGroup; objectName: "tableGroup"; Layout.preferredWidth: 140; model: ["Все группы"].concat(root.groupNames); onActivated: polygonDialog.filterNow() }
                ComboBox { implicitHeight: 34; id: reviewFilter; objectName: "reviewFilter"; Layout.preferredWidth: 180; model: ["Все состояния","Не проверен","Принят","Изменён вручную"]; onActivated: polygonDialog.filterNow() }
                CheckBox { implicitHeight: 30; id: missingFilter; objectName: "missingFilter"; text: "Не заполнено обязательное"; onClicked: polygonDialog.filterNow() }
                ActionButton { text: "Сброс"; onClicked: { tableSearch.text="";tableGroup.currentIndex=0;reviewFilter.currentIndex=0;missingFilter.checked=false;polygonDialog.filterNow() } }
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: "Найдено: " + root.appState.tableMatched + " / " + root.appState.tableTotal + " · Отмечено: " + root.appState.tableSelected; Layout.fillWidth: true; font.bold: true }
                ActionButton { text: "Отметить найденные"; objectName: "selectFilteredButton"; enabled: !root.appState.busy && root.appState.tableMatched>0; onClicked: backend.chooseFiltered(true) }
                ActionButton { text: "Снять отметки"; enabled: !root.appState.busy && root.appState.tableSelected>0; onClicked: backend.chooseFiltered(false) }
                ActionButton { text: "Отменить действие"; objectName: "tableUndoButton"; enabled: !root.appState.busy && root.appState.canUndo; onClicked: backend.undo() }
            }
            ColumnLayout {
                Layout.fillWidth: true; Layout.fillHeight: true; spacing: 0
                Rectangle {
                    Layout.fillWidth: true; height: 38; color: "#e8edf4"; clip: true
                    Row {
                        x: -polygonView.contentX
                        Repeater {
                            model: root.appState.tableColumns
                            delegate: Rectangle {
                                required property var modelData
                                width: modelData.width; height: 38; color: "#e8edf4"; border.color: "#d8dee8"
                                Label { anchors.fill: parent; anchors.margins: 6; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
                                    text: modelData.label + (root.appState.tableSort===modelData.key ? (root.appState.tableDescending ? " ▼" : " ▲") : ""); font.bold: true; font.pixelSize: 12 }
                                TapHandler { onTapped: backend.sortTable(modelData.key) }
                            }
                        }
                    }
                }
                TableView {
                    id: polygonView; objectName: "polygonView"; Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true; model: backend.polygonTable; reuseItems: true; rowSpacing: 0; columnSpacing: 0
                    columnWidthProvider: function(column) { var definition=root.appState.tableColumns[column]; return definition ? definition.width : 160 }
                    rowHeightProvider: function(row) { return 36 }
                    delegate: Rectangle {
                        required property int row
                        required property int column
                        required property string cellText
                        required property int objectId
                        required property bool rowChecked
                        required property bool missingRequired
                        objectName: "tableCell_" + objectId + "_" + column
                        implicitWidth: 150; implicitHeight: 36
                        color: rowChecked ? "#e1eafa" : missingRequired ? "#fff3de" : row%2 ? "#f6f7f9" : "#ffffff"
                        border.color: "#e4eae8"
                        CheckBox { implicitHeight: 30; anchors.centerIn: parent; visible: column===0; checked: rowChecked; enabled: !root.appState.busy; onClicked: backend.toggleTableObject(objectId) }
                        Label { anchors.fill: parent; anchors.margins: 6; visible: column>0; text: cellText; textFormat: Text.PlainText; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter; font.pixelSize: 12 }
                        HoverHandler { id: cellHover }
                        ToolTip.visible: column>0 && cellHover.hovered
                        ToolTip.delay: 700
                        ToolTip.text: cellText
                        TapHandler { enabled: column>0 && !root.appState.busy; onDoubleTapped: { backend.focusTableObject(objectId); polygonDialog.close() } }
                    }
                    ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOn }
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOn }
                }
                Label { visible: root.appState.tableMatched===0; text: "Нет объектов, подходящих под фильтр."; padding: 8; color: "#687383" }
            }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 11; color: "#687383"
                text: "Двойной щелчок — карта. Заголовок — сортировка. Другие поля — прокрутка вправо. Новый фильтр сбрасывает отметки. Жёлтый фон — обязательные поля не заполнены." }
            Rectangle { Layout.fillWidth: true; height: 1; color: "#dce7e4" }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                ColumnLayout {
                    Layout.preferredWidth: 240
                    Label { text: "Массовое заполнение"; font.bold: true }
                    ComboBox { implicitHeight: 34; id: bulkField; objectName: "bulkField"; Layout.fillWidth: true; model: root.bulkFieldsModel; textRole: "label"; enabled: !root.appState.busy
                        onCurrentIndexChanged: Qt.callLater(function() { bulkValue.clearInput() }) }
                }
                AttributeInput { id: bulkValue; objectName: "bulkValue"; Layout.fillWidth: true
                    field: root.bulkFieldsModel[Math.max(0,bulkField.currentIndex)] || {key:"",label:"Значение",type:"text",choices:[]}
                    currentValue: null; active: root.appState.tableSelected>0 && !root.appState.busy }
                CheckBox { implicitHeight: 30; id: onlyEmpty; objectName: "onlyEmpty"; text: "Только пустые"; checked: true; enabled: !root.appState.busy }
                ActionButton { text: "Подготовить"; objectName: "prepareBulkButton"; highlighted: true; enabled: root.appState.tableSelected>0 && !root.appState.busy
                    onClicked: { if (backend.prepareBulk(bulkValue.field.key,JSON.stringify(bulkValue.readValue()),onlyEmpty.checked)) bulkConfirm.open() } }
            }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; textFormat: Text.PlainText; font.pixelSize: 12
                text: root.appState.status; color: root.appState.error ? "#a43725" : "#566273" }
        }
    }
    Dialog {
        id: bulkConfirm; objectName: "bulkConfirm"; anchors.centerIn: parent; modal: true; width: 490
        title: "Применить массовое заполнение?"
        background: Rectangle { color: "#ffffff"; radius: 4; border.color: "#dce0e6" }
        standardButtons: Dialog.Ok | Dialog.Cancel
        Label { width: 440; wrapMode: Text.WordWrap; textFormat: Text.PlainText; text: root.appState.bulkSummary }
        onAccepted: backend.applyBulk()
        onRejected: backend.cancelBulk()
    }
    Dialog {
        id: paletteDialog;
        property int linePicking: 0; objectName: "paletteDialog"
        title: "Подготовка карты · целевые заливки"; modal: false; padding: 20
        margins: 0; focus: true; closePolicy: Popup.CloseOnEscape
        enter: Transition {}
        exit: Transition {}
        anchors.centerIn: parent
        width: root.width; height: root.height
        background: Rectangle { color: "#ffffff"; radius: 0; border.color: "#dce0e6" }
        property bool picking: false
        property int focused: 0
        property bool framing: false
        property bool colourPreview: true
        function includeColour(ident,enabled) {
            backend.includePalette(ident,enabled)
            backend.focusPalette(colourPreview ? focused : 0)
        }
        function toggleColour(ident) {
            if(focused===ident && colourPreview){colourPreview=false;backend.focusPalette(0)}
            else {focused=ident;colourPreview=true;backend.focusPalette(ident)}
        }
        property string rasterKey: ""
        onAboutToShow: {
            picking=false;framing=false;linePicking=0
            if(rasterKey!==root.appState.rasterUrl){rasterKey=root.appState.rasterUrl;focused=0;paletteViewport.fitMap();backend.focusPalette(0)}
        }
        contentItem: ColumnLayout {
            spacing: 12
            Label { text: "Проверьте заливки и создайте полигоны"; font.bold: true; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            Label { text: root.appState.qualityNote; color: "#687383"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            RowLayout {
                Layout.fillWidth: true; Layout.fillHeight: true; spacing: 16
                ColumnLayout {
                    Layout.preferredWidth: 270; Layout.minimumWidth: 270; Layout.maximumWidth: 270; Layout.fillHeight: true
                    Label { text: "Целевые заливки"; font.bold: true }
                    Label { text: "Нажмите цвет, чтобы увидеть его на карте. Снимайте отметку только с ненужной заливки — она не станет полигоном."; wrapMode: Text.WordWrap; Layout.fillWidth: true; color: "#687383"; font.pixelSize: 12 }
                    ScrollView {
                        id: paletteScroll; Layout.fillWidth: true; Layout.fillHeight: true; clip: true; contentWidth: availableWidth
                        ColumnLayout {
                            width: paletteScroll.availableWidth; spacing: 6
                            Repeater {
                                model: root.paletteModel
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    CheckBox { implicitHeight: 30; objectName: "paletteInclude_"+modelData.id; checked: modelData.enabled
                                        onClicked: { paletteDialog.includeColour(modelData.id,checked) } }
                                    Rectangle {
                                        width: 32; height: 32; radius: 6; color: modelData.color
                                        border.width: paletteDialog.focused===modelData.id ? 3 : 1
                                        border.color: paletteDialog.focused===modelData.id ? "#ec307d" : "#b8c9c6"
                                        MouseArea { anchors.fill: parent; onClicked: { paletteDialog.toggleColour(modelData.id) } }
                                    }
                                    ActionButton { objectName: "paletteFocus_"+modelData.id; text: modelData.label; Layout.fillWidth: true
                                        onClicked: { paletteDialog.toggleColour(modelData.id) } }
                                    Label { text: modelData.share+"%"; color: "#687383"; font.pixelSize: 11 }
                                }
                            }
                        }
                    }
                    Label { text: "Если две заливки — одно подразделение:"; wrapMode: Text.WordWrap; Layout.fillWidth: true; font.pixelSize: 11 }
                    RowLayout {
                        ComboBox { implicitHeight: 34; id: mergeTarget; objectName: "paletteMergeTarget"; Layout.fillWidth: true; model: root.paletteModel; textRole: "label" }
                        ActionButton { objectName: "mergePaletteButton"; text: "Объединить"
                            enabled: paletteDialog.focused>0 && mergeTarget.currentIndex>=0 && paletteDialog.focused!==mergeTarget.currentIndex+1
                            onClicked: { var dest=mergeTarget.currentIndex+1; backend.mergePalette(paletteDialog.focused,dest); paletteDialog.focused=dest } }
                    }
                    ActionButton { objectName: "sampleGroupButton"; text: paletteDialog.picking ? "Укажите цвет на карте…" : "Новая группа · пипетка"
                        Layout.fillWidth: true; highlighted: paletteDialog.picking; onClicked: paletteDialog.picking=!paletteDialog.picking }
                    Label { visible: !!root.appState.paletteMessage; text: root.appState.paletteMessage; Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 12 }
                    ActionButton { objectName: "resetPaletteButton"; text: "Вернуть автоматический выбор"; Layout.fillWidth: true
                        onClicked: { backend.resetPalette(); paletteDialog.focused=0 } }
                    ActionButton {visible:root.workspaceMode;text:paletteDialog.framing?"Обведите рамку карты…":"Рамка листа без легенды";Layout.fillWidth:true;highlighted:paletteDialog.framing
                        onClicked:{paletteDialog.framing=!paletteDialog.framing;paletteDialog.picking=false}}
                    ActionButton {visible:root.workspaceMode;text:"Сбросить рамку листа";Layout.fillWidth:true;onClicked:{backend.resetSheetFrame();paletteDialog.close()}}
                }
                PaletteMap {
                    id: paletteViewport; Layout.fillWidth: true; Layout.fillHeight: true
                    columns: root.appState.paletteWidth || root.appState.width; rows: root.appState.paletteHeight || root.appState.height
                    rasterSource: root.appState.paletteInputUrl || root.appState.rasterUrl; paletteSource: root.appState.paletteUrl
                    evidenceSource: root.appState.qualityEvidenceUrl; showEvidence: evidenceVisible.checked
                    picking: paletteDialog.picking
                    framing:paletteDialog.framing
                    onFrameSelected:function(x0,y0,x1,y1){backend.setSheetFrame(x0,y0,x1,y1);paletteDialog.framing=false;paletteDialog.close()}
                    onSampled: function(x,y) {
                        if(paletteDialog.linePicking){backend.sampleLineColour(x,y,paletteDialog.linePicking);paletteDialog.linePicking=0;paletteDialog.picking=false;return}
                        var ident=backend.samplePalette(x,y)
                        if (ident) { paletteDialog.focused=ident; paletteDialog.colourPreview=true; paletteDialog.picking=false }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                CheckBox { implicitHeight: 30; objectName: "palettePreviewToggle"; text: "Подсветка цвета"; checked: paletteDialog.colourPreview
                    onClicked: {paletteDialog.colourPreview=checked;backend.focusPalette(checked ? paletteDialog.focused : 0)} }
                CheckBox { implicitHeight: 30; id: evidenceVisible; text: "Показать признаки границ"; checked: false }
                Item { Layout.fillWidth: true }
                Label { text: "Перетащите карту для перемещения"; color: "#687383"; font.pixelSize: 12 }
                ActionButton { objectName: "paletteZoomOut"; text: "−"; enabled: paletteViewport.zoom>1
                    Accessible.name: "Уменьшить карту"; onClicked: paletteViewport.zoomAt(1/1.5,paletteViewport.width/2,paletteViewport.height/2) }
                ActionButton { objectName: "paletteZoomIn"; text: "+"; enabled: paletteViewport.zoom<32
                    Accessible.name: "Увеличить карту"; onClicked: paletteViewport.zoomAt(1.5,paletteViewport.width/2,paletteViewport.height/2) }
                ActionButton { objectName: "paletteFit"; text: "Вся карта"; onClicked: paletteViewport.fitMap() }
            }
            Label { text: "Цвета — кандидаты, а не распознанные геологические подразделения. Светлая заливка не исключается автоматически. Ручные правки сохраняются."; Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 11; color: "#687383" }
            RowLayout {
                Layout.fillWidth: true
                ActionButton { text: root.appState.paletteBatch ? "← К списку палитр" : "← К карте"; onClicked: {paletteDialog.close();if(root.appState.paletteBatch)backend.showBatchPalettes()} }
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "paletteRunButton"; text: root.appState.paletteBatch ? "Сохранить палитру" : "Создать полигоны"; highlighted: true; enabled: !root.appState.busy && root.paletteModel.some(function(item){return item.enabled})
                    onClicked: { paletteDialog.close(); if(root.appState.paletteBatch)backend.confirmBatchPalette();else backend.previewQuality() } }
            }
        }
    }
    Connections { target: backend; function onPalettePrepared() { paletteDialog.open();if(root.lineColourPending){paletteDialog.linePicking=root.lineColourPending;paletteDialog.picking=true;root.lineColourPending=0} } }
    Dialog {
        id: mapSettings; objectName: "mapSettings"; title: "Настройки"; modal: true; anchors.centerIn: parent; width: 460
        standardButtons: Dialog.Close
        contentItem: ColumnLayout { spacing: 12
            Label {text:"Редактирование";font.bold:true;visible:root.workspaceMode}
            CheckBox {objectName:"floatingActionsToggle";text:"Действия у курсора";visible:root.workspaceMode
                checked:root.appState.floatingActions===true;onToggled:backend.setFloatingActions(checked)}
            Rectangle {visible:root.workspaceMode;Layout.fillWidth:true;height:1;color:"#dce0e6"}
            Label { text: "Подложка в редакторе · Tiles API"; font.bold: true }
                        ActionButton {
                            text: root.appState.yandexKeyConfigured ? "Изменить ключ Tiles API…" : "Ввести ключ Tiles API…"
                            objectName: "configureYandexKey"; Layout.fillWidth: true
                            visible: true
                            enabled: !root.appState.busy; onClicked: yandexKeyDialog.open()
                        }
            Label { text: "Вкладка Яндекс Карт · JavaScript API"; font.bold: true }
            ActionButton { text: "Изменить ключ JavaScript API…"; Layout.fillWidth: true; onClicked: webKeyDialog.open() }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: "Стандартные ключи уже заданы. Личные ключи сохраняются на этом компьютере."; color: "#687383" }
        }
    }
    Dialog {
        id: webKeyDialog; title: "Ключ JavaScript API"; modal: true; anchors.centerIn: parent; width: 460
        onClosed: webKeyInput.text=""
        contentItem: ColumnLayout {
            TextField { implicitHeight: 34; id: webKeyInput; Layout.fillWidth: true; echoMode: TextInput.Password; maximumLength: 256; placeholderText: "Новый ключ JavaScript API" }
            Label { text: root.appState.webMapKeyError; visible: !!text; color: "#a43725"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            RowLayout {
                ActionButton { text: "Стандартный"; onClicked: {if(backend.resetWebMapKey())webKeyDialog.close()} }
                ActionButton { text: "Отмена"; onClicked: webKeyDialog.close() }
                ActionButton { text: "Сохранить"; enabled: !!webKeyInput.text.trim(); onClicked: {if(backend.setWebMapKey(webKeyInput.text))webKeyDialog.close()} }
            }
        }
    }
    TabBar {
        id: modeTabs; objectName: "modeTabs"; visible: false; currentIndex: 0
        onCurrentIndexChanged: root.viewing=currentIndex===0
        TabButton {}
        TabButton {}
        TabButton {}
    }
    ComboBox { implicitHeight: 34; id: editTool; objectName: "editTool"; visible: false; currentIndex: 5
        model: ["Выбор", "Разделение", "Общая граница", "Полигон", "Вершины", "Граница"]
        onCurrentIndexChanged: backend.setEditTool(currentIndex) }
    CheckBox { implicitHeight: 30; id: lassoToggle; objectName: "lassoToggle"; visible: false }
    Dialog { id: autoOptions; objectName: "autoOptions"; title: "Параметры оцифровки"; modal: true; anchors.centerIn: parent; width: 380
        standardButtons: Dialog.Close
        contentItem: ColumnLayout {
                            visible: true; Layout.fillWidth: true; spacing: 10
                            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#687383"; font.pixelSize: 12
                                text: "Пересчёт непроверенных областей. Принятые полигоны, ручные правки и применённые атрибуты сохраняются." }
                            Label { visible: autoProfile.currentIndex === 2; text: "Цвет + исходные границы"; font.bold: true; Layout.fillWidth: true }
                            Label { visible: autoProfile.currentIndex === 2; text: root.appState.qualityReady ? root.appState.qualityPalette.length+" групп заливок · параметры подобраны" : "Палитра и признаки границ будут подобраны автоматически."; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#687383"; font.pixelSize: 12 }
                            ActionButton { objectName: "advancedPaletteButton"; visible: root.appState.qualityReady && autoProfile.currentIndex === 2; text: "Посмотреть палитру…"; Layout.fillWidth: true; enabled: !root.appState.busy; onClicked: paletteDialog.open() }
                            CheckBox { implicitHeight: 30; id: otherMethods; text: "Другие методы"; checked: false }
                            ComboBox { implicitHeight: 34; id: autoProfile; objectName: "autoProfile"; Layout.fillWidth: true; visible: otherMethods.checked
                                model: ["Обычный", "Скан: подавление печати", "Цвет + границы"]; currentIndex: 2; enabled: !root.appState.busy
                                onActivated: backend.discardAuto() }
                            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; visible: autoProfile.currentIndex === 1
                                font.pixelSize: 11; color: "#8b6724"
                                text: "Уменьшает помехи от надписей и штриховки. Может стирать узкие тёмные области — проверьте их на исходнике." }
                            RowLayout {
                                visible: otherMethods.checked && autoProfile.currentIndex !== 2; Layout.fillWidth: true
                                Label { text: "Группы"; Layout.fillWidth: true }
                                ComboBox { implicitHeight: 34; id: groups; model: [2,3,4,5,6,7,8,9,10,11,12,13,14,15,16]; currentIndex: 5; enabled: !root.appState.busy; Layout.preferredWidth: 96; onActivated: backend.discardAuto() }
                            }
                            Label { visible: otherMethods.checked && autoProfile.currentIndex !== 2; text: "Подавление мелких пятен, px"; font.pixelSize: 11; color: "#687383" }
                            SpinBox { id: minimum; visible: otherMethods.checked && autoProfile.currentIndex !== 2; from: 1; to: 1000; stepSize: 20; value: 80; editable: true; enabled: !root.appState.busy; Layout.fillWidth: true; onValueModified: backend.discardAuto() }
                            ActionButton { objectName: "advancedAutoRun"; text: autoProfile.currentIndex === 2 ? "Оцифровать карту" : "Рассчитать предпросмотр"; highlighted: true; Layout.fillWidth: true
                                enabled: root.appState.rasterUrl !== "" && !root.appState.busy; onClicked: { autoOptions.close(); modeTabs.currentIndex=0; root.request("run") } }
                            ProgressBar { visible: root.appState.qualityBusy; from: 0; to: 100; value: root.appState.qualityProgress; Layout.fillWidth: true }
                            Label { visible: root.appState.qualityBusy; text: root.appState.qualityStage + (root.appState.qualityCancelPending ? "" : " · " + root.appState.qualityETA); Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 12 }
                            ActionButton { objectName: "cancelQualityButton"; visible: root.appState.qualityBusy; text: "Остановить расчёт"; Layout.fillWidth: true; enabled: !root.appState.qualityCancelPending; onClicked: backend.cancelQuality() }
                        }
    }
    Dialog {
        id:brushDialog;objectName:"attributeBrushDialog"
        title:"Поля для кисти";modal:true;anchors.centerIn:parent;width:460
        background:Rectangle {color:"white";border.color:"#dce0e6";radius:6}
        closePolicy:Popup.CloseOnEscape
        enter: Transition {}
        exit: Transition {}
        property var chosen: []
        onAboutToShow: {
            chosen=attributeBrushFields.length?attributeBrushFields.slice():(attributeBrushSample.fields||[]).map(field=>field.key)
            brushOnlyEmpty.checked=attributeBrushOnlyEmpty
        }
        onOpened:applyBrushFields.forceActiveFocus()
        onClosed:{
            if(!attributeBrushFields.length)clearAttributeBrushSample()
            viewport.forceActiveFocus()
        }
        footer:RowLayout {
            Item {Layout.fillWidth:true}
            ActionButton {text:"Отмена";onClicked:brushDialog.close()}
            ActionButton {
                id:applyBrushFields;objectName:"applyBrushFields";text:"Использовать"
                highlighted:true;enabled:brushDialog.chosen.length>0;Layout.rightMargin:12;Layout.bottomMargin:10
                onClicked:{
                    attributeBrushFields=brushDialog.chosen.slice()
                    attributeBrushOnlyEmpty=brushOnlyEmpty.checked
                    brushDialog.close()
                }
            }
        }
        Shortcut {sequences:["Return","Enter"];enabled:brushDialog.visible&&!helpDialog.visible&&applyBrushFields.enabled;onActivated:applyBrushFields.clicked()}
        contentItem:ColumnLayout {
            Label {text:"Образец · полигон № "+(root.attributeBrushSample.id||"");font.bold:true}
            ScrollView {
                Layout.fillWidth:true;Layout.preferredHeight:Math.min(260,fieldOptions.implicitHeight)
                contentWidth:availableWidth;clip:true
                ColumnLayout {
                    id:fieldOptions;width:parent.width
                    Repeater {
                        model:root.attributeBrushSample.fields||[]
                        CheckBox {
                            required property var modelData
                            objectName:"brushField_"+modelData.key;Layout.fillWidth:true
                            text:modelData.label+" · "+modelData.display
                            contentItem:Label {text:parent.text;leftPadding:parent.indicator.width+7;elide:Text.ElideRight;verticalAlignment:Text.AlignVCenter}
                            checked:brushDialog.chosen.includes(modelData.key)
                            onToggled:{
                                var values=brushDialog.chosen.filter(key=>key!==modelData.key)
                                if(checked)values.push(modelData.key)
                                brushDialog.chosen=values
                            }
                        }
                    }
                }
            }
            CheckBox {id:brushOnlyEmpty;objectName:"brushOnlyEmpty";text:"Заполнять только пустые поля"}
        }
    }
    Dialog {
        id: helpDialog; objectName: "helpDialog"; title: "GeoTrace " + backend.releaseLabel + " · справка"
        anchors.centerIn: parent; width: 620; modal: true; focus: true; standardButtons: Dialog.Close
        closePolicy: Popup.CloseOnEscape
        onOpened: helpCloseButton.forceActiveFocus()
        Shortcut { sequences: ["Escape"]; enabled: helpDialog.visible; onActivated: helpDialog.close() }
        background: Rectangle { color: "#ffffff"; border.color: "#dce0e6"; radius: 4 }
        header: Label { text: helpDialog.title; padding: 18; bottomPadding: 12; font.pixelSize: 18; font.bold: true; color: "#252f3d" }
        footer: Item {implicitHeight:50
            RowLayout {anchors.fill:parent;anchors.leftMargin:18;anchors.rightMargin:18;spacing:8
                ActionButton {text:"Руководство ↗";onClicked:root.workspaceMode?backend.openManual():Qt.openUrlExternally("https://github.com/TheJakSin/GeoTrace/blob/main/docs/USER_GUIDE.md")}
                ActionButton {text:"Обновления…";onClicked:{helpDialog.close();root.openWorkspacePanel("updates")}}
                ActionButton {text:"О программе…";onClicked:{helpDialog.close();root.openWorkspacePanel("about")}}
                Item {Layout.fillWidth:true}
                ActionButton {id:helpCloseButton;text:"Закрыть";shortcutLabel:"Esc";onClicked:helpDialog.close()}
            }
        }
        contentItem: ColumnLayout { spacing: 14
            Label { text: "Работа с картой"; font.bold: true }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: "Начните с просмотра. Откройте «Листы» и выберите сценарий обработки и область. Спорные участки собраны в «Проверке». Правки можно отменять." }
            GridLayout { columns: 2; columnSpacing: 28; rowSpacing: 7
                Label { text: "Q / V / L"; font.bold: true } Label { text: "Просмотр / выбор / лассо" }
                Label { text: "B / C / P / N"; font.bold: true } Label { text: "Граница / разделение / полигон / вершины" }
                Label { text: root.workspaceMode?"D / K / R / H":"D / K / R"; font.bold: true } Label { text: root.workspaceMode?"Обработка / листы / проверка / кисть атрибутов":"Оцифровка / палитра / проверка" }
                Label { text: "G / A / T"; font.bold: true } Label { text: "Слои / атрибуты / таблица" }
                Label { text: "[ / ]"; font.bold: true } Label { text: "Предыдущий / следующий участок проверки" }
                Label { text: "Shift"; font.bold: true } Label { text: "Короткое нажатие: исходник / результат" }
                Label { text: "F / + / −"; font.bold: true } Label { text: "Вся карта / приблизить / отдалить" }
                Label { text: "Enter"; font.bold: true } Label { text: "Предпросмотр, применение или объединение" }
                Label { text: "Esc / Backspace"; font.bold: true } Label { text: "Сбросить линию или выбор / убрать точку" }
                Label { text: root.commandKey+"+N / O / S / Shift+S"; font.bold: true } Label { text: "Новый проект / открыть / сохранить / сохранить как" }
                Label { text: root.commandKey+"+Z / "+root.redoKey; font.bold: true } Label { text: "Отменить / повторить" }
                Label {visible:root.workspaceMode;text:root.commandKey+"+K";font.bold:true} Label {visible:root.workspaceMode;text:"Найти действие или окно проекта"}
                Label { text: root.commandKey+"+Enter / "+root.commandKey+"+Shift+Enter"; font.bold: true } Label { text: "Сохранить атрибуты / сразу применить правку" }
                Label { text: "F1"; font.bold: true } Label { text: "Открыть эту справку" }
            }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#566273"
                text: "Колесо меняет масштаб. Средняя кнопка перемещает карту в любом инструменте; в просмотре можно тянуть левой. Лассо с Shift добавляет полигоны к выбору. Клавиши инструментов работают и в русской раскладке; при вводе текста они отключены." }
            Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#566273"
                text: "«Тянуть» перемещает общую границу. «Притянуть» подсвечивает участок, который станет общим. Чтобы передать часть площади между соседями, потяните границу внутрь полигона. В инструменте «Вершины» режим «Тянуть» переносит одну вершину." }
        }
    }
    Shortcut { autoRepeat: false; sequences: ["F1"]; onActivated: helpDialog.open() }
    Shortcut { autoRepeat: false; sequences: ["Q", "Й"]; enabled: root.mapKeysEnabled; onActivated: root.chooseView() }
    Shortcut { autoRepeat: false; sequences: ["V", "М"]; enabled: root.mapKeysEnabled; onActivated: root.chooseTool(0,false) }
    Shortcut { autoRepeat: false; sequences: ["L", "Д"]; enabled: root.mapKeysEnabled && !root.appState.lineMode; onActivated: root.chooseTool(0,true) }
    Shortcut { autoRepeat: false; sequences: ["B", "И"]; enabled: root.mapKeysEnabled; onActivated: root.chooseTool(5,false) }
    Shortcut { autoRepeat: false; sequences: ["C", "С"]; enabled: root.mapKeysEnabled; onActivated: root.chooseTool(1,false) }
    Shortcut { autoRepeat: false; sequences: ["P", "З"]; enabled: root.mapKeysEnabled; onActivated: root.chooseTool(3,false) }
    Shortcut { autoRepeat: false; sequences: ["N", "Т"]; enabled: root.mapKeysEnabled; onActivated: root.chooseTool(4,false) }
    Shortcut { autoRepeat: false; sequences: ["D", "В"]; enabled: root.mapKeysEnabled; onActivated: {if(root.workspaceMode)root.openWorkspacePanel("sheets");else{modeTabs.currentIndex=0;root.request("run")}} }
    Shortcut { autoRepeat: false; sequences: ["K", "Л"]; enabled: root.mapKeysEnabled && (root.workspaceMode || root.appState.qualityReady); onActivated: {if(root.workspaceMode)root.openWorkspacePanel("sheets");else paletteDialog.open()} }
    Shortcut { autoRepeat: false; sequences: ["R", "К"]; enabled: root.mapKeysEnabled && !root.appState.lineMode && root.appState.reviewCount>0; onActivated: root.reviewOpen=!root.reviewOpen }
    Shortcut { autoRepeat: false; sequences: ["[", "Х"]; enabled: root.mapKeysEnabled && root.reviewOpen && reviewPanel.navigationReady && root.appState.reviewPosition>1; onActivated: {backend.previousReviewSite();reviewPanel.selectTool()} }
    Shortcut { autoRepeat: false; sequences: ["]", "Ъ"]; enabled: root.mapKeysEnabled && root.reviewOpen && reviewPanel.navigationReady && root.appState.reviewPosition<root.appState.reviewCount; onActivated: {backend.nextReviewSite();reviewPanel.selectTool()} }
    Shortcut { autoRepeat: false; sequences: ["G", "П"]; enabled: root.mapKeysEnabled; onActivated: root.toggleLayers() }
    Shortcut { autoRepeat: false; sequences: ["A", "Ф"]; enabled: root.mapKeysEnabled; onActivated: {root.polygonInspector=false;root.attributesPinned=!root.attributesPinned} }
    Shortcut {autoRepeat:false;sequences:["H","Р"];enabled:root.mapKeysEnabled&&root.attributeBrushAvailable;onActivated:root.chooseAttributeBrush()}
    Shortcut { autoRepeat: false; sequences: ["T", "Е"]; enabled: root.mapKeysEnabled && !root.appState.lineMode && root.appState.count>0; onActivated: polygonDialog.open() }
    Shortcut { autoRepeat: false; sequences: ["F", "А"]; enabled: root.mapKeysEnabled; onActivated: viewport.fit() }
    Shortcut { autoRepeat: true; sequences: ["+", "="]; enabled: root.mapKeysEnabled; onActivated: viewport.zoomAtCenter(1.3) }
    Shortcut { autoRepeat: true; sequences: ["-"]; enabled: root.mapKeysEnabled; onActivated: viewport.zoomAtCenter(1/1.3) }
    Shortcut { autoRepeat: false; sequences: ["Escape"]
        enabled: root.mapKeysEnabled || root.mapEscapeEnabled && (mapMouse.edgeDragging || mapMouse.vertexBrush || mapMouse.selectingVertices || mapMouse.draftIndex>=0)
        onActivated: root.escapeMap() }
    Shortcut { autoRepeat: false; sequences: ["Backspace"]; enabled: root.mapKeysEnabled && (root.lineEditing || root.appState.editPoints.length>0); onActivated: {if(root.lineEditing)backend.removeLinePoint();else backend.removeEditPoint()} }
    Shortcut { autoRepeat: false; sequences: ["Return","Enter"]; enabled: root.mapKeysEnabled && (root.appState.autoReady || !root.viewing) && !root.originalOnly && !root.attributeBrushMode; onActivated: root.finishEdit() }
    Shortcut { autoRepeat:false; sequences:["Ctrl+Shift+Return","Ctrl+Shift+Enter"]; enabled:root.workspaceMode&&root.mapKeysEnabled&&!root.originalOnly&&!root.viewing&&!root.attributeBrushMode; onActivated:root.applyEditNow() }
    Shortcut { autoRepeat: false; sequences: ["Ctrl+Return", "Ctrl+Enter"]; enabled: attributesPanel.visible && attributesPanel.scopeData.count>0 && !root.appState.busy && !root.autosavePaused && !polygonDialog.visible && workspaceTabs.currentIndex===0; onActivated: applyAttributesButton.clicked() }
    Shortcut { autoRepeat:false; sequences:[StandardKey.New]; enabled:root.workspaceMode&&!root.autosavePaused&&!polygonDialog.visible&&!root.appState.busy;onActivated:root.request("newProject") }
    Shortcut { autoRepeat: false; sequences: [StandardKey.Open]; enabled: !root.appState.busy && !root.autosavePaused && !polygonDialog.visible; onActivated: root.request("open") }
    Shortcut { autoRepeat: false; sequences: [StandardKey.Undo]; enabled: !root.autosavePaused && !root.textInputFocused() && !root.appState.busy; onActivated: backend.undo() }
    Shortcut { autoRepeat: false; sequences: [StandardKey.Redo]; enabled: !root.autosavePaused && !root.textInputFocused() && !root.appState.busy; onActivated: backend.redo() }
    Shortcut { autoRepeat: false; sequences: [StandardKey.Save]; enabled: root.appState.rasterUrl !== "" && !root.appState.busy && !root.autosavePaused && !polygonDialog.visible; onActivated: root.saveProject() }
    Shortcut { autoRepeat: false; sequences: [StandardKey.SaveAs]; enabled: root.appState.rasterUrl !== "" && !root.appState.busy && !root.autosavePaused && !polygonDialog.visible; onActivated: projectSaveDialog.open() }

    ColumnLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            Layout.fillWidth: true; Layout.preferredHeight: 48; color: "#ffffff"
            RowLayout {
                id: headerLeft; anchors.left: parent.left; anchors.leftMargin: 14; anchors.verticalCenter: parent.verticalCenter; spacing: 16
                RowLayout {spacing:7
                    Image {source:"icons/geotrace-mark.svg";Layout.preferredWidth:27;Layout.preferredHeight:27;sourceSize.width:54;sourceSize.height:54}
                    Label { text: "GeoTrace"; color: "#252b34"; font.pixelSize: 20; font.bold: true }
                }
                Label { visible:root.workspaceMode;text:backend.releaseLabel.split(" · ")[0];color:"#7b8593";font.pixelSize:10 }
                TabBar {
                    id: workspaceTabs; objectName: "workspaceTabs"; Layout.preferredWidth: 205; Layout.preferredHeight: 32; clip: true
                    background: Item {}
                    component WorkspaceTab: TabButton {
                        id: tab; height: 32; padding: 7; hoverEnabled: true
                        contentItem: Label { text: tab.text; font.pixelSize: 12; color: tab.checked ? "#28549c" : "#687383"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { color: tab.hovered ? "#f0f3f8" : "transparent"
                            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 2; color: "#356ac3"; visible: tab.checked }
                        }
                        ToolTip.visible: hovered; ToolTip.delay: 550; ToolTip.text: text==="Карта" ? "Оцифровка и правка карты" : "Обзор проекта на Яндекс Картах"
                    }
                    WorkspaceTab { objectName: "digitizerTab"; text: "Карта" }
                    WorkspaceTab { objectName: "yandexWebTab"; text: "Яндекс Карты" }
                    onCurrentIndexChanged: {
                        if (currentIndex===1 && !root.webMapOpened) { root.webMapOpened=true;backend.openWebMap() }
                    }
                }
            }
            Label {
                objectName: "projectTitle"; anchors.centerIn: parent
                width: Math.max(80,parent.width-2*Math.max(headerLeft.width+28,headerRight.width+28))
                text: (root.appState.dirty ? "●  " : "")+(root.appState.projectName || (root.appState.tutorialActive ? "Учебный проект" : root.appState.filename || "Новый проект"))
                color: "#252f3d"; font.bold: true; font.pixelSize: 14; elide: Text.ElideMiddle; horizontalAlignment: Text.AlignHCenter
                ToolTip.visible: titleHover.hovered; ToolTip.delay: 550; ToolTip.text: text
                HoverHandler { id: titleHover }
            }
            RowLayout {
                id: headerRight; anchors.right: parent.right; anchors.rightMargin: 14; anchors.verticalCenter: parent.verticalCenter; spacing: 6
                ActionButton { text: "Открыть…"; description: "Открыть карту или проект"; shortcutLabel: root.commandKey+"+O"; enabled: !root.appState.busy; onClicked: root.request("open") }
                ActionButton { text: "Сохранить"; objectName: "saveProjectButton"; shortcutLabel: root.commandKey+"+S"; highlighted: true
                    enabled: !!root.appState.rasterUrl && !root.appState.busy; onClicked: root.saveProject() }
                ActionButton { text: "↶"; objectName: "undoButton"; description: "Отменить действие"; shortcutLabel: root.commandKey+"+Z"
                    enabled: root.appState.canUndo && !root.appState.busy; onClicked: backend.undo() }
                ActionButton { text: "↷"; objectName: "redoButton"; description: "Повторить действие"; shortcutLabel: root.redoKey
                    enabled: root.appState.canRedo && !root.appState.busy; onClicked: backend.redo() }
                ActionButton { text: "Проект ▾"; objectName: "projectMenuButton"; onClicked: projectMenu.popup()
                    Menu { id: projectMenu
                        MenuItem {text:"Новый проект";onTriggered:root.request("newProject")}
                        MenuItem {text:"Закрыть проект";enabled:!!root.appState.rasterUrl;onTriggered:root.request("closeProject")}
                        MenuSeparator {}
                        Menu {title:"Листы и участок";enabled:!root.appState.busy
                            MenuItem {text:"Добавить карты…";onTriggered:root.openWorkspacePanel("add")}
                            MenuItem {text:"Листы проекта…";onTriggered:root.openWorkspacePanel("sheets")}
                            MenuItem {text:"Добавить участок KML…";onTriggered:root.openWorkspacePanel("kml")}
                        }
                        Menu {title:"Объекты";enabled:!!root.appState.rasterUrl&&!root.appState.busy
                            MenuItem {text:"Группы полигонов…";onTriggered:root.openWorkspacePanel("classes")}
                            MenuItem {text:"Сопоставить группы листов…";onTriggered:root.openWorkspacePanel("groups")}
                            MenuItem {text:"Сглаживание границ…";onTriggered:root.openWorkspacePanel("smooth")}
                            MenuSeparator {}
                            MenuItem {text:"Поля полигонов…";onTriggered:schemaManager.open()}
                            MenuItem {text:"Линии и разломы…";onTriggered:root.openWorkspacePanel("lines")}
                            MenuItem {text:"Поля линий…";onTriggered:root.openWorkspacePanel("lineFields")}
                        }
                        Menu {title:"Проверка";enabled:!!root.appState.rasterUrl&&!root.appState.busy
                            MenuItem {text:"Сомнительные участки";onTriggered:root.reviewOpen=true}
                            MenuItem {text:"Проверить покрытие";onTriggered:backend.checkTopology()}
                            MenuItem {text:"Стыки и покрытие";onTriggered:root.openWorkspacePanel("seams")}
                            MenuItem {text:"Сводка участка…";onTriggered:root.openWorkspacePanel("summary")}
                        }
                        Menu {title:"Экспорт";enabled:!!root.appState.rasterUrl&&!root.appState.busy
                            MenuItem {text:"Макет карты…";onTriggered:root.openWorkspacePanel("layout")}
                            MenuItem {text:"GeoPackage…";enabled:root.appState.count>0||(root.appState.lineCount||0)>0;onTriggered:saveDialog.open()}
                        }
                        MenuSeparator {}
                        MenuItem {text:"Сохранить как…";enabled:!!root.appState.rasterUrl&&!root.appState.busy;onTriggered:projectSaveDialog.open()}
                        MenuItem {text:"Сохранить с исходниками…";enabled:!!root.appState.rasterUrl&&!root.appState.busy;onTriggered:workspaceOverlay.item.savePortable()}
                        MenuItem {text:"Контрольные сохранения…";enabled:!!root.appState.rasterUrl&&!root.appState.busy;onTriggered:root.openWorkspacePanel("checkpoints")}
                    }
                }
                ActionButton {text:"⚙";objectName:"openMapSettings";description:"Настройки";onClicked:mapSettings.open()}
                ActionButton { text: "?"; objectName: "helpButton"; description: "Краткая справка"; shortcutLabel: "F1"; onClicked: helpDialog.open() }
            }
        }

        RowLayout {
            visible: workspaceTabs.currentIndex===0
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 1
            Rectangle { objectName:"toolRail";Layout.preferredWidth:42;Layout.fillHeight:true;color:"#f4f5f7"
                Column { anchors.top: parent.top; anchors.topMargin: 6; anchors.horizontalCenter: parent.horizontalCenter; spacing: 4
                    MapTool { objectName: "viewToolButton"; iconName: "view"; width: 34; height: 34
                        Accessible.name: "Просмотр"; description: "Перемещение карты без выбора полигонов"; shortcutLabel: "Q"
                        highlighted: root.viewing; onClicked: root.chooseView() }
                    Repeater { model: ["↖", "⌁", "↔", "╱", "⬡", "◇"]
                        delegate: MapTool { required property int index; required property string modelData
                            iconName: ["cursor","lasso","boundary","split","polygon","vertices"][index]
                            objectName: "toolButton_"+index;visible:!root.appState.lineMode; width: 34; height: 34; implicitHeight: 34; leftPadding: 0; rightPadding: 0; text: modelData
                            Accessible.name: root.lineEditing ? ["Выбрать линию","Выбрать линию","Переместить линию","Разделить линию","Создать линию","Изменить вершину линии"][index] : ["Выбрать полигоны", "Лассо", "Изменить границу", "Разделить полигон", "Создать полигон", "Изменить вершины"][index]
                            description: ["Щёлкайте по полигонам для выбора","Выберите полигоны обводкой","Перетяните общую границу","Нарисуйте линию разделения","Обведите новый полигон","Переместите вершину"][index]; shortcutLabel: ["V","L","B","C","P","N"][index]
                            highlighted: !root.viewing && modeTabs.currentIndex===2 && editTool.currentIndex===[0,0,5,1,3,4][index] && (index>1 || lassoToggle.checked===(index===1))
                            enabled: !root.appState.busy && !!root.appState.rasterUrl; onClicked: root.chooseTool([0,0,5,1,3,4][index],index===1)
                        }
                    }
                    Repeater {
                        model: root.workspaceMode && root.appState.lineMode ? [
                            {tool:"select",icon:"cursor",label:"Выбрать линию",shortcut:"V"},
                            {tool:"draw",icon:"polyline",label:"Нарисовать линию",shortcut:"P"},
                            {tool:"drag",icon:"boundary",label:"Перетянуть линию",shortcut:"B"},
                            {tool:"vertex",icon:"vertices",label:"Редактировать вершины линии",shortcut:"N"},
                            {tool:"split",icon:"split",label:"Разделить линию",shortcut:"C"}
                        ] : []
                        delegate: MapTool {
                            required property var modelData
                            objectName:"lineTool_"+modelData.tool
                            iconName:modelData.icon;width:34;height:34
                            Accessible.name:modelData.label;shortcutLabel:modelData.shortcut
                            highlighted:!root.viewing && (root.appState.lineTool===modelData.tool ||
                                modelData.tool==="vertex" && ["insert","remove_vertex"].includes(root.appState.lineTool))
                            enabled:!!root.appState.rasterUrl&&!root.appState.busy &&
                                (modelData.tool==="select" || !root.appState.lineLocked)
                            onClicked:root.chooseLineTool(modelData.tool)
                        }
                    }
                    Rectangle { width: 26; height: 1; color: "#d9dde3"; anchors.horizontalCenter: parent.horizontalCenter }
                    MapTool { iconName: "layers"; objectName: "layersButton"; width: 34; leftPadding: 0; rightPadding: 0; highlighted: root.sidebarOpen
                        Accessible.name: "Слои"; description: "Показать / скрыть слои"; shortcutLabel: "G"
                        onClicked: root.toggleLayers() }
                }
            }
            Rectangle {
                id: toolsSidebar; objectName: "toolsSidebar"; visible: root.sidebarOpen
                parent: viewport; anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom; z: 120
                width: 230; color: "#ffffff"
                MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function(wheel){wheel.accepted=true} }
                RowLayout {
                    id: layersHeader; objectName: "layersHeader"
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 12; height: 34
                    Label { text: "Слои"; font.bold: true; font.pixelSize: 15; Layout.fillWidth: true; Layout.minimumWidth: 0; elide: Text.ElideRight }
                    ActionButton { text: "×"; description: "Закрыть слои"; objectName: "closeLayers"; Layout.preferredWidth: 30; onClicked: root.sidebarOpen=false }
                }
                ScrollView {
                    id: sidebarScroll; objectName: "sidebarScroll"
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    anchors.top: layersHeader.bottom; anchors.leftMargin: 16; anchors.rightMargin: 16; anchors.bottomMargin: 16; anchors.topMargin: 4; clip: true
                    contentWidth: availableWidth
                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AlwaysOn; width: 6
                        background: Rectangle { color: "#f0f2f5"; radius: 3 }
                        contentItem: Rectangle { implicitWidth: 6; radius: 3; color: parent.pressed ? "#356ac3" : "#b4bfce" }
                    }
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    ColumnLayout {
                        width: sidebarScroll.availableWidth - 12; spacing: 10


                        ColumnLayout { visible: true; Layout.fillWidth: true; spacing: 8
                        Rectangle { Layout.fillWidth: true; height: 1; color: "#dce0e6" }
                        ColumnLayout {visible:root.workspaceMode;Layout.fillWidth:true
                            Label {text:"ЛИСТЫ";color:"#687383";font.pixelSize:10}
                            Repeater {model:root.appState.sheets||[]
                                delegate:CheckBox {required property var modelData;Layout.fillWidth:true;implicitHeight:30;text:modelData.name;checked:modelData.visible;enabled:!root.appState.busy
                                    contentItem:Label {text:parent.text;leftPadding:parent.indicator.width+6;verticalAlignment:Text.AlignVCenter;elide:Text.ElideRight;color:"#303944"}
                                    onClicked:backend.setSheetVisible(modelData.id,checked)}}
                            ActionButton {text:"Управление листами…";Layout.fillWidth:true;onClicked:root.openWorkspacePanel("sheets")}
                            CheckBox {text:"Линии · "+(root.appState.lineCount||0);checked:root.appState.lineVisible!==false;onClicked:backend.setWorkspaceLayer("lineVisible",checked)}
                            CheckBox {text:"Заблокировать линии";checked:root.appState.lineLocked===true;onClicked:backend.setWorkspaceLayer("lineLocked",checked)}
                            CheckBox {text:"Заблокировать полигоны";checked:root.appState.polygonsLocked===true;onClicked:backend.setWorkspaceLayer("polygonsLocked",checked)}
                        }
                        Label { text: "ВИДИМОСТЬ И ПРОЗРАЧНОСТЬ"; color: "#687383"; font.pixelSize: 10; font.letterSpacing: 1.5 }
                        RowLayout { Layout.fillWidth: true
                        CheckBox { implicitHeight: 30;
                            id: rasterVisible; objectName: "rasterVisible"; text: "Исходная карта"
                            checked: root.appState.layerSettings.raster_visible; enabled: !root.appState.busy
                            onClicked: backend.setLayer("raster_visible", checked)
                        }
                            Item { Layout.fillWidth: true }
                            Label { text: Math.round(rasterOpacity.value*100)+"%"; color: "#687383" }
                        }
                        Slider {
                            id: rasterOpacity; objectName: "rasterOpacity"; implicitHeight: 24; from: 0; to: 1
                            value: root.appState.layerSettings.raster_opacity; Layout.fillWidth: true; enabled: !root.appState.busy
                            onMoved: backend.setLayer("raster_opacity", value)
                        }
                        RowLayout { Layout.fillWidth: true
                        CheckBox { implicitHeight: 30;
                            id: overlayVisible; objectName: "overlayVisible"; text: "Полигоны"
                            checked: root.appState.layerSettings.polygons_visible
                            enabled: (root.appState.count > 0 || root.appState.autoReady) && !root.appState.busy
                            onClicked: backend.setLayer("polygons_visible", checked)
                        }
                            Item { Layout.fillWidth: true }
                            Label { text: Math.round(opacitySlider.value*100)+"%"; color: "#687383" }
                        }
                        Slider {
                            id: opacitySlider; objectName: "opacitySlider"; implicitHeight: 24; from: 0; to: 1
                            value: root.appState.layerSettings.polygons_opacity; Layout.fillWidth: true; enabled: !root.appState.busy
                            onMoved: backend.setLayer("polygons_opacity", value)
                        }
                        RowLayout {Layout.fillWidth:true
                            Label {text:"ГРУППЫ ПОЛИГОНОВ";color:"#687383";font.pixelSize:10;Layout.fillWidth:true}
                            ActionButton {text:"Изменить…";visible:root.workspaceMode;onClicked:root.openWorkspacePanel("classes")}
                        }
                        Repeater {
                            model: root.appState.colors
                            delegate: RowLayout {
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true; height: 22
                                Rectangle {objectName:"layerGroupSwatch"+(index+1); width: 20; height: 20; radius: 4; color: modelData.color; border.color: "#aebfbd";MouseArea {anchors.fill:parent;onClicked:root.editGroup(index+1)} }
                                Label { text: modelData.label; Layout.fillWidth: true;Layout.minimumWidth:0;elide:Text.ElideRight; font.pixelSize: 12;MouseArea {anchors.fill:parent;onClicked:{root.attributesPinned=true;attributeTarget.currentIndex=1;attributeGroup.currentIndex=index+1}} }
                                Label { text: modelData.count; color: "#687383"; font.pixelSize: 11 }
                            }
                        }
                        CheckBox { implicitHeight: 30;
                            id: basemapVisible; objectName: "basemapVisible"; text: "Подложка"
                            checked: root.appState.layerSettings.basemap_visible
                            enabled: !!root.appState.rasterUrl && !root.appState.busy
                            onClicked: {
                                backend.setLayer("basemap_visible", checked)
                                if (checked && root.appState.layerSettings.basemap_source === "local" && !root.appState.layerSettings.basemap_file)
                                    basemapFileDialog.open()
                                if (checked && root.appState.layerSettings.basemap_source === "yandex" && !root.appState.yandexKeyConfigured)
                                    yandexKeyDialog.open()
                            }
                        }
                        ComboBox { implicitHeight: 34;
                            id: basemapSource; objectName: "basemapSource"; Layout.fillWidth: true
                            model: ["Спутник EOX · 2016", "Яндекс · схема", "Свой GeoTIFF"]
                            currentIndex: root.appState.layerSettings.basemap_source === "local" ? 2 : root.appState.layerSettings.basemap_source === "yandex" ? 1 : 0
                            enabled: !!root.appState.rasterUrl && !root.appState.busy
                            onActivated: {
                                backend.setLayer("basemap_source", ["eox2016", "yandex", "local"][currentIndex])
                                if (currentIndex === 2 && !root.appState.layerSettings.basemap_file) basemapFileDialog.open()
                                if (currentIndex === 1 && !root.appState.yandexKeyConfigured) yandexKeyDialog.open()
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            ActionButton {
                                text: "Выбрать снимок…"; objectName: "openBasemapFile"
                                visible: basemapSource.currentIndex === 2; Layout.fillWidth: true
                                enabled: !!root.appState.rasterUrl && !root.appState.busy
                                onClicked: basemapFileDialog.open()
                            }
                            ActionButton {
                                text: "Обновить"; objectName: "refreshBasemap"
                                visible: basemapVisible.checked; enabled: !root.appState.basemapLoading
                                onClicked: backend.refreshBasemap()
                            }
                        }
                        Label {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap; textFormat: Text.PlainText
                            visible: basemapVisible.checked
                            text: root.appState.basemapError || (root.appState.basemapLoading ? "Загружаю подложку…" : root.appState.basemapNote)
                            color: root.appState.basemapError ? "#a43725" : "#687383"; font.pixelSize: 11
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            ActionButton {
                                text: "Обрезать KML"; objectName: "loadAreaButton"; Layout.fillWidth: true
                                enabled: !!root.appState.rasterUrl && !root.appState.busy
                                onClicked: areaFileDialog.open()
                            }
                            ActionButton {
                                text: "Вернуть"; objectName: "clearAreaButton"
                                enabled: !!root.appState.areaName && !root.appState.busy
                                ToolTip.visible: hovered
                                ToolTip.text: "Вернуть карту целиком. Для восстановления полигонов используйте отмену обрезки."
                                onClicked: backend.clearArea()
                            }
                        }
                        Label {
                            Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 11
                            text: root.appState.areaName || "Обработка всей карты"; color: "#687383"
                        }
                        CheckBox { implicitHeight: 30;
                            id: areaVisible; objectName: "areaVisible"; text: "Граница области"
                            checked: root.appState.layerSettings.area_visible
                            enabled: !!root.appState.areaName && !root.appState.busy
                            onClicked: backend.setLayer("area_visible", checked)
                        }
                        CheckBox { implicitHeight: 30; text: "Подсветка сомнений"; checked: showReviewMark.checked
                            enabled: root.reviewOpen && root.appState.reviewCount>0; onClicked: showReviewMark.checked=checked }
                        }

                    }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; Layout.fillHeight: true; spacing: 0
                Flow { Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4; padding: 4
                    Rectangle {
                        id:objectToolSwitch;objectName:"objectToolSwitch";visible:root.workspaceMode
                        color:"#e7edf5";border.color:"#d4ddea";radius:5
                        width:toolModes.implicitWidth+4;height:34
                        Row {id:toolModes;anchors.centerIn:parent;spacing:2
                            ActionButton {objectName:"polygonToolsMode";text:"Полигоны";highlighted:!root.appState.lineMode
                                enabled:!!root.appState.rasterUrl&&!root.appState.busy;onClicked:root.switchObjectTools(false)}
                            ActionButton {objectName:"lineToolsMode";text:"Линии";highlighted:root.appState.lineMode===true
                                enabled:!!root.appState.rasterUrl&&!root.appState.busy;onClicked:root.switchObjectTools(true)}
                        }
                    }
                    Item {visible:root.workspaceMode;width:7;height:1}
                    ActionButton {visible:root.workspaceMode;text:"Листы";objectName:"workspaceSheetsButton";description:"Листы проекта и способы оцифровки";shortcutLabel:"D";enabled:!root.appState.busy;onClicked:root.openWorkspacePanel("sheets")}
                    ActionButton {visible:!root.workspaceMode&&!root.appState.lineMode; text: "Оцифровать"; description: "Подготовить автоматическую оцифровку"; shortcutLabel: "D"; objectName: "autoPreviewButton"; enabled: !!root.appState.rasterUrl && !root.appState.busy
                        onClicked: {modeTabs.currentIndex=0; root.request("run")} }
                    ActionButton {visible:!root.workspaceMode&&!root.appState.lineMode; text: "Палитра"; objectName: "openPaletteButton"; shortcutLabel: "K"; description: "Подготовить группы цветов"; enabled: root.appState.qualityReady && !root.appState.busy; onClicked: paletteDialog.open() }
                    ActionButton {visible:!root.appState.lineMode; text: "Проверка · "+root.appState.reviewCount; objectName: "reviewToggle"; shortcutLabel: "R"; description: "Открыть / закрыть проверку"; highlighted: root.reviewOpen; enabled: root.appState.reviewCount>0
                        onClicked: root.reviewOpen=!root.reviewOpen }
                    ActionButton { id: compareButton; objectName: "compareOriginalButton"; text: root.originalOnly ? "Исходник" : "Результат"; highlighted: root.originalOnly; enabled: !!root.appState.rasterUrl
                        onClicked: root.originalOnly=!root.originalOnly; description: "Исходник / результат"; shortcutLabel: "Shift" }
                    ActionButton {visible:!root.appState.lineMode; text: "Таблица"; objectName: "openTableButton"; shortcutLabel: "T"; description: "Открыть таблицу полигонов"; enabled: root.appState.count>0 && !root.appState.busy; onClicked: polygonDialog.open() }
                    ActionButton {text:root.appState.lineMode?"Атрибуты линий":"Атрибуты";objectName:root.appState.lineMode?"linePropertiesAction":"attributesToggle"
                        shortcutLabel:"A";description:"Показать / скрыть атрибуты";highlighted:root.attributesPinned;onClicked:{root.polygonInspector=false;root.attributesPinned=!root.attributesPinned}}
                    ActionButton {objectName:"attributeBrushButton";visible:root.workspaceMode&&!root.appState.lineMode;text:"Кисть";shortcutLabel:"H"
                        description:"Взять поля с образца и перенести их на другие полигоны";enabled:root.attributeBrushAvailable
                        highlighted:root.attributeBrushMode;onClicked:root.chooseAttributeBrush()}
                    ActionButton {text:"Типы и цвет…";visible:root.workspaceMode&&root.appState.lineMode;onClicked:root.openWorkspacePanel("lines")}
                    ActionButton { text: "−"; objectName: "zoomOutButton"; description: "Уменьшить карту"; shortcutLabel: "−"; onClicked: viewport.zoomAtCenter(1/1.3) }
                    ActionButton { text: "Вписать"; objectName: "fitMapButton"; description: "Показать всю карту"; shortcutLabel: "F"; onClicked: viewport.fit() }
                    ActionButton { text: "+"; objectName: "zoomInButton"; description: "Увеличить карту"; shortcutLabel: "+"; onClicked: viewport.zoomAtCenter(1.3) }
                    ActionButton {text:"Параметры оцифровки";visible:!root.workspaceMode&&!root.appState.lineMode;onClicked:autoOptions.open()}
                }
                RowLayout {
                    objectName:"attributeBrushBar";visible:root.attributeBrushMode;Layout.fillWidth:true
                    Label {leftPadding:10;Layout.fillWidth:true;text:root.attributeBrushSample.id?
                        "Образец № "+root.attributeBrushSample.id+" · полей "+root.attributeBrushFields.length:
                        "Щёлкните по полигону-образцу"}
                    ActionButton {text:"Поля…";objectName:"editBrushFields";visible:!!root.attributeBrushSample.id;onClicked:brushDialog.open()}
                    ActionButton {text:"Другой образец";visible:!!root.attributeBrushSample.id
                        onClicked:root.clearAttributeBrushSample()}
                    ActionButton {text:"Закончить";shortcutLabel:"Esc";onClicked:root.chooseView()}
                }
                Flow {id:lineActionsBar;objectName:"lineActionsBar";parent:viewport;z:110
                    x:root.sidebarOpen?toolsSidebar.width+4:4;y:reviewPanel.visible?reviewPanel.height+8:4
                    width:Math.max(1,viewport.usableWidth-8);height:implicitHeight;spacing:4;padding:5
                    visible:root.workspaceMode&&root.appState.lineMode&&
                        (nSelected>0||nDraft>1||(root.appState.lineCount||0)>1||workingWithVertices)
                    Rectangle {parent:viewport;x:lineActionsBar.x;y:lineActionsBar.y;width:lineActionsBar.width;height:lineActionsBar.height
                        visible:lineActionsBar.visible;z:109;color:"#f5f7fa";border.color:"#dce0e6";radius:3
                        MouseArea {anchors.fill:parent;acceptedButtons:Qt.AllButtons;onWheel:function(wheel){wheel.accepted=true}}}
                    readonly property int nSelected:(root.appState.lineSelected||[]).length
                    readonly property int nDraft:(root.appState.lineDraft||[]).length
                    readonly property bool canEdit:!root.appState.busy&&!root.appState.lineLocked
                    readonly property bool workingWithVertices:root.lineEditing&&["vertex","insert","remove_vertex"].includes(root.appState.lineTool)
                    ActionButton {text:"Завершить";description:"Закончить рисование линии";shortcutLabel:"Enter";visible:lineActionsBar.nDraft>1;enabled:lineActionsBar.canEdit;onClicked:backend.finishLine()}
                    ActionButton {text:"Продолжить";visible:lineActionsBar.nSelected===1&&!lineActionsBar.nDraft;enabled:lineActionsBar.canEdit;onClicked:{backend.continueLine();root.viewing=false}}
                    ActionButton {text:"Другой конец";visible:lineActionsBar.nDraft===1&&lineActionsBar.nSelected===1;enabled:lineActionsBar.canEdit;onClicked:backend.reverseContinuation()}
                    ActionButton {text:"Дотянуть конец";objectName:"extendLineAction";visible:(root.appState.lineCount||0)>1&&!lineActionsBar.nDraft;enabled:lineActionsBar.canEdit
                        highlighted:root.lineEditing&&root.appState.lineTool==="extend";onClicked:root.chooseLineTool("extend")}
                    ActionButton {text:"+ Вершина";visible:lineActionsBar.workingWithVertices;enabled:lineActionsBar.canEdit
                        highlighted:root.appState.lineTool==="insert";onClicked:root.chooseLineTool("insert")}
                    ActionButton {text:"− Вершина";visible:lineActionsBar.workingWithVertices;enabled:lineActionsBar.canEdit
                        highlighted:root.appState.lineTool==="remove_vertex";onClicked:root.chooseLineTool("remove_vertex")}
                    ActionButton {text:"Соединить линии";visible:lineActionsBar.nSelected>1;enabled:lineActionsBar.canEdit;onClicked:backend.joinSelectedLines()}
                    ActionButton {text:"Удалить выбранные";visible:lineActionsBar.nSelected>0;enabled:lineActionsBar.canEdit;onClicked:backend.deleteSelectedLines()}
                }
                RowLayout {visible:root.workspaceMode&&(root.appState.linePreviewCount||0)>0;Layout.fillWidth:true
                    Label {text:"Бета-предложения линий: "+(root.appState.linePreviewCount||0);leftPadding:8}
                    ActionButton {text:"Применить линии";enabled:!root.appState.busy;onClicked:backend.acceptLines()}
                    ActionButton {text:"Закрыть";enabled:!root.appState.busy;onClicked:backend.discardLines()}
                }

                Rectangle {
                    id: reviewPanel; objectName: "reviewPanel"
                    parent: viewport; x: root.sidebarOpen ? toolsSidebar.width+4 : 4; y: 4; z: 110
                    width: viewport.usableWidth-8; height: implicitHeight
                    visible: root.reviewOpen && (root.appState.reviewCount>0 || root.appState.reviewLogged>0)
                    Layout.fillWidth: true; implicitHeight: reviewRows.implicitHeight+16; color: "#f1f4f9"
                    readonly property bool navigationReady: !root.appState.busy && !root.appState.geometryReady && !root.appState.editPoints.length && !mapMouse.edgeDragging && !mapMouse.vertexDragging && !mapMouse.lassoDragging
                    function selectTool() { var tool=root.appState.reviewTool; if(modeTabs.currentIndex===2 && tool>=0){root.viewing=false;editTool.currentIndex=tool===2 ? 5 : tool} }
                    ColumnLayout { id: reviewRows; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8; spacing: 4
                        Flow { Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                            ActionButton { objectName: "previousReview"; shortcutLabel: "["; text: "←"; Accessible.name: "Предыдущее сомнение"; enabled: reviewPanel.navigationReady && root.appState.reviewPosition>1; onClicked: {backend.previousReviewSite();reviewPanel.selectTool()} }
                            Label { text: root.appState.reviewPosition ? "Участок "+root.appState.reviewPosition+" / "+root.appState.reviewCount : "Проверить: "+root.appState.reviewCount; font.bold: true }
                            ActionButton { objectName: "nextReview"; shortcutLabel: "]"; text: "→"; Accessible.name: "Следующее сомнение"; enabled: reviewPanel.navigationReady && root.appState.reviewPosition<root.appState.reviewCount; onClicked: {backend.nextReviewSite();reviewPanel.selectTool()} }
                            CheckBox { implicitHeight: 30; id: showReviewMark; objectName: "showReviewMark"; text: "Подсветка"; checked: true }
                            ActionButton { text: root.appState.autoReady ? "Применить и править" : "Исправить"; visible: root.appState.reviewPosition>0 && modeTabs.currentIndex===0; enabled: reviewPanel.navigationReady
                                onClicked: {if(!root.appState.autoReady || backend.applyForReview()){modeTabs.currentIndex=2;reviewPanel.selectTool()}} }
                            ActionButton { text:"Предпросмотр стыка";visible:root.appState.reviewSeam===true;enabled:!root.appState.busy;onClicked:{modeTabs.currentIndex=2;backend.previewSeam()} }
                            ActionButton { text: root.appState.reviewCoverage ? "Оставить как есть" : "Подтвердить участок"; visible: root.appState.reviewActive; enabled: reviewPanel.navigationReady; onClicked: {backend.confirmReviewSite();reviewPanel.selectTool()} }
                            ActionButton { text: "Исправить стык"; visible: !!root.appState.reviewCoverage && root.appState.reviewCoverage!=="uncovered"; enabled: reviewPanel.navigationReady
                                onClicked:{root.chooseTool(5,false);backend.setBoundaryMode("connect")} }
                            ActionButton { text: "×"; objectName: "closeReview"; Accessible.name: "Закрыть проверку"; onClicked: root.reviewOpen=false }
                            ActionButton { text: "Журнал…"; visible: root.appState.reviewLogged>0; onClicked: reviewSaveDialog.open() }
                        }
                        Label { text: root.appState.reviewText+(root.appState.reviewDecision ? " · "+root.appState.reviewDecision : ""); Layout.fillWidth: true; wrapMode: Text.WordWrap; visible: !!text; color: "#566273" }
                    }
                }
                Flow { id: contextActions; objectName: "contextActions"
                    parent: viewport; x: root.sidebarOpen ? toolsSidebar.width+4 : 4; y: reviewPanel.visible ? reviewPanel.height+8 : 4; z: 110
                    width: Math.max(1,viewport.usableWidth-8-(editCommitRow.hasAction?editCommitRow.width+4:0)); height: implicitHeight; padding: 5
                    Rectangle { parent: viewport; x: contextActions.x; y: contextActions.y; width: viewport.usableWidth-8; height: Math.max(contextActions.height,editCommitRow.hasAction?editCommitRow.height+10:0); visible: contextActions.visible; color: "#f5f7fa"; border.color: "#dce0e6"; radius: 3; z: 109; MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function(wheel){wheel.accepted=true} } }
                    visible: !root.appState.smoothingOpen && (root.appState.autoReady || (!root.viewing && modeTabs.currentIndex===2 && (root.appState.editSelected.length || root.appState.editPoints.length || root.appState.geometryReady || editTool.currentIndex===5 || editTool.currentIndex===3 || root.polygonCut || root.vertexTools))); spacing: 4
                    Row {visible:root.workspaceMode&&!root.lineEditing&&!root.viewing&&modeTabs.currentIndex===2;spacing:4
                        Label {text:"Толщина";color:"#566273";anchors.verticalCenter:parent.verticalCenter}
                        Slider {objectName:"editStrokeSlider";width:64;implicitHeight:30;from:.5;to:4;stepSize:.1;value:root.appState.editStrokeWidth||1.4;onMoved:backend.setEditStrokeWidth(value)}
                        Label {text:(root.appState.editStrokeWidth||1.4).toFixed(1);color:"#687383";anchors.verticalCenter:parent.verticalCenter}
                    }
                    RowLayout {visible:root.workspaceMode&&!root.lineEditing&&modeTabs.currentIndex===2&&editTool.currentIndex===3;spacing:4;height:32
                        Rectangle {width:15;height:15;radius:3;color:(drawGroupButton.current.style||{}).fill||"#ccd5df"}
                        ActionButton {id:drawGroupButton;objectName:"drawGroupChoice"
                            readonly property var current:(root.appState.projectClasses||[]).find(row=>row.id===root.appState.drawClassId)||({})
                            width:Math.min(230,implicitWidth)
                            text:root.pickingDrawGroup?"Щёлкните полигон…":(current.name||"Автоматическая группа")+" ▾"
                            onClicked:{drawGroupQuery.clear();drawGroupPopup.open();drawGroupQuery.forceActiveFocus()}
                            Popup {id:drawGroupPopup;width:300;height:290;y:drawGroupButton.height+5
                                padding:8;focus:true;closePolicy:Popup.CloseOnEscape|Popup.CloseOnPressOutside
                                background:Rectangle {color:"white";border.color:"#cbd4e1";radius:5}
                                contentItem:ColumnLayout {
                                    TextField {id:drawGroupQuery;Layout.fillWidth:true;placeholderText:"Название или номер группы"}
                                    ListView {Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:2
                                        model:[{id:0,name:"Автоматическая группа",style:{fill:"#ccd5df"}}].concat(root.appState.projectClasses||[])
                                          .filter(row=>(row.id+" "+row.name).toLowerCase().indexOf(drawGroupQuery.text.trim().toLowerCase())>=0)
                                          .sort((a,b)=>{
                                              var recent=root.appState.drawRecentGroups||[]
                                              var ai=recent.indexOf(a.id),bi=recent.indexOf(b.id)
                                              return a.id===0?-1:b.id===0?1:(ai<0?100:ai)-(bi<0?100:bi)||a.id-b.id
                                          })
                                        delegate:ItemDelegate {required property var modelData;width:ListView.view.width;height:31
                                            onClicked:{backend.setDrawGroup(modelData.id);drawGroupPopup.close();viewport.forceActiveFocus()}
                                            contentItem:RowLayout {Rectangle {width:15;height:15;radius:3;color:modelData.style.fill}
                                                Label {Layout.fillWidth:true;elide:Text.ElideRight;text:modelData.id?modelData.id+" · "+modelData.name:modelData.name}}
                                        }
                                    }
                                    RowLayout {ActionButton {text:"Взять с карты";enabled:root.appState.count>0;onClicked:{drawGroupPopup.close();root.pickingDrawGroup=true;viewport.forceActiveFocus()}}
                                        ActionButton {text:"Новая группа";onClicked:{drawGroupPopup.close();root.openWorkspacePanel("newGroup")}}}
                                }
                            }
                        }
                    }
                    CheckBox {objectName:"drawSnapToggle";visible:root.polygonDraw;text:"Магнит";implicitHeight:30;checked:root.drawSnap
                        onToggled:root.drawSnap=checked
                        ToolTip.visible:hovered;ToolTip.delay:450;ToolTip.text:"Привязывать точки полигона к существующим границам"}
                    ComboBox {id:cutSnapType;objectName:"cutSnapType";visible:root.capturesSnap;width:162;implicitHeight:30;textRole:"label";valueRole:"key"
                        model:[{key:"both",label:"Вершины и рёбра"},{key:"vertex",label:"Вершины"},{key:"edge",label:"Рёбра"}]
                        currentIndex:model.findIndex(row=>row.key===(root.appState.snapType||"both"))
                        ToolTip.visible:hovered;ToolTip.delay:450
                        ToolTip.text:currentValue==="vertex"?"Привязка только к существующим вершинам":currentValue==="edge"?"Привязка к любой точке ребра":"Привязка к вершинам и рёбрам с приоритетом близких вершин"
                        onActivated:backend.setSnapOptions(currentValue,root.appState.snapRadius||8)}
                    ActionButton { text: "− точка"; shortcutLabel: "Backspace"; visible: root.appState.editPoints.length>0; enabled: !root.appState.busy; onClicked: backend.removeEditPoint() }
                    Row {visible:root.capturesSnap || root.workspaceMode&&!root.viewing&&modeTabs.currentIndex===2&&editTool.currentIndex===5&&root.appState.boundaryMode==="connect";spacing:4
                        Label {text:root.polygonDraw?"Радиус":"Магнит";color:"#566273";anchors.verticalCenter:parent.verticalCenter}
                        SpinBox {objectName:"snapRadius";width:82;implicitHeight:30;from:2;to:32;value:root.appState.snapRadius||8
                            onValueModified:backend.setSnapOptions(root.appState.snapType||"both",value);Accessible.name:"Радиус магнита в пикселях"
                            ToolTip.visible:radiusHover.hovered;ToolTip.delay:450
                            ToolTip.text:"Расстояние от курсора, на котором срабатывает привязка. В пикселях экрана."
                            HoverHandler{id:radiusHover}}
                    }
                    CheckBox {objectName:"snapIntersections";visible:root.capturesSnap;text:"Пересечения";implicitHeight:30
                        checked:root.appState.snapIntersections===true;enabled:root.appState.snapType!=="vertex"
                        ToolTip.visible:intersectionHover.hovered;ToolTip.delay:450
                        ToolTip.text:enabled?"Привязка к точке, где пересекаются рёбра разных полигонов":"Доступно с привязкой к рёбрам"
                        HoverHandler{id:intersectionHover}
                        onClicked:backend.setSnapIntersections(checked)}
                    RowLayout {visible:root.vertexTools;spacing:5;height:32
                        Repeater {model:[{key:"drag",label:"Тянуть"},{key:"erase",label:"Ластик"},{key:"select",label:"Выбрать"}]
                            ActionButton {required property var modelData;objectName:"vertexMode_"+modelData.key
                                text:modelData.label;highlighted:root.appState.vertexMode===modelData.key;enabled:!root.appState.busy
                                description:modelData.key==="drag"?"Перетащить одну вершину":modelData.key==="erase"?"ЛКМ отмечает, ПКМ снимает отметку, Enter удаляет отмеченные вершины":"Выделить щелчками или лассо и потянуть за любую отмеченную вершину"
                                onClicked:{mapMouse.abortEditGesture();backend.setVertexMode(modelData.key);viewport.forceActiveFocus()}}}
                        ActionButton {id:eraseVertexButton;text:"Удалить "+root.vertexCountLabel((root.appState.vertexMarks||[]).length);shortcutLabel:"Enter";visible:root.appState.vertexMode==="erase";enabled:(root.appState.vertexMarks||[]).length>0&&!root.appState.busy&&!mapMouse.vertexBrush;onClicked:backend.eraseMarkedVertices()}
                        Label {visible:root.appState.vertexMode!=="drag";text:"Вершин: "+(root.appState.vertexMarks||[]).length;color:"#566273"}
                        ActionButton {text:"Снять отметки";visible:(root.appState.vertexMarks||[]).length>0;onClicked:backend.clearVertexMarks()}
                    }
                    Label { text: "Выбрано: "+root.appState.editSelected.length; padding: 6; visible: root.appState.editSelected.length>0 }
                    ActionButton { text: "Объединить · "+root.appState.editSelected.length; id: quickMergeButton; objectName: "quickMergeButton"; description: "Объединить выбранные полигоны"; shortcutLabel: "Enter"; visible: editTool.currentIndex===0 && root.appState.editSelected.length>1; enabled: !root.appState.busy; onClicked: backend.mergeSelected() }
                    ActionButton { text: "Атрибуты"; visible: root.appState.editSelected.length>0; onClicked: root.attributesPinned=true }
                    ActionButton { text: "Снять выбор"; shortcutLabel: "Esc"; visible: root.appState.editSelected.length>0; enabled: !root.appState.busy; onClicked: backend.clearEditSelection() }
                    RowLayout {visible:root.workspaceMode&&modeTabs.currentIndex===2&&editTool.currentIndex===5;spacing:5
                        ComboBox {objectName:"boundaryModeChoice";implicitWidth:145;implicitHeight:30
                            model:[{key:"move",name:"Тянуть"},{key:"connect",name:"Притянуть"}];textRole:"name";valueRole:"key"
                            currentIndex:model.findIndex(function(m){return m.key===(root.appState.boundaryMode||"move")});enabled:!root.appState.busy
                            ToolTip.visible:hovered;ToolTip.delay:450
                            ToolTip.text:currentValue==="connect"?"Подтянуть границу к соседнему полигону. Общая часть подсвечивается зелёным.":"Сдвинуть участок границы. На стыке соседние контуры перемещаются вместе."
                            delegate:ItemDelegate {required property var modelData;text:modelData.name;width:parent?parent.width:145
                                ToolTip.visible:hovered;ToolTip.delay:450
                                ToolTip.text:modelData.key==="connect"?"Состыковать с соседним контуром":"Передвинуть границу и сохранить покрытие"}
                            onActivated:{mapMouse.clearEdge();backend.setBoundaryMode(currentValue);viewport.forceActiveFocus()}}
                    }
                    CheckBox { implicitHeight: 30; id: singleEdge; objectName: "singleEdge"; visible: modeTabs.currentIndex===2 && editTool.currentIndex===5 && root.appState.boundaryMode!=="connect"; text: "Одна вершина"
                        ToolTip.visible:hovered;ToolTip.delay:450;ToolTip.text:"Сместить одну вершину границы вместе с её примыканиями"}
                    ActionButton {text:"Замкнуть";objectName:"closeCut";visible:root.polygonCut&&root.appState.editPoints.length>=3&&!root.appState.geometryReady
                        enabled:!root.appState.busy;description:"Соединить конец разреза с первой точкой и применить";onClicked:backend.closeCut()}
                    ActionButton { text: "Сбросить линию"; shortcutLabel: "Esc"; visible: root.appState.editPoints.length>0; enabled: !root.appState.busy; onClicked: backend.clearEditLine() }
                    Label { text: root.appState.autoStale ? "Предпросмотр устарел. Запустите обработку снова." : root.appState.autoSummary; width: Math.min(implicitWidth,contextActions.width-10); wrapMode: Text.WordWrap; padding: 6; visible: root.appState.autoReady; color: "#566273" }
                    CheckBox { implicitHeight: 30; id: showAutoPreview; objectName: "showAutoPreview"; text: "Новый результат"; visible: root.appState.autoReady; checked: true
                        onCheckedChanged:if(root.workspaceMode)backend.setAutoOverlayVisible(checked) }
                    Connections { target: backend; function onChanged(){if(!root.appState.autoReady)showAutoPreview.checked=true} }
                    ActionButton { text: "Применить результат"; objectName: "autoAcceptButton"; shortcutLabel: "Enter"; visible: root.appState.autoReady; enabled: !root.appState.busy && !root.appState.autoStale; highlighted: true; onClicked: backend.acceptAuto() }
                    ActionButton { text: "Отклонить"; objectName: "autoDiscardButton"; visible: root.appState.autoReady; enabled: !root.appState.busy; onClicked: backend.discardAuto() }
                }
                Row {
                    id:editCommitRow;objectName:"editCommitRow";parent:viewport;z:111
                    x:contextActions.x+viewport.usableWidth-width-13;y:contextActions.y+5
                    visible:contextActions.visible && hasAction
                    readonly property bool canApply:root.appState.geometryReady && root.appState.geometryPreviewVisible!==false
                    readonly property bool canMerge:!root.viewing && modeTabs.currentIndex===2 && editTool.currentIndex===0 && root.appState.editSelected.length>1
                    readonly property bool canPreview:!root.viewing && modeTabs.currentIndex===2 && editTool.currentIndex>=1 && editTool.currentIndex<=3
                    readonly property bool hasAction:canApply || canMerge || canPreview
                    width:hasAction?Math.max(linePreviewButton.implicitWidth,applyGeometryButton.implicitWidth):0
                    ActionButton { text: "Предпросмотр"; objectName: "mergePreviewButton"; width:parent.width; visible: editCommitRow.canMerge && !editCommitRow.canApply; enabled: !root.appState.busy; onClicked: backend.previewGeometry("merge") }
                    ActionButton { text: "Предпросмотр"; id: linePreviewButton; objectName: "linePreviewButton"; width:parent.width; description: "Проверить нарисованную правку"; shortcutLabel: "Enter"; visible: editCommitRow.canPreview && !editCommitRow.canApply
                        enabled: !root.appState.busy && root.appState.editPoints.length >= (editTool.currentIndex===3 ? 3 : 2) && (root.polygonCut || editTool.currentIndex===3 || root.appState.editSelected.length===(editTool.currentIndex===1 ? 1 : 2))
                        onClicked: {if(root.polygonCut)backend.finishCut(false);else backend.previewGeometry(editTool.currentIndex===3 ? "draw" : editTool.currentIndex===1 ? "split" : "boundary")} }
                    ActionButton { id:applyGeometryButton; text: "Применить правку"; objectName: "applyGeometryButton"; width:parent.width; description: "Применить подготовленную правку"; shortcutLabel: "Enter"; highlighted: true; visible: editCommitRow.canApply; enabled: !root.appState.busy; onClicked: backend.acceptGeometry() }
                }

                Rectangle {
                    id:floatingEditActions;objectName:"floatingEditActions";parent:viewport;z:120
                    color:"#ffffff";border.color:"#cbd4e1";radius:5
                    width:floatingRow.implicitWidth+10;height:floatingRow.implicitHeight+8
                    readonly property real leftInset:root.sidebarOpen?toolsSidebar.width+4:0
                    readonly property real topInset:lineActionsBar.visible?lineActionsBar.y+lineActionsBar.height+5:
                        contextActions.visible?contextActions.y+contextActions.height+5:reviewPanel.visible?reviewPanel.height+8:4
                    readonly property bool hasPreview:root.appState.geometryReady&&!root.appState.smoothingOpen
                    readonly property bool canPreview:!hasPreview && linePreviewButton.visible&&linePreviewButton.enabled
                    readonly property bool canMerge:!hasPreview && quickMergeButton.visible&&quickMergeButton.enabled
                    readonly property bool canErase:!hasPreview && root.vertexTools&&eraseVertexButton.visible&&eraseVertexButton.enabled
                    readonly property bool lineDraft:root.lineEditing && (root.appState.lineDraft||[]).length>0
                    readonly property bool canFinishLine:lineDraft && (root.appState.lineDraft||[]).length>=2
                    readonly property bool canRemovePoint:!hasPreview&&(lineDraft || !root.appState.lineMode && root.appState.editPoints.length>0)
                    x:Math.max(leftInset+4,Math.min(leftInset+viewport.usableWidth-width-4,
                         root.lastToolPoint.x+width+28<leftInset+viewport.usableWidth?root.lastToolPoint.x+26:root.lastToolPoint.x-width-26))
                    y:Math.max(topInset,root.lastToolPoint.y+height+28<viewport.height?root.lastToolPoint.y+24:root.lastToolPoint.y-height-24)
                    visible:root.workspaceMode && root.appState.floatingActions && !root.originalOnly &&
                            root.lastToolPoint.x>=0 && !root.viewing && !root.appState.busy && !root.appState.smoothingOpen &&
                            !root.appState.groupMatching && !root.pickingDrawGroup && !root.lineSampleType &&
                            !mapMouse.pressed && !mapMouse.panning && !mapMouse.edgeDragging &&
                            (hasPreview||canPreview||canMerge||canFinishLine||canErase||canRemovePoint)
                    Row {id:floatingRow;anchors.centerIn:parent;spacing:4
                        ActionButton {text:"Убрать точку";objectName:"floatingRemovePoint";visible:floatingEditActions.canRemovePoint
                            onClicked:{if(root.lineEditing)backend.removeLinePoint();else backend.removeEditPoint()}}
                        ActionButton {text:"Предпросмотр";visible:floatingEditActions.canPreview;onClicked:linePreviewButton.clicked()}
                        ActionButton {text:"Применить";visible:floatingEditActions.hasPreview;highlighted:true;onClicked:backend.acceptGeometry()}
                        ActionButton {text:"Отменить";objectName:"floatingDiscardPreview";visible:floatingEditActions.hasPreview;onClicked:backend.discardGeometryPreview()}
                        ActionButton {text:"Объединить";visible:floatingEditActions.canMerge;onClicked:backend.mergeSelected()}
                        ActionButton {text:"Завершить линию";visible:floatingEditActions.canFinishLine;onClicked:backend.finishLine()}
                        ActionButton {text:eraseVertexButton.text;visible:floatingEditActions.canErase;onClicked:backend.eraseMarkedVertices()}
                        ActionButton {text:"Снять отметки";objectName:"floatingClearVertexMarks";visible:floatingEditActions.canErase;onClicked:backend.clearVertexMarks()}
                    }
                }
                Flickable {
                    id: viewport; objectName: "mapViewport"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    Rectangle {
                        parent: viewport
                        anchors.left: parent.left; anchors.bottom: parent.bottom
                        anchors.margins: 8; z: 100
                        width: Math.min(600, viewport.usableWidth-(root.appState.layerSettings.basemap_source === "yandex" ? 112 : 16)); height: creditText.implicitHeight+12
                        color: "#eeffffff"; radius: 3
                        visible: root.appState.layerSettings.basemap_visible && !!root.appState.basemapUrl
                        Label {
                            id: creditText; objectName: "basemapCredit"
                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6
                            text: root.appState.basemapCredit; textFormat: Text.PlainText
                            wrapMode: Text.WordWrap; font.pixelSize: 10; color: "#263f43"
                        }
                        TapHandler {
                            enabled: root.appState.layerSettings.basemap_source !== "local"
                            onTapped: Qt.openUrlExternally(root.appState.layerSettings.basemap_source === "yandex"
                                ? "https://yandex.ru/legal/maps_termsofuse/" : "https://cloudless.eox.at/documentation/faq")
                        }
                    }
                    Image {
                        objectName: "yandexLogo"; parent: viewport
                        anchors.right: parent.right; anchors.bottom: parent.bottom; z: 101
                        anchors.rightMargin: root.attributesShown ? attributesPanel.width+8 : 0
                        width: 88; height: 48; source: "yandex-logo.png"; smooth: true
                        visible: root.appState.layerSettings.basemap_visible && root.appState.layerSettings.basemap_source === "yandex" && !!root.appState.basemapUrl
                        TapHandler { onTapped: Qt.openUrlExternally("https://yandex.ru/maps/") }
                    }
                    Connections { target: backend; function onBasemapConfigurationChanged() { basemapTimer.restart() } }
                    clip: true; boundsBehavior: Flickable.StopAtBounds;interactive:!root.workspaceMode
                    property real zoom: 1
                    // Camera offsets change only on an explicit fit, never when
                    // an inspector, review bar or contextual action appears.
                    property real frameX: 0
                    property real frameY: 0
                    readonly property real usableWidth: Math.max(1,width-(root.attributesShown ? (root.appState.lineMode?340:attributesPanel.width)+8 : 0)-(root.sidebarOpen ? toolsSidebar.width+4 : 0))
                    readonly property real paddingX: root.appState.layerSettings.basemap_visible ? Math.ceil(root.appState.width*root.appState.basemapMargin) : 0
                    readonly property real paddingY: root.appState.layerSettings.basemap_visible ? Math.ceil(root.appState.height*root.appState.basemapMargin) : 0
                    property real previousPaddingX: 0
                    property real previousPaddingY: 0
                    onPaddingXChanged: Qt.callLater(updateContext)
                    onPaddingYChanged: Qt.callLater(updateContext)
                    function updateContext() {
                        if (!root.appState.width || !root.appState.height) return
                        var fitted = fitMode
                        var dx = (paddingX-previousPaddingX)*zoom
                        var dy = (paddingY-previousPaddingY)*zoom
                        previousPaddingX = paddingX; previousPaddingY = paddingY
                        if (fitted) fit()
                        else {
                            contentX = Math.max(0, Math.min(contentWidth-width, contentX+dx))
                            contentY = Math.max(0, Math.min(contentHeight-height, contentY+dy))
                        }
                    }
                    property string basemapKey: root.appState.rasterUrl + "|" + JSON.stringify(root.appState.layerSettings)
                    onBasemapKeyChanged: basemapTimer.restart()
                    property bool fitMode: false
                    property bool fitting: false
                    property string polygonViewKey:[zoom,contentX,contentY,frameX,frameY,width,height,root.appState.polygonEpoch,root.appState.geometryReady,root.appState.geometryPreviewVisible,root.appState.autoPreviewUrl,JSON.stringify(root.appState.editSelected),(root.appState.selection||{}).object_id,mapMouse.edgeDragging,rasterCanvas.showingAuto].join("|")
                    onPolygonViewKeyChanged:polygonTimer.restart()
                    function refreshPolygonVectors(){
                        if(!root.workspaceMode||!root.appState.rasterUrl)return
                        backend.requestPolygonVectors((contentX-rasterCanvas.x)/zoom,(contentY-rasterCanvas.y)/zoom,width/zoom,height/zoom,zoom,rasterCanvas.showingAuto)
                    }
                    Timer {id:polygonTimer;interval:60;onTriggered:viewport.refreshPolygonVectors()}
                    onZoomChanged: { if(!fitting)fitMode=false;basemapTimer.restart() }
                    onContentXChanged: {if(!fitting)fitMode=false;basemapTimer.restart()}
                    onContentYChanged: {if(!fitting)fitMode=false;basemapTimer.restart()}
                    onWidthChanged: basemapTimer.restart()
                    onHeightChanged: basemapTimer.restart()
                    readonly property string detailViewKey:[contentX,contentY,frameX,frameY,zoom,width,height,root.appState.rasterUrl].join(":")
                    onDetailViewKeyChanged:if(!detailTimer.running)detailTimer.start()
                    Timer {id:detailTimer;interval:75;onTriggered:{
                        if(!root.workspaceMode||!root.appState.rasterUrl)return
                        var left=(viewport.contentX-rasterCanvas.x)/viewport.zoom
                        var top=(viewport.contentY-rasterCanvas.y)/viewport.zoom
                        var w=viewport.width/viewport.zoom,h=viewport.height/viewport.zoom
                        backend.rememberMapView(left,top,w,h)
                        var dpr=Screen.devicePixelRatio||1
                        backend.requestDetail(left,top,w,h,Math.ceil(viewport.width*dpr),Math.ceil(viewport.height*dpr))
                    }}
                    Timer {
                        id: basemapTimer; interval: 400
                        onTriggered: {
                            if (!root.appState.rasterUrl) return
                            var left = (viewport.contentX - rasterCanvas.x) / viewport.zoom
                            var top = (viewport.contentY - rasterCanvas.y) / viewport.zoom
                            var x = Math.max(-viewport.paddingX, left)
                            var y = Math.max(-viewport.paddingY, top)
                            var w = Math.max(0, Math.min(root.appState.width+viewport.paddingX, left+viewport.width/viewport.zoom)-x)
                            var h = Math.max(0, Math.min(root.appState.height+viewport.paddingY, top+viewport.height/viewport.zoom)-y)
                            if(root.workspaceMode)backend.rememberMapView(x,y,w,h)
                            if(!root.appState.layerSettings.basemap_visible)return
                            var dpr = Screen.devicePixelRatio || 1
                            backend.requestBasemap(x, y, w, h, Math.ceil(w*viewport.zoom*dpr), Math.ceil(h*viewport.zoom*dpr))
                        }
                    }
                    contentWidth: Math.max(width, (root.appState.width+2*paddingX) * zoom+frameX+20)
                    contentHeight: Math.max(height, (root.appState.height+2*paddingY) * zoom+frameY+20)
                    property point freePanOrigin
                    property real freePanX:0
                    property real freePanY:0
                    function beginFreePan(point){
                        freePanOrigin=point;freePanX=frameX-contentX;freePanY=frameY-contentY
                        frameX=freePanX;frameY=freePanY;contentX=0;contentY=0;fitMode=false
                    }
                    function moveFreePan(point){frameX=freePanX+point.x-freePanOrigin.x;frameY=freePanY+point.y-freePanOrigin.y;basemapTimer.restart()}
                    function scrollFreePan(dx,dy){frameX=frameX-contentX+dx;frameY=frameY-contentY+dy;contentX=0;contentY=0;fitMode=false;basemapTimer.restart()}
                    function zoomAtCenter(factor){zoomAtPoint(factor,width/2,height/2)}
                    function zoomAtPoint(factor,sx,sy){
                        var px=(contentX+sx-rasterCanvas.x)/zoom,py=(contentY+sy-rasterCanvas.y)/zoom
                        zoom=Math.max(.015,Math.min(root.workspaceMode?96:24,zoom*factor))
                        if(root.workspaceMode){
                            frameX=sx-(px+paddingX)*zoom;frameY=sy-(py+paddingY)*zoom;contentX=0;contentY=0
                        }else{
                            contentX=Math.max(0,Math.min(contentWidth-width,rasterCanvas.x+px*zoom-sx))
                            contentY=Math.max(0,Math.min(contentHeight-height,rasterCanvas.y+py*zoom-sy))
                        }
                    }
                    function handleWheel(wheel,point){
                        if((wheel.pixelDelta.x||wheel.pixelDelta.y)&&!(wheel.modifiers&Qt.ControlModifier)){
                            if(root.workspaceMode)scrollFreePan(wheel.pixelDelta.x,wheel.pixelDelta.y)
                            else{contentX-=wheel.pixelDelta.x;contentY-=wheel.pixelDelta.y}
                        }else{
                            var amount=wheel.pixelDelta.y?wheel.pixelDelta.y/120:wheel.angleDelta.y/120
                            zoomAtPoint(Math.pow(1.15,amount),point.x,point.y)
                        }
                        wheel.accepted=true
                    }
                    PinchHandler {objectName:"mapPinch";parent:viewport;target:null;acceptedDevices:PointerDevice.TouchPad|PointerDevice.TouchScreen
                        property real previousScale:1
                        onActiveChanged:previousScale=1
                        onActiveScaleChanged:{if(active){var point=viewport.mapFromItem(null,centroid.scenePosition.x,centroid.scenePosition.y);viewport.zoomAtPoint(activeScale/previousScale,point.x,point.y);previousScale=activeScale}}
                    }
                    function fit() {
                        if (!root.appState.width || !root.appState.height) return
                        fitting=true
                        // Leave room for a single floating action row even in
                        // View, so its appearance cannot cover the top edge.
                        var b=root.appState.fitBounds||[]
                        if(b.length!==4)b=[0,0,root.appState.width,root.appState.height]
                        var rw=Math.max(1,b[2]-b[0]),rh=Math.max(1,b[3]-b[1])
                        var px=root.appState.layerSettings.basemap_visible?rw*root.appState.basemapMargin:0
                        var py=root.appState.layerSettings.basemap_visible?rh*root.appState.basemapMargin:0
                        zoom = Math.max(.01, Math.min((usableWidth - 40) / (rw+2*px), (height - 64) / (rh+2*py)))
                        frameX=(root.sidebarOpen ? toolsSidebar.width+4 : 0)+Math.max(0,(usableWidth-(rw+2*px)*zoom)/2)-(b[0]-px+paddingX)*zoom
                        frameY=44+Math.max(0,(height-64-(rh+2*py)*zoom)/2)-(b[1]-py+paddingY)*zoom
                        contentX = 0; contentY = 0
                        fitMode=true;fitting=false
                    }
                    Connections { target: backend; function onMapLoaded() { viewport.fit() } }
                    Item {
                        id: rasterCanvas; objectName: "rasterCanvas"
                        property bool showingAuto: root.appState.autoReady && !root.appState.autoStale && showAutoPreview.checked
                        width: root.appState.width * viewport.zoom; height: root.appState.height * viewport.zoom
                        x: viewport.paddingX*viewport.zoom + viewport.frameX
                        y: viewport.paddingY*viewport.zoom + viewport.frameY
                        visible: root.appState.rasterUrl !== ""
                        Image {
                            objectName: "basemapImage"
                            readonly property var region: root.appState.basemapRect
                            x: (region.x || 0)*viewport.zoom; y: (region.y || 0)*viewport.zoom
                            width: (region.w || 0)*viewport.zoom; height: (region.h || 0)*viewport.zoom
                            source: root.appState.basemapUrl
                            visible: root.appState.layerSettings.basemap_visible
                            cache: false; smooth: true
                        }
                        Item {id:sourceMosaic
                            x:viewport.contentX-rasterCanvas.x;y:viewport.contentY-rasterCanvas.y;width:viewport.width;height:viewport.height;clip:true
                            visible:root.originalOnly||rasterVisible.checked||!!root.appState.areaDraftRasterUrl
                            opacity:root.originalOnly?1:rasterOpacity.value;layer.enabled:opacity<1
                            Image {objectName:"rasterImage";x:-sourceMosaic.x;y:-sourceMosaic.y;width:rasterCanvas.width;height:rasterCanvas.height;source:root.appState.areaDraftRasterUrl||root.appState.rasterUrl;cache:false;smooth:true}
                            ListModel {id:detailTileModel}
                            function syncTiles(){
                                var rows=root.appState.detailTiles||[],byKey={}
                                rows.forEach(function(row){byKey[row.key]=row})
                                for(var i=detailTileModel.count-1;i>=0;i--)if(!byKey[detailTileModel.get(i).tileKey])detailTileModel.remove(i)
                                var existing={};for(var j=0;j<detailTileModel.count;j++)existing[detailTileModel.get(j).tileKey]=true
                                rows.forEach(function(row){if(!existing[row.key])detailTileModel.append({tileKey:row.key,tileUrl:row.url,tileX:row.x,tileY:row.y,tileW:row.w,tileH:row.h,tileLevel:row.level})})
                            }
                            Component.onCompleted:syncTiles()
                            Connections {target:backend;function onChanged(){sourceMosaic.syncTiles()}}
                            Repeater {model:detailTileModel
                                Image {required property string tileKey;required property string tileUrl;required property real tileX;required property real tileY;required property real tileW;required property real tileH;required property int tileLevel
                                    objectName:"detailTileImage";x:tileX*viewport.zoom-sourceMosaic.x;y:tileY*viewport.zoom-sourceMosaic.y;width:tileW*viewport.zoom;height:tileH*viewport.zoom
                                    source:tileUrl;z:100+tileLevel;cache:true;smooth:true;mipmap:true;asynchronous:false;visible:!root.appState.areaDraftRasterUrl
                                }
                            }
                        }
                        Image { objectName: "polygonOverlay"; anchors.fill: parent; source: parent.showingAuto ? root.appState.autoPreviewUrl : root.appState.geometryReady && root.appState.geometryPreviewVisible!==false ? root.appState.editPreviewUrl : root.appState.overlayUrl; visible: !root.originalOnly && !root.appState.areaDraftRasterUrl &&
                                !(root.workspaceMode && editTool.currentIndex===5 && (mapMouse.edgeDragging || mapMouse.edgeFinishing)) &&
                                (mapMouse.direct || overlayVisible.checked || (root.appState.geometryReady && root.appState.geometryPreviewVisible!==false)); opacity: mapMouse.direct ? Math.max(.4,opacitySlider.value) : opacitySlider.value; cache: false; smooth: false }
                        Image { anchors.fill: parent; source: modeTabs.currentIndex === 2 && root.appState.geometryReady ? root.appState.editSelectionUrl : root.appState.selectionUrl; visible: !root.workspaceMode && !root.originalOnly && !parent.showingAuto && !root.appState.areaDraftRasterUrl; cache: false; smooth: false }
                        Canvas {id:polygonCanvas;objectName:"polygonVectorCanvas";width:viewport.width;height:viewport.height
                            x:viewport.contentX-parent.x;y:viewport.contentY-parent.y
                            visible:root.workspaceMode&&!root.originalOnly&&!root.appState.areaDraftRasterUrl
                            onWidthChanged:requestPaint();onHeightChanged:requestPaint();onXChanged:requestPaint();onYChanged:requestPaint()
                            Connections {target:backend;function onChanged(){polygonCanvas.requestPaint()}}
                            Connections {target:viewport;function onZoomChanged(){polygonCanvas.requestPaint()}}
                            onPaint:{var ctx=getContext("2d");ctx.clearRect(0,0,width,height);ctx.lineJoin="round";ctx.lineCap="round"
                                var paths=root.appState.polygonPaths||[],editing=modeTabs.currentIndex===2&&!root.lineEditing
                                function path(row){ctx.beginPath();for(var n=0;n<row.points.length;n++){var p=row.points[n],px=p[0]*viewport.zoom-polygonCanvas.x,py=p[1]*viewport.zoom-polygonCanvas.y;if(n===0)ctx.moveTo(px,py);else ctx.lineTo(px,py)}}
                                if(overlayVisible.checked||mapMouse.direct||root.appState.geometryReady){
                                    ctx.globalAlpha=mapMouse.direct?Math.max(.4,opacitySlider.value):opacitySlider.value
                                    paths.forEach(function(row){path(row);ctx.strokeStyle=row.color;ctx.lineWidth=editing?(root.appState.editStrokeWidth||1.4):row.width;ctx.stroke()})
                                }
                                ctx.globalAlpha=1
                                paths.forEach(function(row){if(!row.selected||rasterCanvas.showingAuto)return;path(row);ctx.strokeStyle="white";ctx.lineWidth=(root.appState.editStrokeWidth||1.4)+1.6;ctx.stroke();ctx.strokeStyle="#0066ff";ctx.lineWidth=root.appState.editStrokeWidth||1.4;ctx.stroke()})
                            }
                        }
                        Image {anchors.fill:parent;source:root.appState.linesUrl||"";visible:root.workspaceMode&&!root.originalOnly&&root.appState.lineVisible!==false;cache:false;smooth:true}
                        Image {anchors.fill:parent;source:root.appState.linePreviewUrl||"";visible:root.workspaceMode&&!root.originalOnly;cache:false;smooth:true}

                        Image {anchors.fill:parent;source:root.appState.matchingUrl||"";visible:root.appState.groupMatching===true&&root.matchingHighlight&&!root.originalOnly;cache:false;smooth:false}
                        Repeater {model:root.workspaceMode&&!root.originalOnly?(root.appState.detailLabels||[]):[]
                            delegate:Label {required property var modelData;x:modelData.x*viewport.zoom;y:modelData.y*viewport.zoom-14;text:modelData.text;color:modelData.color;font.pixelSize:12
                                style:Text.Outline;styleColor:"white"}}
                        Canvas {id:lineDraftCanvas;visible:root.workspaceMode && (root.lineEditing || root.layoutFrameMode)
                            x:Math.max(0,viewport.contentX-rasterCanvas.x);y:Math.max(0,viewport.contentY-rasterCanvas.y)
                            width:Math.max(1,Math.min(viewport.width,rasterCanvas.width-x));height:Math.max(1,Math.min(viewport.height,rasterCanvas.height-y))
                            onXChanged:requestPaint();onYChanged:requestPaint();onWidthChanged:requestPaint();onHeightChanged:requestPaint()
                            onPaint:{var ctx=getContext("2d");ctx.clearRect(0,0,width,height);ctx.save();ctx.translate(-lineDraftCanvas.x,-lineDraftCanvas.y);var pts=mapMouse.lineDragging?(root.appState.lineDragPreview||[]):(root.appState.lineDraft||[])
                                function strokePath(points,selection){
                                    if(!points.length)return
                                    ctx.beginPath();ctx.moveTo(points[0].x*viewport.zoom,points[0].y*viewport.zoom)
                                    for(var i=1;i<points.length;i++)ctx.lineTo(points[i].x*viewport.zoom,points[i].y*viewport.zoom)
                                    ctx.lineJoin="round";ctx.lineCap="round"
                                    if(selection){ctx.strokeStyle="white";ctx.lineWidth=5;ctx.stroke()}
                                    ctx.strokeStyle="#356ac3";ctx.lineWidth=2;ctx.stroke()
                                }
                                if(!mapMouse.lineDragging)(root.appState.lineSelectionPaths||[]).forEach(function(path){strokePath(path,true)})
                                if(mapMouse.lineDrawing)pts=mapMouse.draftPreview(pts)
                                strokePath(pts,mapMouse.lineDragging)
                                if(mapMouse.lineDrawing)pts.forEach(function(point,i){
                                    var focused=i===mapMouse.hoveredDraft||i===mapMouse.draftIndex
                                    ctx.beginPath();ctx.arc(point.x*viewport.zoom,point.y*viewport.zoom,focused?5.5:4,0,Math.PI*2)
                                    ctx.fillStyle=focused?"#dceaff":"white";ctx.fill();ctx.lineWidth=1.6;ctx.stroke()
                                })
                                var extension=root.appState.lineEndPreview||{}
                                if(root.appState.lineTool==="extend" && extension.start){
                                    var a=extension.start,b=extension.target
                                    ctx.lineWidth=2;ctx.strokeStyle="#138673";ctx.fillStyle="#ffffff"
                                    if(b && b.x!==undefined){
                                        ctx.beginPath();ctx.setLineDash([5,4]);ctx.moveTo(a.x*viewport.zoom,a.y*viewport.zoom);ctx.lineTo(b.x*viewport.zoom,b.y*viewport.zoom);ctx.stroke();ctx.setLineDash([])
                                        ctx.strokeRect(b.x*viewport.zoom-4,b.y*viewport.zoom-4,8,8)
                                    }
                                    ctx.beginPath();ctx.arc(a.x*viewport.zoom,a.y*viewport.zoom,4,0,Math.PI*2);ctx.fill();ctx.stroke()
                                }
                                if(mapMouse.frameDragging){ctx.strokeStyle="#356ac3";ctx.fillStyle="#22356ac3";var x=mapMouse.frameStart.x*viewport.zoom,y=mapMouse.frameStart.y*viewport.zoom,w=(mapMouse.frameEnd.x-mapMouse.frameStart.x)*viewport.zoom,h=(mapMouse.frameEnd.y-mapMouse.frameStart.y)*viewport.zoom;ctx.fillRect(x,y,w,h);ctx.strokeRect(x,y,w,h)}
                                ctx.restore()
                            }
                            Connections {target:backend;function onChanged(){lineDraftCanvas.requestPaint()}}
                            Connections {target:viewport;function onZoomChanged(){lineDraftCanvas.requestPaint()}}
                        }
                        Image {
                            objectName: "reviewHighlight"
                            readonly property var mark: root.appState.reviewMarker
                            x: (mark.x || 0)*viewport.zoom; y: (mark.y || 0)*viewport.zoom
                            width: (mark.w || 0)*viewport.zoom; height: (mark.h || 0)*viewport.zoom
                            source: mark.url || ""; smooth: false
                            visible: !root.originalOnly && reviewPanel.visible && showReviewMark.checked && root.appState.reviewPosition>0 && !root.appState.areaDraftRasterUrl
                        }
                        Image {
                            objectName: "areaOverlay"; anchors.fill: parent
                            source: root.appState.areaDraftUrl || root.appState.areaUrl
                            visible: !root.originalOnly && (!!root.appState.areaDraftUrl || areaVisible.checked)
                            cache: false; smooth: false
                        }
                        Canvas {
                            id:connectionCanvas;objectName:"connectionCanvas"
                            width:viewport.width;height:viewport.height;x:viewport.contentX-parent.x;y:viewport.contentY-parent.y
                            visible:root.workspaceMode && !root.originalOnly && (mapMouse.edgePath.length>0||mapMouse.vertexPaths.length>0)
                            readonly property var live:root.appState.connectionLive||{}
                            readonly property var request:live.requested||[]
                            property var lastValid: ({})
                            readonly property bool geometryAtPointer:request.length===2 &&
                                Math.hypot(request[0]*viewport.zoom-(mapMouse.dragX-mapMouse.pressX),
                                           request[1]*viewport.zoom-(mapMouse.dragY-mapMouse.pressY))<3
                            onLiveChanged: {
                                if(visible && live.valid){
                                    lastValid=live
                                    Qt.callLater(viewport.refreshPolygonVectors)
                                }
                                if(visible)requestPaint()
                            }
                            onWidthChanged:requestPaint();onHeightChanged:requestPaint();onXChanged:requestPaint();onYChanged:requestPaint()
                            onPaint: {
                                var ctx=getContext("2d");ctx.clearRect(0,0,width,height)
                                if(!mapMouse.edgePath.length&&!mapMouse.vertexPaths.length)return
                                var scale=viewport.zoom, dx=mapMouse.dragX-mapMouse.pressX, dy=mapMouse.dragY-mapMouse.pressY
                                var current=geometryAtPointer
                                function path(points){
                                    for(var i=0;i<points.length;i++){
                                        var p=points[i], px=p.x*scale-x,py=p.y*scale-y
                                        if(i===0||p.start)ctx.moveTo(px,py);else ctx.lineTo(px,py)
                                    }
                                }
                                function stroke(points,color,weight,dash){
                                    if(!points.length)return
                                    ctx.beginPath();path(points);ctx.lineWidth=weight;ctx.strokeStyle=color
                                    ctx.setLineDash(dash);ctx.stroke();ctx.setLineDash([])
                                }
                                var confirmed=current&&live.valid&&
                                    ((live.arc||[]).length>0||(live.paths||[]).length>0||(live.sharedArcs||[]).length>0)
                                function shifted(points){
                                    return points.map(p=>({x:p.x+dx/scale*p.weight,y:p.y+dy/scale*p.weight,start:p.start}))
                                }
                                var nodes=confirmed?live.arc:shifted(mapMouse.edgePath)
                                var thickness=root.appState.editStrokeWidth||1.4
                                ctx.lineCap="round";ctx.lineJoin="round"
                                if(mapMouse.vertexPaths.length){
                                    if(!confirmed)for(var held of (lastValid.paths||[]))stroke(held,"#627991",thickness,[])
                                    var guides=confirmed?live.paths:mapMouse.vertexPaths.map(shifted)
                                    for(var guide of (guides||[])){
                                        stroke(guide,"#ffffff",thickness+2,[])
                                        stroke(guide,current&&!live.valid?"#aa3544":"#3568c0",thickness,confirmed?[]:[5,3])
                                    }
                                }else if(confirmed){
                                    ctx.fillStyle="rgba(21,133,101,0.18)"
                                    for(var area of (live.areas||[])){
                                        ctx.beginPath();for(var ring of area){path(ring);ctx.closePath()}ctx.fill()
                                    }
                                    stroke(live.arc,"#ffffff",thickness+2,[])
                                    stroke(live.arc,live.limited?"#a06a26":"#3568c0",thickness,[])
                                    for(var part of (live.paths||[])){
                                        stroke(part,"#ffffff",thickness+2,[])
                                        stroke(part,"#3568c0",thickness,[])
                                    }
                                    for(var shared of (live.sharedArcs||[])){
                                        stroke(shared,"#ffffff",thickness+4,[])
                                        stroke(shared,"#16836b",thickness+2,[])
                                    }
                                } else if(current && !live.valid && lastValid.valid) {
                                    stroke(lastValid.arc,"#ffffff",thickness+2,[])
                                    stroke(lastValid.arc,"#a06a26",thickness,[])
                                    for(var prior of (lastValid.paths||[]))stroke(prior,"#a06a26",thickness,[])
                                    for(var retained of (lastValid.sharedArcs||[]))stroke(retained,"#538d7d",thickness+1,[])
                                    nodes=[]
                                } else {
                                    stroke(nodes,"#ffffff",thickness+1.6,[])
                                    stroke(nodes,current&&!live.valid?"#aa3544":"#395b9b",Math.max(1.3,thickness),[5,3])
                                }
                                var priorX=-1000,priorY=-1000
                                ctx.fillStyle="white";ctx.strokeStyle="#3568c0";ctx.lineWidth=1
                                for(var p of nodes){
                                    var vx=p.x*scale-x,vy=p.y*scale-y
                                    if(Math.hypot(vx-priorX,vy-priorY)<7)continue
                                    ctx.beginPath();ctx.arc(vx,vy,2.4,0,Math.PI*2);ctx.fill();ctx.stroke();priorX=vx;priorY=vy
                                }
                                // The pointer is visible immediately even before topology has finished.
                                var mx=mapMouse.dragX-x,my=mapMouse.dragY-y
                                ctx.strokeStyle=current&&(live.limited||!live.valid)?"#b94d48":"#415579"
                                ctx.lineWidth=1.6;ctx.strokeRect(mx-4,my-4,8,8)
                            }
                        }
                        Canvas {
                            id: editCanvas; objectName: "editCanvas"
                            // Keep the drawing surface bounded to the viewport at every zoom level.
                            width: viewport.width; height: viewport.height
                            x: viewport.contentX - parent.x; y: viewport.contentY - parent.y
                            visible: !root.originalOnly && modeTabs.currentIndex === 2 && !root.appState.geometryReady && !root.appState.areaDraftRasterUrl
                            onWidthChanged: requestPaint(); onHeightChanged: requestPaint()
                            onXChanged: requestPaint(); onYChanged: requestPaint()
                            Connections { target: backend; function onChanged() { editCanvas.requestPaint() } }
                            onPaint: {
                                var ctx = getContext("2d"); ctx.clearRect(0,0,width,height)
                                if (mapMouse.direct) {
                                    ctx.strokeStyle="#e52c7a"; ctx.lineWidth=root.appState.editStrokeWidth||1.4
                                    if (mapMouse.edgeDragging) {
                                        if(root.workspaceMode)return
                                        ctx.beginPath()
                                        for (var n=0; n<mapMouse.edgePath.length; n++) {
                                            var node=mapMouse.edgePath[n]
                                            var ex=node.x*viewport.zoom+(mapMouse.dragX-mapMouse.pressX)*node.weight-x
                                            var ey=node.y*viewport.zoom+(mapMouse.dragY-mapMouse.pressY)*node.weight-y
                                            if (n===0) ctx.moveTo(ex,ey)
                                            else ctx.lineTo(ex,ey)
                                        }
                                        ctx.stroke()
                                    } else if (mapMouse.snap.arc && mapMouse.snap.arc.length) {
                                        ctx.beginPath();for(var a=0;a<mapMouse.snap.arc.length;a++){var hp=mapMouse.snap.arc[a];if(a===0)ctx.moveTo(hp.x*viewport.zoom-x,hp.y*viewport.zoom-y);else ctx.lineTo(hp.x*viewport.zoom-x,hp.y*viewport.zoom-y)}ctx.stroke()
                                    } else if (mapMouse.snap.x!==undefined) {
                                        ctx.beginPath(); ctx.arc(mapMouse.snap.x*viewport.zoom-x,mapMouse.snap.y*viewport.zoom-y,5,0,2*Math.PI); ctx.stroke()
                                    }
                                    ctx.fillStyle="#ffffff"
                                    var shown=[]
                                    for(var v=0;v<(mapMouse.snap.nodes||[]).length;v++){
                                        var node=mapMouse.snap.nodes[v],px=node.x*viewport.zoom-x,py=node.y*viewport.zoom-y
                                        if(shown.some(p=>Math.hypot(p[0]-px,p[1]-py)<7))continue
                                        ctx.beginPath();ctx.arc(px,py,2.5,0,Math.PI*2);ctx.fill();ctx.stroke();shown.push([px,py])
                                    }
                                    return
                                }
                                if ((mapMouse.lassoDragging || mapMouse.selectingVertices) && mapMouse.lassoPoints.length) {
                                    var lasso=mapMouse.lassoPoints
                                    ctx.beginPath(); ctx.moveTo(lasso[0][0]*viewport.zoom-x,lasso[0][1]*viewport.zoom-y)
                                    for(var k=1;k<lasso.length;k++)ctx.lineTo(lasso[k][0]*viewport.zoom-x,lasso[k][1]*viewport.zoom-y)
                                    ctx.closePath();ctx.fillStyle="rgba(0,110,210,0.12)";ctx.fill()
                                    ctx.strokeStyle="#006eff";ctx.lineWidth=2;ctx.stroke()
                                }
                                var marker=mapMouse.toolSnap||{}
                                if(root.capturesSnap && marker.x!==undefined){
                                    ctx.strokeStyle="#138673";ctx.lineWidth=2
                                    var sx=marker.x*viewport.zoom-x, sy=marker.y*viewport.zoom-y
                                    if(marker.kind==="vertex" || marker.kind==="intersection")ctx.strokeRect(sx-4,sy-4,8,8)
                                    else{ctx.beginPath();ctx.arc(sx,sy,4,0,Math.PI*2);ctx.stroke()}
                                }
                                if(root.vertexTools && root.appState.vertexMode!=="drag"){
                                    var candidates=marker.nodes||[], shown=[]
                                    ctx.strokeStyle=root.appState.vertexMode==="erase"?"#c83b53":"#356ac3";ctx.lineWidth=1.5
                                    ctx.fillStyle="white"
                                    for(var point of candidates){
                                        var px=point.x*viewport.zoom-x,py=point.y*viewport.zoom-y
                                        if(shown.some(p=>Math.hypot(p[0]-px,p[1]-py)<7))continue
                                        ctx.beginPath();ctx.arc(px,py,point.distance*viewport.zoom<=8?3.5:2.4,0,Math.PI*2);ctx.fill();ctx.stroke();shown.push([px,py])
                                    }
                                    var marks=root.appState.vertexMarks||[]
                                    var erasing=root.appState.vertexMode==="erase"
                                    ctx.fillStyle=erasing?"#c1203d":"#356ac3"
                                    for(var m=0;m<marks.length;m++){
                                        var mx=marks[m].x*viewport.zoom-x+(mapMouse.movingVertices?mapMouse.dragX-mapMouse.pressX:0)
                                        var my=marks[m].y*viewport.zoom-y+(mapMouse.movingVertices?mapMouse.dragY-mapMouse.pressY:0)
                                        if(mx < -8 || my < -8 || mx > width+8 || my > height+8)continue
                                        if(erasing){
                                            ctx.beginPath();ctx.moveTo(mx-4.5,my-4.5);ctx.lineTo(mx+4.5,my+4.5);ctx.moveTo(mx-4.5,my+4.5);ctx.lineTo(mx+4.5,my-4.5)
                                            ctx.strokeStyle="#ffffff";ctx.lineWidth=5;ctx.stroke()
                                            ctx.strokeStyle="#c1203d";ctx.lineWidth=2.6;ctx.stroke()
                                        }else{
                                            ctx.strokeStyle="#ffffff";ctx.lineWidth=2
                                            ctx.fillRect(mx-4,my-4,8,8);ctx.strokeRect(mx-4,my-4,8,8)
                                        }
                                    }
                                    return
                                }
                                var points = editTool.currentIndex === 4 ? root.appState.vertexPoints : mapMouse.draftPreview(root.appState.editPoints)
                                ctx.strokeStyle = editTool.currentIndex === 4 ? "#356ac3" : "#ed2f8c"; ctx.lineWidth = 2
                                if (points.length && editTool.currentIndex !== 4) {
                                    ctx.beginPath(); ctx.moveTo(points[0].x * viewport.zoom-x, points[0].y * viewport.zoom-y)
                                    for (var i=1; i<points.length; i++) ctx.lineTo(points[i].x * viewport.zoom-x, points[i].y * viewport.zoom-y)
                                    if (editTool.currentIndex === 3 && points.length > 2) {
                                        ctx.closePath(); ctx.fillStyle = "#3376cdb7"; ctx.fill()
                                    }
                                    ctx.stroke()
                                }
                                for (var j=0; j<points.length; j++) {
                                    var px = points[j].x * viewport.zoom-x; var py = points[j].y * viewport.zoom-y
                                    if (px < -5 || py < -5 || px > width+5 || py > height+5) continue
                                    var focused=j===mapMouse.hoveredDraft||j===mapMouse.draftIndex
                                    ctx.beginPath(); ctx.arc(px,py,focused?5.5:4,0,Math.PI*2)
                                    ctx.fillStyle = focused?"#ffeaf1":"white"; ctx.fill(); ctx.stroke()
                                }
                                if (mapMouse.vertexDragging && root.appState.vertexSource.x !== undefined) {
                                    ctx.strokeStyle = "#ed2f8c"; ctx.beginPath()
                                    ctx.moveTo(root.appState.vertexSource.x * viewport.zoom-x, root.appState.vertexSource.y * viewport.zoom-y)
                                    ctx.lineTo(mapMouse.dragX-x,mapMouse.dragY-y); ctx.stroke()
                                    ctx.beginPath(); ctx.arc(mapMouse.dragX-x,mapMouse.dragY-y,6,0,Math.PI*2); ctx.stroke()
                                }
                            }
                        }
                        MouseArea {
                            id: mapMouse; objectName: "mapMouse"
                            anchors.fill: parent
                            acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
                            readonly property bool lassoMode: !root.lineEditing && !root.layoutFrameMode && !root.viewing && !root.originalOnly && modeTabs.currentIndex===2 && editTool.currentIndex===0 && lassoToggle.checked && !parent.showingAuto
                            property bool lassoDragging: false
                            property var lassoPoints: []
                            property bool lassoAdditive: false
                            property bool lineDragging: false
                            property bool frameDragging: false
                            property point frameStart
                            property point frameEnd
                            property bool panning: false
                            property bool panMoved:false
                            property var panOrigin: ({})
                            property real panContentX: 0
                            property real panContentY: 0
                            onLassoModeChanged: { if (!lassoMode) { lassoDragging=false;lassoPoints=[];editCanvas.requestPaint() } }
                            property bool vertexDragging: false
                            property int draftIndex: -1
                            property int hoveredDraft: -1
                            property var draftPosition: ({})
                            property bool draftMoved: false
                            property bool draftClickConsumed: false
                            readonly property bool lineDrawing: root.lineEditing && root.appState.lineTool==="draw"
                            readonly property bool draftEnabled: !root.originalOnly && !root.viewing && !root.appState.busy &&
                                (lineDrawing || !parent.showingAuto && !root.appState.polygonsLocked && (root.polygonCut || root.polygonDraw))
                            readonly property var draftPoints: lineDrawing ? (root.appState.lineDraft||[]) : root.appState.editPoints
                            function draftHit(x,y,includeAnchor=false){
                                if(!draftEnabled)return -1
                                var best=-1, threshold=7
                                for(var i=0;i<draftPoints.length;++i){
                                    if(!includeAnchor && lineDrawing && i===0 && root.appState.lineContinuing)continue
                                    var p=draftPoints[i]
                                    var distance=Math.hypot(p.x*viewport.zoom-x,p.y*viewport.zoom-y)
                                    if(distance<threshold){best=i;threshold=distance}
                                }
                                return best
                            }
                            function draftPreview(points){
                                if(draftIndex<0||!draftMoved||draftIndex>=points.length)return points
                                var preview=points.slice()
                                preview[draftIndex]=draftPosition
                                return preview
                            }
                            function repaintDraft(){
                                editCanvas.requestPaint()
                                lineDraftCanvas.requestPaint()
                            }
                            function moveDraft(x,y){
                                var source=draftPoints[draftIndex]
                                if(!source)return
                                var px=source.x+(x-pressX)/viewport.zoom,py=source.y+(y-pressY)/viewport.zoom
                                var node=root.capturesSnap?
                                    backend.snapEditPoint(px,py,(root.appState.snapRadius||8)/viewport.zoom,root.appState.snapType):{}
                                draftPosition=node.x===undefined?{x:px,y:py}:node
                                draftMoved=true
                                repaintDraft()
                            }
                            onDraftEnabledChanged: if(!draftEnabled && draftIndex>=0){draftIndex=-1;repaintDraft()}
                            property real dragX: 0
                            property real dragY: 0
                            property real pressX: 0
                            property real pressY: 0
                            readonly property bool direct: !root.lineEditing && !root.layoutFrameMode && !root.appState.polygonsLocked && !root.pickingDrawGroup && !root.viewing && !root.originalOnly && modeTabs.currentIndex===2 && (editTool.currentIndex===5 || root.vertexTools && root.appState.vertexMode==="drag")
                            property var edgePath: []
                            property var vertexPaths: []
                            property var markedPress: ({})
                            property bool edgeFinishing: false
                            readonly property bool edgeDragging: (edgePath.length>0||vertexPaths.length>0) && !edgeFinishing
                            readonly property bool vertexGestureEnabled: root.vertexTools && !root.viewing && !root.originalOnly &&
                                !root.appState.polygonsLocked && !root.appState.geometryReady && !rasterCanvas.showingAuto
                            property var snap: ({})
                            property var toolSnap: ({})
                            property bool vertexBrush: false
                            readonly property bool movingVertices: vertexPaths.length>0
                            property bool selectingVertices: false
                            property real brushX: 0
                            property real brushY: 0
                            hoverEnabled: draftEnabled || direct || root.capturesSnap || root.vertexTools || root.lineEditing && root.appState.lineTool==="extend"
                            Timer {id:connectionTimer;interval:60;onTriggered:{if(mapMouse.edgeDragging)backend.previewBoundaryConnection((mapMouse.dragX-mapMouse.pressX)/viewport.zoom,(mapMouse.dragY-mapMouse.pressY)/viewport.zoom,8/viewport.zoom)}}
                            function clearEdge() {
                                connectionTimer.stop();edgeFinishing=false;edgePath=[];vertexPaths=[];markedPress={};snap={}
                                connectionCanvas.lastValid={}
                                backend.cancelEdgeDrag();editCanvas.requestPaint();connectionCanvas.requestPaint()
                            }
                            function completeEdgePreview() {
                                if(!edgeFinishing || root.appState.busy)return
                                viewport.refreshPolygonVectors()
                                clearEdge()
                            }
                            function abortEditGesture() {
                                if(draftIndex>=0){draftIndex=-1;draftMoved=false;repaintDraft();return true}
                                if(edgeDragging){clearEdge();return true}
                                if(vertexBrush){vertexBrush=false;backend.finishVertexBrush(false);editCanvas.requestPaint();return true}
                                if(selectingVertices || markedPress.x!==undefined){
                                    selectingVertices=false;markedPress={};lassoPoints=[];editCanvas.requestPaint();return true
                                }
                                return false
                            }
                            onDirectChanged: { if (!direct && editTool.currentIndex!==4 && edgeDragging) clearEdge() }
                            onVertexGestureEnabledChanged: {if(!vertexGestureEnabled)abortEditGesture()}
                            Connections {target:root
                                function onOriginalOnlyChanged(){if(root.originalOnly)mapMouse.abortEditGesture()}
                                function onViewingChanged(){if(root.viewing)mapMouse.abortEditGesture()}
                            }
                            onExited: { snap={};toolSnap={};hoveredDraft=-1;repaintDraft() }
                            preventStealing: draftIndex>=0 || direct || vertexDragging || lassoMode || panning || vertexBrush || selectingVertices || movingVertices
                            onPressed: function(mouse) {
                                if(edgeFinishing){mouse.accepted=false;return}
                                if(mouse.button===Qt.RightButton)return
                                panMoved=false
                                draftClickConsumed=false
                                if(mouse.button===Qt.LeftButton)root.lastToolPoint=mapToItem(viewport,mouse.x,mouse.y)
                                if(root.workspaceMode&&(root.lineSampleType||root.appState.groupMatching===true||root.viewing||root.originalOnly||mouse.button===Qt.MiddleButton)){
                                    panning=true;viewport.beginFreePan(mapToItem(viewport,mouse.x,mouse.y));return
                                }
                                if (mouse.button===Qt.MiddleButton) {
                                    panning=true;panOrigin=mapToItem(viewport,mouse.x,mouse.y)
                                    panContentX=viewport.contentX;panContentY=viewport.contentY;return
                                }
                                if(root.layoutFrameMode && mouse.button===Qt.LeftButton){frameDragging=true;frameStart=Qt.point(mouse.x/viewport.zoom,mouse.y/viewport.zoom);frameEnd=frameStart;lineDraftCanvas.requestPaint();return}
                                if(mouse.button===Qt.LeftButton && !root.pickingDrawGroup){
                                    draftIndex=draftHit(mouse.x,mouse.y)
                                    if(draftIndex>=0){
                                        pressX=mouse.x;pressY=mouse.y;draftMoved=false;draftClickConsumed=true
                                        repaintDraft();return
                                    }
                                }
                                if(root.lineEditing){
                                    if(root.appState.lineTool==="drag" || root.appState.lineTool==="vertex"){
                                        pressX=mouse.x;pressY=mouse.y;lineDragging=backend.beginLineDrag(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom)
                                    }
                                    return
                                }
                                if(root.viewing || root.originalOnly){mouse.accepted=false;return}
                                if(root.workspaceMode&&(root.appState.polygonsLocked||parent.showingAuto)){mouse.accepted=false;return}
                                if(root.pickingDrawGroup)return
                                if(root.vertexTools && root.appState.vertexMode!=="drag"){
                                    pressX=dragX=mouse.x;pressY=dragY=mouse.y
                                    if(!vertexGestureEnabled)return
                                    if(root.appState.vertexMode==="erase"){
                                        vertexBrush=backend.beginVertexBrush();brushX=mouse.x;brushY=mouse.y
                                        if(vertexBrush)backend.markVertexPoints(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom,false)
                                    }else{
                                        var picked=backend.beginMarkedVertexDrag(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom)
                                        markedPress=picked.point||{}
                                        connectionCanvas.lastValid={}
                                        vertexPaths=picked.paths||[]
                                        selectingVertices=markedPress.x===undefined
                                        lassoPoints=selectingVertices?[[mouse.x/viewport.zoom,mouse.y/viewport.zoom]]:[]
                                        if(edgeDragging)viewport.refreshPolygonVectors()
                                        editCanvas.requestPaint();connectionCanvas.requestPaint()
                                    }
                                    return
                                }
                                if (lassoMode) {
                                    if (root.appState.busy) return
                                    backend.clearEditLine()
                                    lassoDragging=true;lassoPoints=[[mouse.x/viewport.zoom,mouse.y/viewport.zoom]]
                                    lassoAdditive=!!(mouse.modifiers & (Qt.ControlModifier|Qt.MetaModifier|Qt.ShiftModifier))
                                    editCanvas.requestPaint();return
                                }
                                if (direct) {
                                    connectionCanvas.lastValid={}
                                    pressX=dragX=mouse.x; pressY=dragY=mouse.y
                                    edgePath=backend.beginEdgeDrag(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom,singleEdge.checked)
                                    if(!edgeDragging)mouse.accepted=false
                                    else viewport.refreshPolygonVectors()
                                    editCanvas.requestPaint();connectionCanvas.requestPaint();return
                                }
                                if (modeTabs.currentIndex === 2 && editTool.currentIndex === 4) {
                                    pressX = dragX = mouse.x; pressY = dragY = mouse.y
                                    vertexDragging = backend.beginVertexDrag(mouse.x/viewport.zoom,mouse.y/viewport.zoom,9/viewport.zoom)
                                }
                            }
                            onPositionChanged: function(mouse) {
                                if(draftIndex>=0){
                                    if(draftMoved || Math.hypot(mouse.x-pressX,mouse.y-pressY)>3)moveDraft(mouse.x,mouse.y)
                                    return
                                }
                                if(draftEnabled){
                                    var index=draftHit(mouse.x,mouse.y)
                                    if(hoveredDraft!==index){hoveredDraft=index;repaintDraft()}
                                }
                                if(frameDragging){frameEnd=Qt.point(mouse.x/viewport.zoom,mouse.y/viewport.zoom);lineDraftCanvas.requestPaint();return}
                                if(lineDragging){dragX=mouse.x;dragY=mouse.y;backend.previewLineDrag((dragX-pressX)/viewport.zoom,(dragY-pressY)/viewport.zoom);return}
                                if (panning) {
                                    var current=mapToItem(viewport,mouse.x,mouse.y)
                                    if(root.workspaceMode){if(Math.hypot(current.x-viewport.freePanOrigin.x,current.y-viewport.freePanOrigin.y)>3){panMoved=true;root.lastToolPoint=Qt.point(-1000,-1000)}viewport.moveFreePan(current);return}
                                    viewport.contentX=Math.max(0,Math.min(Math.max(0,viewport.contentWidth-viewport.width),panContentX+panOrigin.x-current.x))
                                    viewport.contentY=Math.max(0,Math.min(Math.max(0,viewport.contentHeight-viewport.height),panContentY+panOrigin.y-current.y));return
                                }
                                if(root.lineEditing && root.appState.lineTool==="extend"){
                                    backend.previewLineEnd(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom);return
                                }
                                if(vertexBrush){
                                    if(Math.hypot(mouse.x-brushX,mouse.y-brushY)>3){
                                        backend.markVertexStroke(brushX/viewport.zoom,brushY/viewport.zoom,mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom)
                                        toolSnap=backend.hoverVertices(mouse.x/viewport.zoom,mouse.y/viewport.zoom,18/viewport.zoom)
                                        editCanvas.requestPaint()
                                        brushX=mouse.x;brushY=mouse.y
                                    }
                                    return
                                }
                                if (lassoDragging || selectingVertices) {
                                    var points=lassoPoints, last=points[points.length-1]
                                    if (Math.hypot(mouse.x-last[0]*viewport.zoom,mouse.y-last[1]*viewport.zoom)>=3) {
                                        if(points.length>=2048)points=points.filter(function(p,i){return i%2===0})
                                        lassoPoints=points.concat([[mouse.x/viewport.zoom,mouse.y/viewport.zoom]])
                                        editCanvas.requestPaint()
                                    }
                                    return
                                }
                                if(root.capturesSnap){
                                    toolSnap=backend.snapEditPoint(mouse.x/viewport.zoom,mouse.y/viewport.zoom,(root.appState.snapRadius||8)/viewport.zoom,root.appState.snapType)
                                    editCanvas.requestPaint()
                                } else if(root.vertexTools && root.appState.vertexMode!=="drag"){
                                    toolSnap=backend.hoverVertices(mouse.x/viewport.zoom,mouse.y/viewport.zoom,18/viewport.zoom)
                                    editCanvas.requestPaint()
                                }
                                if (direct && !edgeDragging) {
                                    snap=backend.edgeHover(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom)
                                    editCanvas.requestPaint()
                                }
                                if (edgeDragging || vertexDragging) { dragX=mouse.x; dragY=mouse.y; editCanvas.requestPaint();if(root.workspaceMode&&edgeDragging){connectionCanvas.requestPaint();if(!connectionTimer.running)connectionTimer.start()} }
                            }
                            onReleased: function(mouse) {
                                if(mouse.button===Qt.RightButton)return
                                if(draftIndex>=0){
                                    if(draftMoved || Math.hypot(mouse.x-pressX,mouse.y-pressY)>3)moveDraft(mouse.x,mouse.y)
                                    var index=draftIndex, target=draftPosition, remove=!draftMoved
                                    draftIndex=-1;draftMoved=false
                                    if(lineDrawing)backend.changeLineDraftPoint(index,target.x||0,target.y||0,remove)
                                    else backend.changeDraftPoint(index,target.x||0,target.y||0,remove)
                                    repaintDraft();return
                                }
                                if(panning&&root.workspaceMode){panning=false;return}
                                if (mouse.button===Qt.MiddleButton) { panning=false;return }
                                if(frameDragging){frameDragging=false;root.layoutFrameMode=false;backend.setExportFrame(Math.min(frameStart.x,frameEnd.x),Math.min(frameStart.y,frameEnd.y),Math.max(frameStart.x,frameEnd.x),Math.max(frameStart.y,frameEnd.y));lineDraftCanvas.requestPaint();return}
                                if(lineDragging){lineDragging=false;if(Math.hypot(mouse.x-pressX,mouse.y-pressY)>2)backend.finishLineDrag((mouse.x-pressX)/viewport.zoom,(mouse.y-pressY)/viewport.zoom);else backend.cancelLineDrag();return}
                                if(vertexBrush){
                                    backend.markVertexStroke(brushX/viewport.zoom,brushY/viewport.zoom,mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom)
                                    vertexBrush=false;backend.finishVertexBrush(true);return
                                }
                                if(markedPress.x!==undefined && (!movingVertices || Math.hypot(mouse.x-pressX,mouse.y-pressY)<=2)){
                                    if(Math.hypot(mouse.x-pressX,mouse.y-pressY)<=2)backend.markVertexPoints(markedPress.x,markedPress.y,8/viewport.zoom,true)
                                    clearEdge();return
                                }
                                if(selectingVertices){
                                    selectingVertices=false
                                    if(lassoPoints.length>=3)backend.lassoVertices(JSON.stringify(lassoPoints.concat([[mouse.x/viewport.zoom,mouse.y/viewport.zoom]])))
                                    else if(Math.hypot(mouse.x-pressX,mouse.y-pressY)<=3)backend.markVertexPoints(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom,true)
                                    lassoPoints=[];editCanvas.requestPaint();return
                                }
                                if (lassoDragging) {
                                    if(lassoPoints.length>=3)backend.selectLasso(JSON.stringify(lassoPoints.concat([[mouse.x/viewport.zoom,mouse.y/viewport.zoom]])),lassoAdditive)
                                    else backend.selectForEdit(mouse.x/viewport.zoom,mouse.y/viewport.zoom)
                                    lassoDragging=false;lassoPoints=[];editCanvas.requestPaint();return
                                }
                                if (edgeDragging) {
                                    var dx=mouse.x-pressX, dy=mouse.y-pressY
                                    var travelled=Math.hypot(dx,dy)
                                    var confirmedNudge=root.workspaceMode&&travelled>=1&&
                                        connectionCanvas.geometryAtPointer&&connectionCanvas.live.valid
                                    if (travelled>2 || confirmedNudge) {
                                        if(root.workspaceMode){
                                            connectionTimer.stop()
                                            dragX=mouse.x;dragY=mouse.y;edgeFinishing=true
                                            connectionCanvas.requestPaint()
                                        }
                                        backend.finishEdgeDrag(dx/viewport.zoom,dy/viewport.zoom)
                                        if(edgeFinishing && root.appState.busy)return
                                    }
                                    clearEdge(); return
                                }
                                if (vertexDragging) {
                                    if (Math.abs(mouse.x-pressX)+Math.abs(mouse.y-pressY) > 2)
                                        backend.finishVertexDrag(mouse.x/viewport.zoom,mouse.y/viewport.zoom)
                                    else backend.cancelVertexDrag()
                                    vertexDragging=false; editCanvas.requestPaint()
                                }
                            }
                            onCanceled: { panning=false;abortEditGesture();if(lineDragging)backend.clearLineDraft();lineDragging=false;frameDragging=false;lassoDragging=false;lassoPoints=[];if(!edgeFinishing)clearEdge(); vertexDragging=false; backend.cancelVertexDrag(); editCanvas.requestPaint() }
                            cursorShape: (root.attributeBrushMode||root.lineSampleType||root.appState.groupMatching===true)?Qt.CrossCursor:panning ? Qt.ClosedHandCursor : (draftEnabled && (hoveredDraft>=0 || draftIndex>=0)) ? Qt.SizeAllCursor : root.viewing || root.originalOnly ? Qt.OpenHandCursor : lassoMode ? Qt.CrossCursor : (modeTabs.currentIndex === 2 && editTool.currentIndex > 0) ? Qt.CrossCursor : Qt.ArrowCursor
                            onClicked: function(mouse) {
                                if(mouse.button===Qt.RightButton){
                                    var index=draftHit(mouse.x,mouse.y,true)
                                    if(index>=0){
                                        if(lineDrawing)backend.changeLineDraftPoint(index,0,0,true)
                                        else backend.changeDraftPoint(index,0,0,true)
                                        repaintDraft()
                                        return
                                    }
                                    if(root.vertexTools && root.appState.vertexMode==="erase"){
                                        backend.unmarkVertex(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom)
                                        return
                                    }
                                    if(!root.originalOnly && !parent.showingAuto && !root.layoutFrameMode &&
                                            !root.lineSampleType && !root.appState.groupMatching &&
                                            backend.inspectPolygon(mouse.x/viewport.zoom,mouse.y/viewport.zoom)){
                                        root.polygonInspector=true;attributeTarget.currentIndex=0
                                        root.attributesPinned=true
                                    }
                                    return
                                }
                                if(draftClickConsumed){draftClickConsumed=false;return}
                                if(panMoved){panMoved=false;return}
                                if(root.lineSampleType&&mouse.button===Qt.LeftButton){if(backend.sampleWorkspaceLineColor(mouse.x/viewport.zoom,mouse.y/viewport.zoom,root.lineSampleType,root.lineSampleSourceOnly)){root.lineSampleType=0;root.originalOnly=root.lineSampleOriginal;root.openWorkspacePanel("lines")};return}
                                if(root.appState.groupMatching===true&&mouse.button===Qt.LeftButton){backend.pickMatchingGroup(mouse.x/viewport.zoom,mouse.y/viewport.zoom);return}
                                if(root.lineEditing){if(root.appState.lineTool!=="drag" && root.appState.lineTool!=="vertex")backend.lineClick(mouse.x/viewport.zoom,mouse.y/viewport.zoom,8/viewport.zoom,!!(mouse.modifiers&(Qt.ShiftModifier|Qt.ControlModifier|Qt.MetaModifier)));return}
                                if (root.viewing || root.originalOnly || root.layoutFrameMode || mouse.button!==Qt.LeftButton || parent.showingAuto || direct || lassoMode) return
                                var x = mouse.x / viewport.zoom; var y = mouse.y / viewport.zoom
                                if(root.pickingDrawGroup){if(backend.pickDrawGroup(x,y))root.pickingDrawGroup=false;return}
                                if(root.polygonCut){backend.cutClick(x,y,(root.appState.snapRadius||8)/viewport.zoom);return}
                                if(root.polygonDraw && root.drawSnap){
                                    var node=backend.snapEditPoint(x,y,(root.appState.snapRadius||8)/viewport.zoom,root.appState.snapType)
                                    backend.addEditPoint(node.x===undefined?x:node.x,node.y===undefined?y:node.y)
                                    return
                                }
                                if(root.attributeBrushMode){root.brushClick(x,y);return}
                                if (modeTabs.currentIndex === 2) {
                                    if (editTool.currentIndex === 0) backend.selectForEdit(x,y)
                                    else if (editTool.currentIndex !== 4) backend.addEditPoint(x,y)
                                }
                                else backend.selectAt(x,y)
                            }
                            onWheel: function(wheel) {
                                if(draftIndex>=0||vertexDragging||edgeDragging||edgeFinishing||vertexBrush||selectingVertices||lineDragging||lassoDragging){wheel.accepted=true;return}
                                viewport.handleWheel(wheel,mapToItem(viewport,wheel.x,wheel.y))
                            }
                        }
                    }
                    Column {
                        anchors.centerIn: parent; width: Math.min(parent.width - 60, 380); spacing: 16
                        visible: root.appState.rasterUrl === ""
                        Label { text: "От карты — к данным"; font.pixelSize: 28; font.bold: true; color: "#24484b"; width: parent.width; horizontalAlignment: Text.AlignHCenter }
                        Label { text: "Откройте привязанную геологическую карту. Исходник останется основой для проверки каждой границы."; wrapMode: Text.WordWrap; width: parent.width; horizontalAlignment: Text.AlignHCenter; color: "#6b8285"; font.pixelSize: 15 }
                        ActionButton { anchors.horizontalCenter: parent.horizontalCenter; text: "Восстановить рабочую копию"; visible: root.appState.recoveries.length > 0; onClicked: recoveryDialog.open() }
                    }
                    ScrollBar.horizontal: ScrollBar { }
                    ScrollBar.vertical: ScrollBar { }
                }
                Rectangle {
                    Layout.fillWidth: true; height: 24; color: "#f0f2f5"
                    Label { anchors.verticalCenter: parent.verticalCenter; x: 12; width: parent.width - 24; elide: Text.ElideRight; text: root.appState.metadata || "Q — просмотр · V — выбор · колесо — масштаб · F1 — справка"; font.pixelSize: 10; color: "#4c676c" }
                }
            }
            Rectangle {
                id: attributesPanel; objectName: "attributesPanel"; visible: root.attributesShown&&(!root.appState.lineMode||root.polygonInspector)
                parent: viewport; anchors.right: parent.right; anchors.top: parent.top; z: 120
                width: 292; height: Math.min(viewport.height,attributeControls.implicitHeight+attributesHeader.height+36); color: "#ffffff"; border.color: "#dce0e6"
                MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function(wheel){wheel.accepted=true} }
                property var scopeData: ({count:0,values:{},mixed:[],epoch:0})
                property int draftToken: 0
                property bool resetting: false
                property bool noteEdited: false
                property string initialNote: ""
                property int dataEpoch: root.appState.attributeEpoch || 0
                property string selectionKey: String(root.appState.selection.object_id || 0)+JSON.stringify(root.appState.editSelected)
                property string scopeSpec: JSON.stringify({mode:["selected","group","filtered"][attributeTarget.currentIndex],group:attributeGroup.currentValue||0,
                    query:attributeQuery.text,review:["all","unreviewed","accepted","edited"][attributeReview.currentIndex],missing:attributeMissing.checked})
                function refreshScope() {
                    if(!noteField)return
                    resetting=true
                    scopeData=backend.attributeScope(scopeSpec)
                    noteField.text=scopeData.values.note || ""
                    initialNote=noteField.text;noteEdited=false;draftToken++
                    resetting=false
                }
                function patch() {
                    var result={}
                    if(noteEdited || noteField.text!==initialNote)result.note=noteField.text
                    for(var i=0;i<attributeRepeater.count;i++) {
                        var editor=attributeRepeater.itemAt(i)
                        if(editor.isChanged())result[editor.field.key]=editor.readValue()
                    }
                    return JSON.stringify(result)
                }
                onScopeSpecChanged: refreshScope()
                onDataEpochChanged: refreshScope()
                onSelectionKeyChanged: if(attributeTarget.currentIndex===0)refreshScope()
                Component.onCompleted: refreshScope()
                RowLayout {
                    id: attributesHeader; objectName: "attributesHeader"
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 12; height: 34
                    Label { text: "Атрибуты"; font.bold: true; Layout.fillWidth: true; Layout.minimumWidth: 0; elide: Text.ElideRight }
                    ActionButton { text: "Поля…"; objectName: "manageFieldsButton"; Layout.preferredWidth: 70; enabled: !!root.appState.rasterUrl && !root.appState.busy; onClicked: schemaManager.open() }
                    ActionButton { text: "×"; description: "Закрыть атрибуты"; objectName: "closeAttributes"; Layout.preferredWidth: 30; onClicked: root.attributesPinned=false }
                }
                ColumnLayout {
                    id: attributeControls
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    anchors.top: attributesHeader.bottom; anchors.leftMargin: 12; anchors.rightMargin: 12; anchors.bottomMargin: 12; anchors.topMargin: 6; spacing: 8
                    ComboBox { implicitHeight: 34; id: attributeTarget; objectName: "attributeTarget"; Layout.fillWidth: true; model: ["Выделенные объекты","Группа","По фильтру"] }
                    GroupPicker {implicitHeight:34;id:attributeGroup;objectName:"attributeGroup";Layout.fillWidth:true
                        visible:attributeTarget.currentIndex>0;model:root.scopedGroupChoices
                        emptyLabel:attributeTarget.currentIndex===2?"Все группы":"Выберите группу"
                        description:"Выбрать группу для заполнения атрибутов"}
                    TextField { implicitHeight: 34; id: attributeQuery; objectName: "attributeQuery"; visible: attributeTarget.currentIndex===2; Layout.fillWidth: true; placeholderText: "Поиск по атрибутам" }
                    ComboBox { implicitHeight: 34; id: attributeReview; objectName: "attributeReview"; visible: attributeTarget.currentIndex===2; Layout.fillWidth: true; model:["Все состояния","Не проверен","Принят","Изменён вручную"] }
                    CheckBox { implicitHeight: 30; id: attributeMissing; visible: attributeTarget.currentIndex===2; text: "Без обязательных значений" }
                    Label { text: "Объектов: "+attributesPanel.scopeData.count; font.bold: true }
                    CheckBox { implicitHeight: 30; id: scopeOnlyEmpty; objectName: "scopeOnlyEmpty"; text: "Только незаполненные"; checked: true; visible: attributesPanel.scopeData.count>1 }
                    ScrollView { id: attributeScroll; Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredHeight: Math.min(attributeForm.implicitHeight,Math.max(90,viewport.height-330)); contentWidth: availableWidth; clip: true
                        ColumnLayout { id: attributeForm; width: attributeScroll.availableWidth; spacing: 8
                            Label { text: "Примечание" }
                            ScrollView { Layout.fillWidth: true; Layout.preferredHeight: 76
                                TextArea { id: noteField; objectName: "noteField"; enabled: attributesPanel.scopeData.count>0 && !root.appState.busy
                                    placeholderText: attributesPanel.scopeData.mixed.indexOf("note")>=0 ? "Разные значения" : "Не задано"; wrapMode: Text.WordWrap
                                    onTextChanged: if(activeFocus && !attributesPanel.resetting)attributesPanel.noteEdited=true }
                            }
                            Repeater { id: attributeRepeater; model: root.customFieldsModel
                                delegate: AttributeInput { required property var modelData; Layout.fillWidth: true; field: modelData
                                    currentValue: attributesPanel.scopeData.values[modelData.key]
                                    mixed: attributesPanel.scopeData.mixed.indexOf(modelData.key)>=0; resetToken: attributesPanel.draftToken
                                    active: attributesPanel.scopeData.count>0 && !root.appState.busy }
                            }
                        }
                    }
                    Label {visible:root.workspaceMode && !!root.appState.selectionMeasurement;text:root.appState.selectionMeasurement||"";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#566273";font.pixelSize:11}
                    RowLayout {visible:root.workspaceMode&&!!root.appState.selection.object_id;Layout.fillWidth:true
                        GroupPicker {objectName:"objectGroupChoice";Layout.fillWidth:true;implicitHeight:34;model:root.groupChoices
                            currentIndex:model.findIndex(c=>c.id===root.appState.selection.class_id)
                            enabled:!root.appState.busy&&!root.appState.polygonsLocked
                            description:"Перенести выбранный полигон или выделенные полигоны в другую группу"
                            onActivated:backend.setObjectsGroup(currentValue)}
                        ActionButton {text:"+";description:"Создать группу полигонов";onClicked:root.openWorkspacePanel("newGroup")}
                    }
                    ActionButton { id: applyAttributesButton; text: "Применить к "+attributesPanel.scopeData.count+" объектам"; shortcutLabel: root.commandKey+"+Enter"; objectName: "applyAttributesButton"; Layout.fillWidth: true; highlighted: true
                        enabled: attributesPanel.scopeData.count>0 && !root.appState.busy
                        onClicked: backend.applyAttributeScope(attributesPanel.scopeSpec,attributesPanel.patch(),scopeOnlyEmpty.checked && attributesPanel.scopeData.count>1,attributesPanel.scopeData.epoch) }
                    Label { text: "Изменятся только отредактированные поля. Отмена — Ctrl/Cmd+Z."; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#687383"; font.pixelSize: 11 }
                }
            }

        }
        Loader {
            id: webMapHost; objectName: "webMapHost"
            Layout.fillWidth: true; Layout.fillHeight: true
            visible: workspaceTabs.currentIndex===1
            active: root.webMapOpened && root.appState.webMapAvailable
            source: active ? "WebMap.qml" : ""
            onLoaded: item.shortcutsAllowed=Qt.binding(function(){return !root.autosavePaused && !polygonDialog.visible && !root.appState.busy && !root.textInputFocused()})
        }
        Label {
            visible: workspaceTabs.currentIndex===1 && !root.appState.webMapAvailable
            Layout.fillWidth: true; Layout.fillHeight: true; padding: 36; wrapMode: Text.WordWrap
            text: "Для вкладки Яндекс Карт требуется обновление компонентов приложения. Оцифровка и подложки доступны в первой вкладке."
        }
        RowLayout { visible: root.appState.qualityBusy; Layout.fillWidth: true
            Label { text: root.appState.qualityStage+" · "+root.appState.qualityETA; Layout.fillWidth: true; elide: Text.ElideRight }
            ActionButton { text: "Остановить"; enabled: !root.appState.qualityCancelPending; onClicked: backend.cancelQuality() }
        }
        ProgressBar { Layout.fillWidth: true; Layout.preferredHeight: root.appState.busy ? 3 : 0; visible: root.appState.busy; indeterminate: true }
        Rectangle {
            Layout.fillWidth: true; height: 26; color: root.appState.error ? "#fbe4de" : "#ffffff"
            Label { anchors.left: parent.left; anchors.right: statusActions.left; anchors.top: parent.top; anchors.bottom: parent.bottom; anchors.margins: 12; verticalAlignment: Text.AlignVCenter; objectName:"mapStatus"; text:root.mapStatusText(); elide: Text.ElideRight; color: root.appState.error ? "#a43725" : "#566273"; font.pixelSize: 12 }
            RowLayout {
                id:statusActions;anchors.right:parent.right;anchors.rightMargin:12;anchors.verticalCenter:parent.verticalCenter;spacing:7
                Label {
                    visible:root.canAutoOpenUpdate
                    text:"Установщик откроется автоматически"
                    color:"#315887";font.pixelSize:11
                }
                ActionButton {
                    objectName:"installReadyUpdate"
                    visible:root.appState.updateState==="ready"||root.appState.updateState==="error"&&!!root.appState.updateVersion
                    enabled:!root.appState.busy&&!root.modalOpen
                    text:root.appState.updateState==="ready"?"Обновить до "+root.appState.updateVersion:"Обновление"
                    description:root.appState.updateState==="ready"?"Открыть установщик GeoTrace":(root.appState.updateMessage||"")
                    topPadding:0;bottomPadding:0;implicitHeight:22
                    onClicked:{
                        if(root.appState.updateState==="ready")root.request("installUpdate")
                        else root.openWorkspacePanel("updates")
                    }
                }
                ActionButton {
                    objectName:"deferReadyUpdate"
                    visible:root.canAutoOpenUpdate
                    text:"Позже";description:"Оставить загруженный установщик для ручного запуска"
                    topPadding:0;bottomPadding:0;implicitHeight:22
                    onClicked:backend.deferUpdate()
                }
                Label {
                    text:root.appState.rasterUrl ? root.appState.autosaveStatus : ""
                    color:root.appState.autosaveError ? "#a43725" : "#687383";font.pixelSize:11
                    ToolTip.visible:autosaveHover.hovered&&!!root.appState.autosaveError
                    ToolTip.delay:450
                    ToolTip.text:root.appState.autosaveError||""
                    HoverHandler {id:autosaveHover}
                }
            }
        }
    }
    Shortcut {sequences:["Ctrl+K","Meta+K"];enabled:root.workspaceMode && !root.appState.busy && !root.autosavePaused && !polygonDialog.visible;onActivated:root.openWorkspacePanel("search")}
    Connections {target:root.workspaceMode?backend:null
        function onUpdateInstallerOpened() {root.closingConfirmed=true;root.close()}
        function onWorkspacePanelRequested(name) {
            if(name==="review") {root.reviewOpen=true;backend.nextReviewSite()}
            else root.openWorkspacePanel(name)
        }
    }
    Loader {id:workspaceOverlay;anchors.fill:parent;active:root.workspaceMode
        sourceComponent:Component {WorkspacePanels {controller:backend;appRoot:root
            onLineColourRequested:function(identity){
                if(root.appState.qualityReady){paletteDialog.open();paletteDialog.linePicking=identity;paletteDialog.picking=true}
                else{root.lineColourPending=identity;backend.prepareQuality()}
            }
            onMapFrameRequested:{root.layoutFrameMode=true;root.viewing=false;viewport.forceActiveFocus()}
            onLineStyleColourRequested:function(identity,sourceOnly){root.lineSampleType=identity;root.lineSampleSourceOnly=sourceOnly;root.lineSampleOriginal=root.originalOnly;root.originalOnly=true;root.viewing=true;viewport.forceActiveFocus()}
        }}
    }
    Connections {target:backend;ignoreUnknownSignals:true
        function onDetailRefreshRequested(){detailTimer.start();basemapTimer.restart()}
        function onExternalFileRequested(url){root.pendingExternalFile=url;root.request("external")}
        function onHistoryRestored(){mapMouse.lineDragging=false;mapMouse.vertexDragging=false;mapMouse.frameDragging=false;mapMouse.clearEdge();editCanvas.requestPaint();lineDraftCanvas.requestPaint()}
    }
    MouseArea {parent:viewport;anchors.fill:parent;z:-1;enabled:root.workspaceMode&&!!root.appState.rasterUrl
        acceptedButtons:Qt.LeftButton|Qt.MiddleButton;cursorShape:pressed?Qt.ClosedHandCursor:Qt.OpenHandCursor
        onPressed:function(mouse){viewport.beginFreePan(mapToItem(viewport,mouse.x,mouse.y))}
        onPositionChanged:function(mouse){if(pressed)viewport.moveFreePan(mapToItem(viewport,mouse.x,mouse.y))}
        onWheel:function(wheel){viewport.handleWheel(wheel,mapToItem(viewport,wheel.x,wheel.y))}
    }
    Label {parent:viewport;anchors.top:parent.top;anchors.horizontalCenter:parent.horizontalCenter;anchors.topMargin:8;z:140;visible:root.lineSampleType>0
        text:"Пипетка · укажите цвет на исходной карте · Esc — отмена";color:"#263445";padding:10;background:Rectangle {color:"white";border.color:"#cbd4e1";radius:4}}
    TutorialGuide {
        id: tutorialGuide
        parent: viewport
        appState: root.appState
        property var mapPin: ({})
        readonly property bool running: !!root.appState.tutorialActive
        visible: root.workspaceMode && running && workspaceTabs.currentIndex===0 &&
                 !root.modalOpen && !polygonDialog.visible && !projectMenu.visible
        z: 145
        width: collapsed ? Math.min(256, parent.width-20) : Math.min(425, parent.width-20)
        x: root.appState.groupMatching ? parent.width-width-10 :
            Math.min(root.sidebarOpen ? toolsSidebar.width+10 : 10, parent.width-width-10)
        y: root.appState.groupMatching ? 10 : Math.max(10, parent.height-height-10)
        onRunningChanged: {
            mapPin = {}
            step = 0
            collapsed = false
        }
        onDismissed: {
            mapPin = {}
            backend.endTutorial()
            viewport.forceActiveFocus()
        }
        onStepChangedByUser: {
            mapPin = {}
            if (root.appState.groupMatching && lesson.command!=="groups") backend.endGroupMatching()
            viewport.forceActiveFocus()
        }
        onFocusRequested: place => {
            mapPin = backend.focusTutorialPlace(place)
            viewport.forceActiveFocus()
        }
        onActionRequested: action => {
            viewport.forceActiveFocus()
            if (action==="sources") backend.addTutorialSheets()
            else if (action==="area") backend.addTutorialArea()
            else if (action==="accept") backend.acceptAuto()
            else if (action==="lines") root.switchObjectTools(true)
            else if (action==="select" || action==="boundary" || action==="polygon") {
                if (root.appState.lineMode) root.switchObjectTools(false)
                root.chooseTool(action==="boundary" ? 5 : action==="polygon" ? 3 : 0, false)
            } else if (action==="check") backend.checkSeams()
            else if (action==="export") saveDialog.open()
            else root.openWorkspacePanel(action)
        }
    }
    Rectangle {
        objectName: "tutorialMapPin"
        parent: rasterCanvas
        z: 200
        width: 22; height: 22; radius: 11
        visible: tutorialGuide.visible && !tutorialGuide.collapsed && tutorialGuide.mapPin.x!==undefined
        x: (tutorialGuide.mapPin.x || 0)*viewport.zoom-width/2
        y: (tutorialGuide.mapPin.y || 0)*viewport.zoom-height/2
        color: "#332679d1"
        border.color: "#1d5eaa"
        border.width: 2
        Rectangle { anchors.centerIn: parent; width: 5; height: 5; radius: 3; color: "#ffffff" }
    }
    Rectangle {
        id:welcomeScreen;objectName:"welcomeScreen";parent:viewport;anchors.fill:parent;color:"#f3f5f8";clip:true;z:80
        visible:root.workspaceMode&&!root.appState.rasterUrl&&workspaceTabs.currentIndex===0
        readonly property bool movingContours:visible&&root.visible&&root.visibility!==Window.Minimized
        Repeater {
            model: welcomeScreen.visible ? 2 : 0
            delegate:Image {
                required property int index
                objectName:"welcomeContours_"+index
                x:-parent.width*.10;y:-parent.height*.16
                width:parent.width*1.22;height:parent.height*1.34;fillMode:Image.PreserveAspectCrop
                source:"icons/welcome-contours.svg";sourceSize.width:800;sourceSize.height:620
                asynchronous:true;opacity:index===0?.96:.44
                mirror:index===1
                transform:Translate {
                    id:contourOffset
                    SequentialAnimation on x {
                        running:welcomeScreen.movingContours;loops:Animation.Infinite
                        NumberAnimation {from:index===0?-58:40;to:index===0?58:-40;duration:index===0?6200:8800;easing.type:Easing.InOutSine}
                        NumberAnimation {from:index===0?58:-40;to:index===0?-58:40;duration:index===0?6200:8800;easing.type:Easing.InOutSine}
                    }
                }
            }
        }
        Rectangle {
            anchors.centerIn:parent;width:welcomeActions.width+40;height:welcomeActions.height+38
            radius:12;color:"#d9f7f9fc";border.color:"#e2e8f0"
        }
        ColumnLayout {id:welcomeActions;anchors.centerIn:parent;width:Math.min(510,parent.width-60);spacing:14
            Label {text:"GeoTrace";font.pixelSize:30;font.bold:true;color:"#252f3d"}
            Label {text:"Проект участка";font.pixelSize:17;color:"#566273"}
            Label {text:"Добавьте контур KML и листы карты. Подготовка цветов выполняется отдельно для каждого полного листа.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383"}
            RowLayout {
                ActionButton {text:"Добавить KML…";enabled:!root.appState.busy;onClicked:root.openWorkspacePanel("kml")}
                ActionButton {text:"Добавить листы…";enabled:!root.appState.busy;highlighted:true;onClicked:root.openWorkspacePanel("add")}
                ActionButton {text:"Открыть проект…";enabled:!root.appState.busy;onClicked:root.request("open")}
            }
            ActionButton {
                text:"Обучение";objectName:"startTutorialButton"
                Layout.alignment:Qt.AlignRight
                visible:!root.appState.tutorialActive
                enabled:!root.appState.busy&&!root.appState.areaName
                description:"Пройти оцифровку и правку на двух учебных листах"
                onClicked:backend.startTutorial()
            }
            Label {text:root.appState.areaName||"";visible:!!text;color:"#356ac3";Layout.fillWidth:true;elide:Text.ElideRight}
            Label {text:"Последние проекты";visible:(root.appState.recentProjects||[]).length>0;font.bold:true;topPadding:12}
            Repeater {model:root.appState.recentProjects||[]
                delegate:ActionButton {required property string modelData;text:decodeURIComponent(modelData.split("/").pop());Layout.fillWidth:true;enabled:!root.appState.busy;description:modelData;onClicked:backend.openRecent(modelData)}}
        }
    }

}
