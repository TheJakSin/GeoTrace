import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Window

Item {
    id: panels
    required property var controller
    required property var appRoot
    property var state: controller.state
    property var mappingDraft: []
    property int editingType: 0
    signal lineColourRequested(int identity)
    signal lineStyleColourRequested(int identity,bool sourceOnly)
    signal mapFrameRequested()
    property var actions: [
        {name:"Добавить листы карты", panel:"add"}, {name:"Добавить участок KML", panel:"kml"},
        {name:"Листы проекта", panel:"sheets"}, {name:"Сопоставить группы разных листов", panel:"groups"},
        {name:"Группы полигонов", panel:"classes"}, {name:"Сглаживание границ",panel:"smooth"}, {name:"Проверка обновлений",panel:"updates"}, {name:"Линии и разломы", panel:"lines"},
        {name:"Проверить стыки и покрытие", panel:"seams"}, {name:"Сводка участка", panel:"summary"},
        {name:"Макет и экспорт карты", panel:"layout"}, {name:"Контрольные сохранения", panel:"checkpoints"},
        {name:"О программе", panel:"about"}
    ]
    function openPanel(name) {
        if (name==="add") addDialog.open()
        else if(name==="kml") kmlDialog.open()
        else if(name==="sheets") sheetsDialog.open()
        else if(name==="groups") groupsDialog.open()
        else if(name==="classes") classManager.open()
        else if(name==="newGroup") {classManager.open();classManager.newGroup()}
        else if(name==="smooth") smoothPanel.open()
        else if(name==="updates") updateDialog.open()
        else if(name==="lines") {controller.endGroupMatching();linesDialog.open()}
        else if(name==="lineFields") lineFieldsDialog.open()
        else if(name==="lineAttributes") {if(!panels.state.lineMode)controller.setLineMode(true);appRoot.polygonInspector=false;appRoot.attributesPinned=true}
        else if(name==="summary") summaryDialog.open()
        else if(name==="about") aboutDialog.open()
        else if(name==="search") commandDialog.open()
        else if(name==="seams") controller.checkSeams()
        else if(name==="checkpoints") {controller.refreshCheckpoints();checkpointDialog.open()}
        else if(name==="layout") {layoutWindow.draft=controller.defaultLayout();layoutWindow.show()}
    }
    function editGroup(identity){if(identity>0){stylesDialog.identity=identity;stylesDialog.open()}}
    readonly property bool modalOpen: sheetsDialog.visible || digitisingConfirm.visible || batchPaletteDialog.visible || stylesDialog.visible ||
        lineFieldDialog.visible || lineFieldsDialog.visible || summaryDialog.visible || aboutDialog.visible || commandDialog.visible ||
        updateDialog.visible || checkpointDialog.visible || addDialog.visible || kmlDialog.visible || portableDialog.visible
    onModalOpenChanged: controller.pauseAutosave(modalOpen || appRoot.autosavePaused)
    component Input: TextField {
        id:field;implicitHeight:32;leftPadding:9;rightPadding:9;font.pixelSize:13;selectByMouse:true
        color:enabled?"#263445":"#87919e";placeholderTextColor:"#697586";selectionColor:"#356ac3";selectedTextColor:"#ffffff"
        background:Rectangle {color:"white";radius:3;border.color:field.activeFocus?"#356ac3":"#d3d9e2"}
    }
    component Choice: ComboBox {
        id:choice;implicitHeight:32;leftPadding:9;rightPadding:25;font.pixelSize:13
        contentItem:Label {text:choice.displayText;verticalAlignment:Text.AlignVCenter;elide:Text.ElideRight;color:choice.enabled?"#303944":"#939ba6"}
        indicator:Label {x:choice.width-20;y:(choice.height-height)/2;text:"▾";color:"#687383"}
        background:Rectangle {color:choice.enabled?"white":"#f0f2f5";radius:3;border.color:choice.activeFocus?"#356ac3":"#d3d9e2"}
    }
    component Counter: SpinBox {
        id:counter;property int factor:1
        palette.text:"#263445";palette.windowText:"#263445";palette.base:"white";palette.button:"#f0f2f5";palette.buttonText:"#303944";implicitHeight:34;font.pixelSize:13
        validator:DoubleValidator {bottom:counter.from/counter.factor;top:counter.to/counter.factor;decimals:counter.factor===1?0:1;notation:DoubleValidator.StandardNotation;locale:counter.locale.name}
        textFromValue:function(value,locale){return Number(value/counter.factor).toLocaleString(locale,"f",counter.factor===1?0:1)}
        valueFromText:function(text,locale){return Math.round(Number.fromLocaleString(locale,text)*counter.factor)}
    }
    component Action: Button {
        id: button
        implicitHeight: 31; leftPadding: 10; rightPadding: 10; topInset: 0; bottomInset: 0
        hoverEnabled: true
        background: Rectangle {radius:3;color:!button.enabled?"#eef0f3":button.highlighted?"#356ac3":button.hovered?"#e2e8f1":"#f0f2f5"}
        contentItem: Label {text:button.text;font:button.font;color:!button.enabled?"#939ba6":button.highlighted?"white":"#303944";horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter;elide:Text.ElideRight}
    }
    component SurfaceDialog: Dialog {
        id:surface
        modal:true; focus:true; anchors.centerIn:parent
        palette:appRoot.palette
        width:Math.min(900,appRoot.width-60); height:Math.min(650,appRoot.height-70)
        closePolicy:Popup.CloseOnEscape
        background:Rectangle {color:"white";border.color:"#dce0e6";radius:4}
        standardButtons:Dialog.NoButton
        header:Label {text:surface.title;padding:16;bottomPadding:12;font.pixelSize:17;font.bold:true;color:"#252f3d";elide:Text.ElideRight}
        footer:Item {implicitHeight:50;Action {anchors.right:parent.right;anchors.rightMargin:14;anchors.verticalCenter:parent.verticalCenter;text:"Закрыть";onClicked:surface.close()}}
    }
    FileDialog {id:addDialog;title:"Добавить листы карты";fileMode:FileDialog.OpenFiles;nameFilters:["Геопривязанные карты (*.tif *.tiff)"];onAccepted:controller.addSheets(selectedFiles)}
    FileDialog {id:kmlDialog;title:"Добавить лицензионный участок";nameFilters:["Контуры KML (*.kml)"];onAccepted:controller.loadArea(selectedFile)}
    FileDialog {id:portableDialog;title:"Сохранить переносимый проект с исходниками";fileMode:FileDialog.SaveFile;nameFilters:["Проект GeoTrace (*.geotrace)"];defaultSuffix:"geotrace";onAccepted:controller.savePortable(selectedFile)}
    function savePortable() {portableDialog.open()}
    function closeWindows(){layoutWindow.close()}
    ColorDialog {id:styleColorPicker;property var targetField:null;title:"Цвет оформления";onAccepted:{if(targetField)targetField.text=selectedColor.toString()}}
    function chooseColor(field){styleColorPicker.targetField=field;styleColorPicker.selectedColor=field.text;styleColorPicker.open()}

    SurfaceDialog {
        id:sheetsDialog;objectName:"workspaceSheetsDialog";title:"Листы проекта";height:Math.min(appRoot.height-70,435+Math.min(4,(panels.state.sheets||[]).length)*66)
        onOpened: batchScope.currentIndex=panels.state.batchScope==="full"?1:0
        readonly property var digitisingModes: [
            {mode:"auto", title:"Автоматически", action:"Начать обработку",
             detail:"Подбор палитр, оцифровка и применение результата выполняются автоматически."},
            {mode:"review", title:"С проверкой палитр", action:"Подготовить палитры",
             detail:"Программа предложит палитры. Их можно поправить и подтвердить перед расчётом."},
            {mode:"manual", title:"Ручная подготовка палитр", action:"Открыть список палитр",
             detail:"Подготовьте палитры нужных листов по очереди и запустите расчёт вручную."}
        ]
        contentItem:ColumnLayout {
            spacing:12
            RowLayout {
                Action {text:"Добавить листы…";enabled:!panels.state.busy;onClicked:addDialog.open()}
                Action {text:"Участок KML…";enabled:!panels.state.busy;onClicked:kmlDialog.open()}
                Item {Layout.fillWidth:true}
                Label {text:(panels.state.sheetCountLabel||"0 листов")+" · EPSG:3857";color:"#687383"}
            }
            Label {text:"В перекрытии приоритет у последнего листа.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383"}
            CheckBox {objectName:"smoothScanSeams";text:"Сглаживать узкие стыки сканов";checked:panels.state.smoothScanSeams!==false;enabled:!panels.state.busy&&(panels.state.sheets||[]).length>1;onClicked:controller.setSmoothScanSeams(checked)
                ToolTip.visible:hovered;ToolTip.delay:650;ToolTip.text:"Только отображение крайнего ряда пикселей. Координаты и полигоны не меняются."}
            ListView {
                Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:5;model:panels.state.sheets||[]
                ScrollBar.vertical:ScrollBar {}
                delegate:Rectangle {
                    required property var modelData
                    width:ListView.view.width;height:76;color:modelData.id===panels.state.activeSheet?"#edf3fc":"#f7f8fa";radius:3
                    RowLayout {anchors.fill:parent;anchors.margins:9;spacing:10
                        CheckBox {checked:modelData.visible;enabled:!panels.state.busy;onClicked:controller.setSheetVisible(modelData.id,checked);ToolTip.visible:hovered;ToolTip.text:"Видимость исходного листа"}
                        ColumnLayout {Layout.fillWidth:true;spacing:3
                            Label {text:modelData.name;font.bold:true;Layout.fillWidth:true;elide:Text.ElideRight}
                            Label {text:modelData.processed?modelData.polygons+" полигонов":"Оцифровка ещё не выполнена";color:"#687383";font.pixelSize:11}
                        }
                        Action {text:modelData.id===panels.state.activeSheet?"Активный":"Выбрать";enabled:!panels.state.busy;onClicked:controller.activateSheet(modelData.id)}
                        Action {text:"↑";enabled:!panels.state.busy;onClicked:controller.moveSheet(modelData.id,1)}
                        Action {text:"↓";enabled:!panels.state.busy;onClicked:controller.moveSheet(modelData.id,-1)}
                        Action {text:"Убрать";enabled:!panels.state.busy&&(panels.state.sheets||[]).length>1;onClicked:controller.removeSheet(modelData.id)}
                    }
                }
            }
            RowLayout {
                Layout.fillWidth:true
                Label {text:"Область обработки"}
                Choice {id:batchScope;objectName:"digitisingScope";model:["Выбранная обрезка","Полные листы"]}
                Label {text:panels.state.areaName||"Участок KML не выбран";Layout.fillWidth:true;elide:Text.ElideRight;color:"#687383"}
                Action {text:"Сопоставить группы…";enabled:(panels.state.classMappings||[]).length>0&&!panels.state.busy;onClicked:{sheetsDialog.close();groupsDialog.open()}}
            }
            Label {text:"Способ обработки";font.bold:true}
            RowLayout {
                Layout.fillWidth:true;spacing:8
                Repeater {
                    model:sheetsDialog.digitisingModes
                    delegate:Rectangle {
                        required property var modelData
                        Layout.fillWidth:true;Layout.preferredWidth:1
                        implicitHeight:cardContents.implicitHeight+16
                        color:"#f7f8fa";border.color:"#e1e6ed";radius:4
                        ColumnLayout {
                            id:cardContents;anchors.top:parent.top;anchors.left:parent.left;anchors.right:parent.right;anchors.margins:8;spacing:6
                            Action {objectName:"digitisingMode_"+modelData.mode;text:modelData.title;Layout.fillWidth:true
                                enabled:sheetsDialog.readyToDigitise;onClicked:sheetsDialog.confirmBatch(modelData)}
                            Label {text:modelData.detail;Layout.fillWidth:true;Layout.minimumHeight:44;wrapMode:Text.WordWrap;color:"#566273";font.pixelSize:12}
                        }
                    }
                }
            }
        }
        readonly property bool readyToDigitise: !!panels.state.activeSheet&&!panels.state.busy&&(batchScope.currentIndex===1||!!panels.state.areaName)
        function confirmBatch(mode) {
            if(!readyToDigitise)return
            digitisingConfirm.mode=mode
            digitisingConfirm.scope=batchScope.currentIndex===1?"full":"clip"
            digitisingConfirm.areaLabel=digitisingConfirm.scope==="full"?"Полные листы":"Выбранная обрезка · "+panels.state.areaName
            digitisingConfirm.open()
        }
    }
    SurfaceDialog {
        id:digitisingConfirm;objectName:"digitisingConfirmation";title:"Подтверждение обработки"
        width:Math.min(470,appRoot.width-50);height:236
        property var mode: ({})
        property string scope:""
        property string areaLabel:""
        contentItem:ColumnLayout {
            spacing:10
            Label {text:digitisingConfirm.mode.title||"";font.bold:true;font.pixelSize:15;Layout.fillWidth:true}
            Label {text:"Область обработки · "+digitisingConfirm.areaLabel;Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#566273"}
            Label {text:digitisingConfirm.mode.detail||"";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#566273"}
            Item {Layout.fillHeight:true}
        }
        footer:Item {
            implicitHeight:50
            RowLayout {
                anchors.right:parent.right;anchors.rightMargin:14;anchors.verticalCenter:parent.verticalCenter;spacing:8
                Action {objectName:"cancelDigitising";text:"Отмена";onClicked:digitisingConfirm.close()}
                Action {objectName:"acceptDigitising";text:digitisingConfirm.mode.action||"Продолжить";highlighted:true
                    enabled:!!digitisingConfirm.mode.mode&&!panels.state.busy
                    onClicked:{
                        var mode=digitisingConfirm.mode.mode,scope=digitisingConfirm.scope
                        digitisingConfirm.close()
                        sheetsDialog.close()
                        controller.startDigitising(mode,scope)
                    }}
            }
        }
    }
    Connections {target:controller;function onBatchPalettesPrepared(){batchPaletteDialog.open()}}
    SurfaceDialog {
        id:batchPaletteDialog; objectName:"batchPaletteDialog"; title:"Палитры листов"
        width:Math.min(670,appRoot.width-50);height:Math.min(510,appRoot.height-70)
        contentItem:ColumnLayout {
            Label {Layout.fillWidth:true;wrapMode:Text.WordWrap
                text:panels.state.batchMode==="review"?"Откройте палитры, которые нужно поправить, или подтвердите все сразу.":"Подготовьте и сохраните палитры нужных листов. Следующий шаг запускается вручную."}
            ListView {
                Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:5;model:panels.state.batchPalettes||[]
                ScrollBar.vertical:ScrollBar {}
                delegate:Rectangle {
                    required property var modelData
                    width:ListView.view.width;height:46;radius:4;color:"#f5f7fa"
                    RowLayout {anchors.fill:parent;anchors.margins:6
                        Label {Layout.fillWidth:true;text:modelData.name;elide:Text.ElideRight}
                        Repeater {model:modelData.swatches;Rectangle {required property string modelData;width:12;height:12;radius:2;color:modelData||"#ddd"}}
                        Label {text:modelData.confirmed?"Готово":modelData.prepared?"К проверке":"Не подготовлена";color:"#687383"}
                        Action {text:modelData.prepared?"Открыть":"Подготовить";enabled:!panels.state.busy
                            onClicked:{controller.openBatchPalette(modelData.id);if(!panels.state.error)batchPaletteDialog.close()}}
                    }
                }
            }
            Action {objectName:"confirmBatchPalettes";text:panels.state.batchMode==="review"?"Подтвердить все и запустить":"Запустить обработку"
                highlighted:true;enabled:!panels.state.busy&&(panels.state.batchPalettes||[]).some(row=>panels.state.batchMode==="review"?row.prepared:row.confirmed)
                onClicked:{batchPaletteDialog.close();controller.confirmBatch()}}
        }
    }
    Rectangle {
        id:groupsDialog;objectName:"workspaceGroupsDialog";parent:appRoot.mapViewport
        anchors.bottom:parent.bottom;anchors.horizontalCenter:parent.horizontalCenter;anchors.bottomMargin:10;z:135
        width:Math.min(830,parent.width-30);height:matchingContent.implicitHeight+20
        color:"white";border.color:"#cbd4e1";radius:5;visible:panels.state.groupMatching===true
        property var anchor:panels.state.matchingA||({})
        property var sources:panels.state.matchingSources||[]
        function open(){appRoot.chooseView();controller.startMatching()}
        function close(){controller.endGroupMatching()}
        function label(row) {
            var name=row.className||"Группа "+row.group
            return name.startsWith(row.sheetName+" · ")?name:row.sheetName+" · "+name
        }
        MouseArea {anchors.fill:parent;acceptedButtons:Qt.AllButtons;onWheel:function(wheel){wheel.accepted=true}}
        ColumnLayout {id:matchingContent;anchors.fill:parent;anchors.margins:10;spacing:7
            RowLayout {Layout.fillWidth:true
                Label {text:"Группы листов";font.bold:true}
                Label {text:groupsDialog.anchor.group?"Отметьте группы на других листах":"Щёлкните основную группу на карте";Layout.fillWidth:true;elide:Text.ElideRight;color:"#687383"}
                CheckBox {text:"Подсветка";checked:appRoot.matchingHighlight;onClicked:appRoot.matchingHighlight=checked}
                Action {text:"Сбросить выбор";enabled:!panels.state.busy&&!!groupsDialog.anchor.group;onClicked:controller.resetMatching()}
                Action {text:"×";onClicked:groupsDialog.close()}
            }
            RowLayout {Layout.fillWidth:true
                Rectangle {width:16;height:16;radius:2;color:groupsDialog.anchor.color||"#edf3fc"}
                Label {Layout.fillWidth:true;elide:Text.ElideRight
                    text:groupsDialog.anchor.group?"Основная: "+groupsDialog.label(groupsDialog.anchor):"Основная группа не выбрана"}
                Choice {Layout.preferredWidth:180;model:[{id:"",name:"Лист под курсором"}].concat((panels.state.sheets||[]).filter(s=>s.processed));textRole:"name";valueRole:"id"
                    currentIndex:Math.max(0,model.findIndex(row=>row.id===panels.state.matchingSheet));onActivated:controller.useMatchingSheet(currentValue)}
            }
            ListView {
                Layout.fillWidth:true;Layout.preferredHeight:Math.min(120,groupsDialog.sources.length*30)
                visible:groupsDialog.sources.length>0;clip:true;model:groupsDialog.sources
                ScrollBar.vertical:ScrollBar {}
                delegate:RowLayout {required property var modelData;width:ListView.view.width;height:30
                    Rectangle {width:14;height:14;radius:2;color:modelData.color}
                    Label {Layout.fillWidth:true;elide:Text.ElideRight;text:groupsDialog.label(modelData)}
                    Action {text:"×";enabled:!panels.state.busy;onClicked:controller.toggleMatchingSource(modelData.sheet,modelData.group)}
                }
            }
            RowLayout {Layout.fillWidth:true
                Action {text:"Проверить стыки";enabled:!panels.state.busy;onClicked:{groupsDialog.close();controller.checkSeams()}}
                Item {Layout.fillWidth:true}
                Action {objectName:"applyMatchingSources";text:"Привязать · "+groupsDialog.sources.length;highlighted:true
                    enabled:groupsDialog.sources.length>0&&!panels.state.busy;onClicked:controller.applyMatchingSources()}
            }
        }
    }
    SurfaceDialog {
        id:classManager;objectName:"workspaceClassManager";title:"Группы полигонов"
        parent:appRoot.mapViewport;anchors.centerIn:null;x:Math.max(0,parent.width-width-8);y:8
        modal:false;dim:false;width:390;height:Math.min(parent.height-16,680)
        property int selectedId:0
        property bool creating:false
        property int seenEpoch:-1
        readonly property var current:(panels.state.projectClasses||[]).find(function(c){return c.id===classManager.selectedId})||({})
        function choose(identity){var rows=panels.state.projectClasses||[];selectedId=rows.some(function(c){return c.id===identity})?identity:((rows[0]||{}).id||0);creating=false;classTitle.text=current.name||"";classFill.text=(current.style||{}).fill||"#80b5d2"}
        function newGroup(){seenEpoch=panels.state.polygonEpoch;selectedId=0;creating=true;classTitle.text="";classFill.text="#80b5d2";classTitle.forceActiveFocus()}
        onAboutToShow:{seenEpoch=panels.state.polygonEpoch;choose(panels.state.groupFocusId||(panels.state.selection||{}).class_id||((panels.state.projectClasses||[])[0]||{}).id||0)}
        contentItem:ColumnLayout {spacing:8
            RowLayout {Layout.fillWidth:true
                Label {text:"Группы проекта";font.bold:true;Layout.fillWidth:true}
                Action {text:"+ Новая";objectName:"newProjectGroup";enabled:!panels.state.busy;onClicked:classManager.newGroup()}
            }
            ListView {Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumHeight:130;clip:true;spacing:4;model:panels.state.projectClasses||[];ScrollBar.vertical:ScrollBar {}
                delegate:Rectangle {required property var modelData;width:ListView.view.width;height:42;radius:3;color:classManager.selectedId===modelData.id?"#edf3fc":"#f5f7fa"
                    RowLayout {anchors.fill:parent;anchors.margins:5;spacing:7
                        CheckBox {checked:(panels.state.hiddenClassIds||[]).indexOf(modelData.id)<0;enabled:!panels.state.busy;onClicked:controller.setGroupVisible(modelData.id,checked);ToolTip.visible:hovered;ToolTip.text:"Видимость группы"}
                        Rectangle {objectName:"groupStyleSwatch"+modelData.id;width:20;height:20;radius:3;color:modelData.style.fill;MouseArea {anchors.fill:parent;onClicked:panels.editGroup(modelData.id)}}
                        Label {Layout.fillWidth:true;elide:Text.ElideRight;text:modelData.id+" · "+modelData.name}
                        Label {text:((panels.state.summary||{}).classes||[]).filter(function(c){return c.id===modelData.id}).map(function(c){return c.count}).join("");color:"#687383"}
                    }
                    TapHandler {onTapped:classManager.choose(modelData.id)}
                }
            }
            Label {text:classManager.creating?"Новая группа":"Группа "+classManager.selectedId;font.bold:true}
            Input {id:classTitle;objectName:"projectGroupName";Layout.fillWidth:true;maximumLength:200;placeholderText:"Название группы";enabled:!panels.state.busy}
            RowLayout {Layout.fillWidth:true
                Rectangle {width:28;height:28;color:classFill.acceptableInput?classFill.text:"#ffffff";border.color:"#cbd4e1";radius:3;MouseArea {anchors.fill:parent;onClicked:{if(classManager.creating)panels.chooseColor(classFill);else panels.editGroup(classManager.selectedId)}}}
                Input {id:classFill;objectName:"projectGroupColor";visible:classManager.creating;Layout.fillWidth:true;placeholderText:"#RRGGBB";validator:RegularExpressionValidator {regularExpression:/#[0-9a-fA-F]{6}/}}
                Action {text:classManager.creating?"Цвет…":"Оформление…";Layout.fillWidth:!classManager.creating;onClicked:{if(classManager.creating)panels.chooseColor(classFill);else panels.editGroup(classManager.selectedId)}}
            }
            RowLayout {Layout.fillWidth:true
                Action {text:classManager.creating?"Создать группу":"Сохранить";objectName:"saveProjectGroup";highlighted:true;enabled:!panels.state.busy&&!!classTitle.text.trim()&&classFill.acceptableInput
                    onClicked:{if(classManager.creating)controller.createGroup(classTitle.text,classFill.text);else{var style=Object.assign({},classManager.current.style);style.fill=classFill.text;controller.styleClass(classManager.selectedId,classTitle.text,JSON.stringify(style))}}}
            }
            Action {Layout.fillWidth:true;text:"Назначить выбранным полигонам";enabled:!classManager.creating&&classManager.selectedId>0&&!!(panels.state.selection||{}).object_id&&!panels.state.busy&&!panels.state.polygonsLocked;onClicked:controller.setObjectsGroup(classManager.selectedId)}
            Rectangle {Layout.fillWidth:true;height:1;color:"#dce0e6"}
            Label {text:"Удаление группы";font.bold:true}
            Choice {id:deleteClassTarget;objectName:"deleteClassTarget";visible:((panels.state.summary||{}).classes||[]).some(function(c){return c.id===classManager.selectedId&&c.count>0});Layout.fillWidth:true;model:[{id:0,name:"Перенести объекты в…"}].concat((panels.state.projectClasses||[]).filter(function(c){return c.id!==classManager.selectedId}));textRole:"name";valueRole:"id"}
            Action {Layout.fillWidth:true;text:"Удалить группу";objectName:"deleteProjectGroup";enabled:!classManager.creating&&classManager.selectedId>0&&!panels.state.busy&&!panels.state.polygonsLocked;onClicked:controller.deleteGroup(classManager.selectedId,deleteClassTarget.currentValue||0)}
            Label {text:"При удалении занятой группы выберите назначение: геометрия и атрибуты полигонов сохранятся. Действия можно отменить.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383";font.pixelSize:11}
        }
        Connections {target:controller;function onChanged(){if(classManager.visible&&!panels.state.busy&&classManager.seenEpoch!==panels.state.polygonEpoch){classManager.seenEpoch=panels.state.polygonEpoch;classManager.choose(panels.state.groupFocusId||classManager.selectedId)}}}
    }
    SurfaceDialog {
        id:smoothPanel;objectName:"workspaceSmoothing";title:"Сглаживание границ"
        parent:appRoot.mapViewport;anchors.centerIn:null;x:Math.max(0,parent.width-width-8);y:8
        modal:false;dim:false;width:365;height:Math.min(parent.height-16,smoothScope.currentValue==="group"?500:468)
        property bool dirtyPreview:true
        onOpened:{if(!controller.beginSmoothing()){close();return}appRoot.viewing=true;appRoot.originalOnly=false;if(panels.state.lineMode)controller.setLineMode(false);dirtyPreview=true;smoothScope.currentIndex=((panels.state.editSelected||[]).length||(panels.state.selection||{}).object_id)?0:2;smoothGroup.currentIndex=Math.max(0,((panels.state.selection||{}).class_id||1)-1)}
        onClosed:controller.cancelSmoothing()
        function preview(){dirtyPreview=false;controller.previewSmoothing(smoothScope.currentValue,smoothGroup.currentValue||0,smoothMode.currentValue,smoothStrength.value)}
        contentItem:ColumnLayout {spacing:8
            Label {font.pixelSize:12;text:"Общие границы меняются согласованно. Контур участка и узлы соединений закреплены.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383"}
            Choice {id:smoothScope;Layout.fillWidth:true;model:[{key:"selected",name:"Выбранные полигоны"},{key:"group",name:"Одна группа"},{key:"all",name:"Весь результат"}];textRole:"name";valueRole:"key";enabled:!panels.state.busy;onActivated:smoothPanel.dirtyPreview=true}
            Choice {id:smoothGroup;visible:smoothScope.currentValue==="group";Layout.fillWidth:true;model:panels.state.projectClasses||[];textRole:"name";valueRole:"id";enabled:!panels.state.busy;onActivated:smoothPanel.dirtyPreview=true}
            Choice {id:smoothMode;objectName:"smoothingMode";Layout.fillWidth:true;model:[{key:"gentle",name:"Бережное"},{key:"smooth",name:"Плавное"},{key:"simplify",name:"Упрощение"}];textRole:"name";valueRole:"key";currentIndex:1;enabled:!panels.state.busy;onActivated:smoothPanel.dirtyPreview=true}
            RowLayout {Layout.fillWidth:true
                Label {text:"Сила"}
                Slider {id:smoothStrength;objectName:"smoothingStrength";Layout.fillWidth:true;from:0;to:100;stepSize:1;value:65;enabled:!panels.state.busy;onMoved:smoothPanel.dirtyPreview=true}
                Label {text:Math.round(smoothStrength.value)+"%";Layout.preferredWidth:38}
            }
            Action {text:"Предпросмотр";objectName:"previewSmoothingButton";Layout.fillWidth:true;highlighted:true;enabled:!panels.state.busy&&panels.state.count>0;onClicked:smoothPanel.preview()}
            CheckBox {objectName:"smoothingComparison";text:"Показывать сглаженный контур";checked:panels.state.geometryPreviewVisible!==false;enabled:panels.state.geometryReady;onClicked:controller.showSmoothPreview(checked)}
            Label {text:smoothPanel.dirtyPreview&&panels.state.geometryReady?"Настройки изменены. Обновите предпросмотр.":panels.state.smoothInfo||"Приблизьте общую границу и переключайте исходный и сглаженный контуры для сравнения.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#566273";font.pixelSize:12}
            Item {Layout.fillHeight:true}
            Action {text:"Применить";objectName:"applySmoothingButton";Layout.fillWidth:true;highlighted:true;enabled:panels.state.geometryReady&&!panels.state.busy&&!smoothPanel.dirtyPreview;onClicked:{controller.acceptGeometry();smoothPanel.close()}}
        }
    }
    SurfaceDialog {
        id:stylesDialog;objectName:"workspaceStylesDialog";title:"Оформление · "+(current.name||"группа");width:480;height:460
        property int identity:0
        property var current:({})
        function choose() {current=(panels.state.projectClasses||[]).find(function(c){return c.id===stylesDialog.identity})||({})}
        onOpened:choose()
        footer:Item {implicitHeight:54
            RowLayout {anchors.fill:parent;anchors.leftMargin:12;anchors.rightMargin:12
            Action {objectName:"applyGroupStyle";text:"Применить оформление";highlighted:true;enabled:!panels.state.busy&&!!stylesDialog.current.id
                onClicked:{controller.styleClass(stylesDialog.current.id,className.text,JSON.stringify({fill:fillColor.text,outline:edgeColor.text,width:edgeWidth.value/10,opacity:fillOpacity.value,label:classLabel.currentValue||""}));stylesDialog.close()}}
                Item {Layout.fillWidth:true}
                Action {text:"Отмена";onClicked:stylesDialog.close()}
            }
        }
        contentItem:ColumnLayout {
            spacing:12
            Label {text:"Группа "+stylesDialog.identity;font.bold:true;color:"#687383"}
            Input {id:className;maximumLength:200;Layout.fillWidth:true;text:stylesDialog.current.name||"";placeholderText:"Название класса"}
            GridLayout {columns:3;columnSpacing:12;rowSpacing:10
                Label {text:"Заливка"} Rectangle {width:28;height:28;color:fillColor.text.match(/^#[0-9a-f]{6}$/i)?fillColor.text:"transparent";border.color:"#aeb8c5";MouseArea {anchors.fill:parent;onClicked:panels.chooseColor(fillColor)}}
                Input {id:fillColor;objectName:"groupStyleFill";Layout.fillWidth:true;text:stylesDialog.current.style?stylesDialog.current.style.fill:"#80b5d2";placeholderText:"#RRGGBB"}
                Label {text:"Граница"} Rectangle {width:28;height:28;color:edgeColor.text.match(/^#[0-9a-f]{6}$/i)?edgeColor.text:"transparent";border.color:"#aeb8c5";MouseArea {anchors.fill:parent;onClicked:panels.chooseColor(edgeColor)}}
                Input {id:edgeColor;Layout.fillWidth:true;text:stylesDialog.current.style?stylesDialog.current.style.outline:"#334b5f"}
                Label {text:"Толщина"} Counter {id:edgeWidth;factor:10;from:1;to:100;value:stylesDialog.current.style?Math.round(stylesDialog.current.style.width*10):10;editable:true;stepSize:1}
                Label {text:"px";color:"#687383"}
                Label {text:"Непрозрачность"} Slider {id:fillOpacity;from:0;to:1;value:stylesDialog.current.style?stylesDialog.current.style.opacity:.5;Layout.fillWidth:true}
                Label {text:Math.round(fillOpacity.value*100)+"%"}
            }
            Label {text:"Цвет оформления независим от цвета распознавания исходного листа.";wrapMode:Text.WordWrap;Layout.fillWidth:true;color:"#687383"}
            Choice {id:classLabel;Layout.fillWidth:true;model:[{key:"",label:"Без подписей"},{key:"class_name",label:"Название класса"},{key:"object_id",label:"Номер объекта"}].concat((panels.state.fields||[]).map(function(f){return {key:f.key,label:f.label}}));textRole:"label";valueRole:"key"
                currentIndex:Math.max(0,model.findIndex(function(f){return f.key===((stylesDialog.current.style||{}).label||"")}))}
            Item {Layout.fillHeight:true}

        }
    }
    SurfaceDialog {
        id:linesDialog;objectName:"workspaceLinesDialog";title:"Типы и оформление линий"
        parent:appRoot.mapViewport;anchors.centerIn:null;x:Math.max(0,parent.width-width-8);y:8
        modal:false;dim:false;width:380;height:Math.min(parent.height-16,610)
        property var selectedType:({})
        function choose(){selectedType=(panels.state.lineTypes||[]).find(function(t){return t.id===panels.state.currentLineType})||({})}
        function save(draw){
            var colors=selectedType.colors||[lineDisplayColor.text]
            if(!controller.saveLineType(JSON.stringify({id:selectedType.id||0,name:lineTypeName.text.trim()||"Разлом",colors:colors,style:{color:lineDisplayColor.text,width:lineWidth.value/10,dash:["solid","dash","dot"][lineDash.currentIndex],label:lineLabel.currentValue||""}})))return false
            choose()
            if(draw){controller.setLineMode(true);controller.setLineTool("draw");appRoot.viewing=false;close()}
            return true
        }
        onOpened:choose()
        contentItem:ColumnLayout {spacing:9
            RowLayout {Layout.fillWidth:true
                Choice {id:lineTypeChoice;Layout.fillWidth:true;model:panels.state.lineTypes||[];textRole:"name";valueRole:"id";displayText:linesDialog.selectedType.id?currentText:"Новый тип";currentIndex:model.findIndex(function(t){return t.id===panels.state.currentLineType})
                    onActivated:{controller.chooseLineType(currentValue);linesDialog.choose()}}
                Action {text:"＋";onClicked:linesDialog.selectedType=({});ToolTip.visible:hovered;ToolTip.text:"Новый тип линий"}
            }
            TabBar {id:lineTypePages;objectName:"lineTypePages";Layout.fillWidth:true
                Repeater {model:["Рисование","Бета-поиск"]
                    TabButton {required property string modelData;text:modelData
                        contentItem:Text {text:parent.text;color:parent.checked?"#245bb7":"#566273";font:parent.font;horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter}
                        background:Rectangle {color:parent.checked?"#ffffff":"#edf0f4";Rectangle {anchors.bottom:parent.bottom;width:parent.width;height:2;color:"#356ac3";visible:parent.parent.checked}}
                    }
                }
            }
            StackLayout {Layout.fillWidth:true;Layout.fillHeight:true;currentIndex:lineTypePages.currentIndex
                ColumnLayout {spacing:9
                    Label {text:"Название типа";font.bold:true}
                    Input {id:lineTypeName;Layout.fillWidth:true;text:linesDialog.selectedType.name||"";placeholderText:"Разлом"}
                    Label {text:"Цвет линии";font.bold:true}
                    RowLayout {Layout.fillWidth:true
                        Rectangle {width:28;height:28;radius:3;color:lineDisplayColor.text.match(/^#[0-9a-f]{6}$/i)?lineDisplayColor.text:"transparent";MouseArea {anchors.fill:parent;onClicked:panels.chooseColor(lineDisplayColor)}}
                        Input {id:lineDisplayColor;Layout.fillWidth:true;text:linesDialog.selectedType.style?linesDialog.selectedType.style.color:"#b53239";placeholderText:"#RRGGBB"}
                        Action {text:"Выбрать";onClicked:panels.chooseColor(lineDisplayColor)}
                    }
                    Action {objectName:"sampleLineStyleButton";text:"Взять цвет с карты · пипетка";Layout.fillWidth:true;enabled:!panels.state.busy
                        onClicked:if(linesDialog.save(false)){var identity=panels.state.currentLineType;linesDialog.close();panels.lineStyleColourRequested(identity,false)}}
                    RowLayout {Layout.fillWidth:true
                        Label {text:"Толщина";Layout.fillWidth:true}
                        Counter {id:lineWidth;factor:10;from:1;to:200;value:linesDialog.selectedType.style?Math.round(linesDialog.selectedType.style.width*10):20;editable:true;palette.text:"#263445";palette.base:"white"}
                        Label {text:"px"}
                    }
                    Choice {id:lineDash;Layout.fillWidth:true;model:["Сплошная линия","Пунктир","Точки"];currentIndex:linesDialog.selectedType.style?["solid","dash","dot"].indexOf(linesDialog.selectedType.style.dash):0}
                    Choice {id:lineLabel;Layout.fillWidth:true;model:[{key:"",label:"Без подписи"},{key:"name",label:"Название линии"},{key:"object_id",label:"Номер объекта"},{key:"type_name",label:"Тип линии"}].concat((panels.state.lineFields||[]).map(function(f){return {key:f.key,label:f.label}}));textRole:"label";valueRole:"key";currentIndex:Math.max(0,model.findIndex(function(f){return f.key===((linesDialog.selectedType.style||{}).label||"")}))}
                    Label {Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383";text:"Рисуйте разломы по исходнику. Название, тип, длина и собственные поля доступны в панели «Атрибуты» (A).";font.pixelSize:12}
                    Item {Layout.fillHeight:true}
                    RowLayout {Layout.fillWidth:true
                        Action {text:"Сохранить тип";enabled:!panels.state.busy;onClicked:linesDialog.save(false)}
                        Action {text:"Рисовать линию";highlighted:true;Layout.fillWidth:true;enabled:!panels.state.busy;onClicked:linesDialog.save(true)}
                    }
                }
                ColumnLayout {spacing:10
                    Label {text:"Автоопределение · Бета";font.bold:true;color:"#95600c"}
                    Label {Layout.fillWidth:true;wrapMode:Text.WordWrap;text:"Экспериментальный поиск по цветам. Может находить подписи и границы вместо разломов. Основной сценарий — рисование вручную.";color:"#687383"}
                    Label {text:"Образцы цвета активного типа";font.bold:true}
                    Flow {Layout.fillWidth:true;spacing:6
                        Repeater {model:linesDialog.selectedType.colors||[]
                            delegate:Rectangle {required property string modelData;width:28;height:28;radius:3;color:modelData;border.color:"#aeb8c5"}}
                    }
                    Action {text:"Добавить образец с карты";Layout.fillWidth:true;enabled:!panels.state.busy;onClicked:if(linesDialog.save(false)){var identity=panels.state.currentLineType;linesDialog.close();panels.lineStyleColourRequested(identity,true)}}
                    Label {Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383";text:"Поиск использует заданные типы проекта на активном листе. Предложения нужно проверить до применения."}
                    Item {Layout.fillHeight:true}
                    Action {text:"Найти линии · Бета";Layout.fillWidth:true;enabled:(panels.state.lineTypes||[]).length>0&&!panels.state.busy;onClicked:{controller.detectLines();linesDialog.close()}}
                }
            }
        }
    }
    Dialog {
        id:lineAttributes;objectName:"workspaceLineAttributes";title:"Атрибуты линий"
        parent:appRoot.mapViewport;x:parent.width-width;y:0;width:340;height:Math.min(parent.height,450+Math.min(5,(panels.state.lineFields||[]).length)*68)
        modal:false;dim:false;focus:false;closePolicy:Popup.NoAutoClose;visible:appRoot.attributesPinned&&panels.state.lineMode===true&&!appRoot.polygonInspector
        padding:14;background:Rectangle {color:"white";border.color:"#dce0e6"}
        header:RowLayout {height:46
            Label {text:"Атрибуты линий";font.pixelSize:15;font.bold:true;leftPadding:14;Layout.fillWidth:true}
            Action {text:"×";onClicked:appRoot.attributesPinned=false}
        }
        property string selectionKey:JSON.stringify(panels.state.lineSelected||[])+JSON.stringify(panels.state.lineSelection||{})
        onSelectionKeyChanged:if(visible){draft=Object.assign({},panels.state.lineSelection||{});changes=({})}
        property var draft:({})
        property var changes:({})
        function edit(key,value){var d=Object.assign({},draft);d[key]=value;draft=d;var c=Object.assign({},changes);c[key]=value;changes=c}
        onOpened:{draft=Object.assign({},panels.state.lineSelection||{});changes=({})}
        contentItem:ColumnLayout {
            Label {text:"Выбрано: "+(panels.state.lineSelected||[]).length+" · "+Number((panels.state.lineSelection||{}).length_m||0).toFixed(1)+" м";font.bold:true}
            Label {text:"При выборе нескольких линий меняются только отредактированные поля.";color:"#687383";Layout.fillWidth:true;wrapMode:Text.WordWrap}
            Input {id:lineName;objectName:"lineAttributeName";Layout.fillWidth:true;text:lineAttributes.draft.name||"";placeholderText:"Название";onTextEdited:lineAttributes.edit("name",text)}
            Choice {Layout.fillWidth:true;model:panels.state.lineTypes||[];textRole:"name";valueRole:"id";currentIndex:Math.max(0,model.findIndex(function(t){return t.id===lineAttributes.draft.type_id}));onActivated:lineAttributes.edit("type_id",currentValue)}
            ScrollView {id:lineNoteView;Layout.fillWidth:true;Layout.preferredHeight:80;clip:true
                TextArea {id:lineNote;width:lineNoteView.availableWidth;color:"#263445";placeholderTextColor:"#697586";text:lineAttributes.draft.note||"";placeholderText:"Примечание";wrapMode:TextEdit.Wrap;onTextChanged:if(activeFocus)lineAttributes.edit("note",text)}}
            ScrollView {Layout.fillHeight:true;Layout.fillWidth:true;clip:true
                ColumnLayout {width:parent.width
                    Repeater {model:panels.state.lineFields||[]
                        delegate:ColumnLayout {required property var modelData;Layout.fillWidth:true
                            RowLayout {Layout.fillWidth:true
                                Label {text:modelData.label;Layout.fillWidth:true;elide:Text.ElideRight}
                                Action {text:"Изменить поле";onClicked:lineFieldDialog.edit(modelData)}
                            }
                            Input {Layout.fillWidth:true;visible:modelData.type!=="choice"&&modelData.type!=="boolean";text:lineAttributes.draft[modelData.key]===undefined||lineAttributes.draft[modelData.key]===null?"":String(lineAttributes.draft[modelData.key]);placeholderText:modelData.type==="date"?"ГГГГ-ММ-ДД":"Не задано"
                                onTextEdited:lineAttributes.edit(modelData.key,text)}
                            Choice {Layout.fillWidth:true;visible:modelData.type==="choice"||modelData.type==="boolean"
                                model:modelData.type==="boolean"?["Не задано","Да","Нет"]:["Не задано"].concat(modelData.choices)
                                currentIndex:lineAttributes.draft[modelData.key]===undefined||lineAttributes.draft[modelData.key]===null?0:modelData.type==="boolean"?(lineAttributes.draft[modelData.key]?1:2):model.indexOf(lineAttributes.draft[modelData.key])
                                onActivated:lineAttributes.edit(modelData.key,currentIndex===0?null:modelData.type==="boolean"?currentIndex===1:currentText)}
                        }
                    }
                }
            }
            RowLayout {
                Action {text:"Добавить поле…";onClicked:lineFieldDialog.edit(null)}
                Item {Layout.fillWidth:true}
                Action {id:lineApply;objectName:"lineApplyAttributes";text:"Применить";highlighted:true;enabled:(panels.state.lineSelected||[]).length>0&&Object.keys(lineAttributes.changes).length>0&&!panels.state.lineLocked&&!panels.state.busy;onClicked:{
                    if(controller.applyLineAttributes(JSON.stringify(lineAttributes.changes)))lineAttributes.changes=({})
                }}
            }
        }
            Shortcut {autoRepeat:false;sequences:["Ctrl+Return","Ctrl+Enter","Meta+Return","Meta+Enter"];enabled:lineAttributes.visible&&lineApply.enabled&&!appRoot.modalOpen;onActivated:lineApply.clicked()}
    }
    SurfaceDialog {
        id:lineFieldsDialog;objectName:"workspaceLineFields";title:"Поля линий";width:500;height:390
        contentItem:ColumnLayout {spacing:10
            Label {text:"Номер, тип, имя, примечание и длина входят в базовые атрибуты. Здесь настраиваются дополнительные поля.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383"}
            ListView {Layout.fillWidth:true;Layout.fillHeight:true;clip:true;model:panels.state.lineFields||[]
                delegate:ItemDelegate {required property var modelData;width:ListView.view.width;text:modelData.label+" · "+modelData.key;onClicked:lineFieldDialog.edit(modelData)}
                ScrollBar.vertical:ScrollBar {}
                Label {anchors.centerIn:parent;visible:parent.count===0;text:"Дополнительных полей пока нет";color:"#87919e"}
            }
            Action {text:"Добавить поле…";onClicked:lineFieldDialog.edit(null)}
        }
    }
    SurfaceDialog {
        id:lineFieldDialog;title:original?"Поле линий":"Новое поле линий";width:520;height:400
        property string original:""
        function edit(field){original=field?field.key:"";lfKey.text=original;lfName.text=field?field.label:"";lfType.currentIndex=field?["text","integer","number","boolean","date","choice"].indexOf(field.type):0;lfChoices.text=field?(field.choices||[]).join(";"):"";lfRequired.checked=field?field.required:false;open()}
        contentItem:ColumnLayout {
            Input {id:lfKey;Layout.fillWidth:true;enabled:!lineFieldDialog.original;placeholderText:"Код для ГИС, например confidence"}
            Input {id:lfName;Layout.fillWidth:true;placeholderText:"Название поля"}
            Choice {id:lfType;Layout.fillWidth:true;model:["Текст","Целое число","Число","Да / Нет","Дата","Список"]}
            Input {id:lfChoices;Layout.fillWidth:true;visible:lfType.currentIndex===5;placeholderText:"Варианты через ;"}
            CheckBox {id:lfRequired;text:"Обязательное при экспорте"}
            Item {Layout.fillHeight:true}
            RowLayout {Layout.fillWidth:true
                Action {text:"Удалить поле";visible:!!lineFieldDialog.original;onClicked:if(controller.removeLineField(lineFieldDialog.original))lineFieldDialog.close()}
                Item {Layout.fillWidth:true}
                Action {text:"Сохранить поле";highlighted:true;onClicked:{if(controller.saveLineField(JSON.stringify({key:lfKey.text,label:lfName.text,type:["text","integer","number","boolean","date","choice"][lfType.currentIndex],required:lfRequired.checked,default:null,choices:lfType.currentIndex===5?lfChoices.text.split(";").map(function(s){return s.trim()}):[]}),lineFieldDialog.original))lineFieldDialog.close()}}
            }
        }
    }
    SurfaceDialog {
        id:summaryDialog;objectName:"workspaceSummary";title:"Сводка участка";height:Math.min(appRoot.height-70,250+Math.min(10,(panels.state.projectClasses||[]).length)*38)
        contentItem:ColumnLayout {
            Label {text:Number((panels.state.summary||{}).area_m2||0)/10000+" га · "+Number((panels.state.summary||{}).length_m||0).toFixed(1)+" м линий";font.bold:true}
            Label {text:"Геодезические измерения. Сумма площадей относится к имеющимся полигонам; непокрытые части участка проверяются отдельно.";wrapMode:Text.WordWrap;Layout.fillWidth:true;color:"#687383"}
            ListView {Layout.fillWidth:true;Layout.fillHeight:true;clip:true;model:(panels.state.summary||{}).classes||[];ScrollBar.vertical:ScrollBar {}
                delegate:RowLayout {required property var modelData;width:ListView.view.width;height:38
                    Label {text:modelData.name;Layout.fillWidth:true;elide:Text.ElideRight}
                    Label {text:modelData.count+" полигонов";Layout.preferredWidth:110}
                    Label {text:(modelData.area_m2/10000).toFixed(3)+" га";Layout.preferredWidth:130}
                    Label {text:(modelData.share*100).toFixed(1)+"%";Layout.preferredWidth:65}
                }
            }
            Action {text:"Проверить покрытие и стыки";onClicked:{summaryDialog.close();controller.checkSeams()}}
        }
    }
    SurfaceDialog {
        id:checkpointDialog;title:"Контрольные сохранения";width:690
        contentItem:ColumnLayout {
            RowLayout {Input {id:checkpointName;Layout.fillWidth:true;placeholderText:"Например, до правки границ"}
                Action {text:"Создать";enabled:!panels.state.busy;onClicked:controller.createCheckpoint(checkpointName.text)}}
            Label {text:"Снимок сохраняет листы, группы, полигоны, линии и оформление. Возврат можно отменить.";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383"}
            ListView {Layout.fillWidth:true;Layout.fillHeight:true;clip:true;model:panels.state.checkpointItems||[];ScrollBar.vertical:ScrollBar {}
                delegate:RowLayout {required property var modelData;width:ListView.view.width;height:42
                    Label {text:modelData.name;Layout.fillWidth:true;elide:Text.ElideRight}
                    Action {text:"Восстановить";enabled:!panels.state.busy;onClicked:{controller.restoreCheckpoint(modelData.path);checkpointDialog.close()}}
                }
            }
        }
    }
    SurfaceDialog {
        id:aboutDialog;objectName:"workspaceAbout";title:"О GeoTrace";width:620;height:480
        contentItem:ColumnLayout {
            Label {text:"GeoTrace "+controller.releaseLabel;font.pixelSize:22;font.bold:true}
            Label {text:"Оцифровка карт, работа с участками и выпуск картографических материалов.";wrapMode:Text.WordWrap;Layout.fillWidth:true}
            Rectangle {Layout.fillWidth:true;height:1;color:"#dce0e6"}
            Label {text:"TJS TECH × TJS HORIZON";font.bold:true;color:"#566273"}
            Label {text:"TJS PRIME — разработка приложения\nTJS MERIDIAN / DATA — ГИС и пространственные данные\nTJS GEOPHYSICS — предметные сценарии\nTJS XLAB — исследования и экспериментальные методы\nTJS QUANTUM — направление вычислительных исследований";wrapMode:Text.WordWrap;Layout.fillWidth:true;color:"#566273";lineHeight:1.5}
            Label {text:"Автоматические предложения требуют проверки. Цветовой класс не устанавливает геологический возраст или название подразделения.";wrapMode:Text.WordWrap;Layout.fillWidth:true;color:"#687383"}
            Item {Layout.fillHeight:true}
            Action {text:"Проверить обновления…";onClicked:{aboutDialog.close();updateDialog.open();controller.checkUpdates()}}
            Action {text:"Руководство пользователя";onClicked:controller.openManual()}
        }
    }
    SurfaceDialog {
        id:updateDialog;objectName:"workspaceUpdates";title:"Обновление GeoTrace";width:560;height:430
        contentItem:ColumnLayout {spacing:12
            Label {text:"Установлена версия "+controller.releaseLabel;font.bold:true}
            CheckBox {
                objectName:"automaticUpdatesToggle"
                text:"Проверять и скачивать обновления при запуске"
                checked:panels.state.automaticUpdatesEnabled===true
                onToggled:controller.setAutomaticUpdates(checked)
            }
            Label {text:panels.state.updateMessage||"";Layout.fillWidth:true;wrapMode:Text.WordWrap;color:panels.state.updateState==="error"?"#a3313f":"#303944"}
            ProgressBar {Layout.fillWidth:true;visible:panels.state.updateState==="checking"||panels.state.updateState==="downloading";indeterminate:panels.state.updateState==="checking";from:0;to:100;value:panels.state.updateProgress||0}
            ScrollView {Layout.fillWidth:true;Layout.fillHeight:true;clip:true
                TextArea {text:panels.state.updateNotes||"Изменения новой версии появятся здесь после проверки.";readOnly:true;textFormat:TextEdit.PlainText;wrapMode:TextEdit.Wrap;color:"#566273";background:null}}
            RowLayout {Layout.fillWidth:true
                Action {text:"Проверить";objectName:"checkUpdatesButton";enabled:["checking","downloading","launching"].indexOf(panels.state.updateState)<0;onClicked:controller.checkUpdates()}
                Action {text:"Скачать";visible:panels.state.updateState==="available";highlighted:true;onClicked:controller.downloadUpdate()}
                Action {text:"Отменить загрузку";visible:panels.state.updateState==="downloading";onClicked:controller.cancelUpdateDownload()}
                Action {text:"Установить и закрыть GeoTrace";visible:panels.state.updateState==="ready";enabled:!panels.state.busy;highlighted:true;onClicked:{updateDialog.close();appRoot.request("installUpdate")}}
                Item {Layout.fillWidth:true}
            }
            Action {text:"Открыть страницу выпусков";onClicked:controller.openReleasePage()}
        }
    }
    SurfaceDialog {
        id:commandDialog;objectName:"workspaceCommandSearch";title:"Найти действие · Ctrl/Cmd+K";width:650;height:470
        onOpened:commandQuery.forceActiveFocus()
        contentItem:ColumnLayout {
            Input {id:commandQuery;Layout.fillWidth:true;placeholderText:"Листы, разломы, атрибуты, макет…";onTextChanged:commandResults.currentIndex=0
                Keys.onReturnPressed:{if(commandResults.currentItem)commandResults.currentItem.run()}}
            ListView {id:commandResults;Layout.fillWidth:true;Layout.fillHeight:true;clip:true
                model:panels.actions.filter(function(a){return a.name.toLowerCase().indexOf(commandQuery.text.toLowerCase())>=0})
                delegate:ItemDelegate {required property var modelData;width:ListView.view.width;text:modelData.name;highlighted:ListView.isCurrentItem
                    function run(){commandDialog.close();panels.openPanel(modelData.panel)}
                    onClicked:run()}
            }
        }
    }
    Window {
        id:layoutWindow;objectName:"workspaceLayoutWindow";title:"GeoTrace · макет";width:1240;height:850;minimumWidth:950;minimumHeight:650;color:"#e8ebef"
        property var draft:({})
        property bool arrange: false
        function setValue(key,value){var d=Object.assign({},draft);d[key]=value;draft=d}
        function legendRows(){var ids=(draft.class_ids||[]).slice();(panels.state.projectClasses||[]).forEach(function(c){if(ids.indexOf(c.id)<0)ids.push(c.id)});return ids.map(function(id){return panels.state.projectClasses[id-1]})}
        function moveLegend(id,direction){var ids=(draft.class_ids||[]).slice(),i=ids.indexOf(id),j=i+direction;if(i<0||j<0||j>=ids.length)return;var swap=ids[j];ids[j]=ids[i];ids[i]=swap;setValue("class_ids",ids)}
        function changeLegend(id,value){var names=Object.assign({},draft.legend_names||{});names[String(id)]=value;setValue("legend_names",names)}
        function elementRect(key,values){var positions=Object.assign({},draft.positions||{});positions[key]=values;setValue("positions",positions)}
        Control {anchors.fill:parent;palette:appRoot.palette;font.family:appRoot.font.family;font.pixelSize:13
        ColumnLayout {anchors.fill:parent;anchors.margins:12;spacing:10
            RowLayout {
                Label {text:"Макет карты";font.pixelSize:19;font.bold:true}
                Item {Layout.fillWidth:true}
                Choice {Layout.preferredWidth:190;model:panels.state.layoutTemplates||[];textRole:"name";displayText:currentIndex>=0?currentText:"Шаблоны";onActivated:layoutWindow.draft=controller.loadLayoutTemplate(currentIndex)}
                Action {text:"Сохранить шаблон";enabled:!panels.state.busy;onClicked:controller.saveLayoutTemplate(JSON.stringify(layoutWindow.draft))}
                Action {text:"Предпросмотр";enabled:!panels.state.busy;onClicked:controller.previewLayout(JSON.stringify(layoutWindow.draft))}
                Action {text:"Элементы";highlighted:layoutWindow.arrange;onClicked:layoutWindow.arrange=!layoutWindow.arrange}
                Action {text:"Экспорт…";highlighted:true;enabled:!panels.state.busy;onClicked:layoutExport.open()}
                Action {text:"Атлас…";enabled:!panels.state.busy;onClicked:atlasExport.open()}
            }
            RowLayout {Layout.fillHeight:true;Layout.fillWidth:true;spacing:12
                ColumnLayout {objectName:"layoutSettings";Layout.minimumWidth:330;Layout.preferredWidth:330;Layout.maximumWidth:330;Layout.fillHeight:true;spacing:12
                    TabBar {id:layoutSections;objectName:"layoutSections";Layout.fillWidth:true
                        Repeater {model:["Лист","Слои","Легенда","Подписи"]
                            TabButton {required property string modelData;text:modelData
                                contentItem:Text {text:parent.text;color:parent.checked?"#245bb7":"#566273";font:parent.font;horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter}
                                background:Rectangle {color:parent.checked?"#ffffff":"#edf0f4";Rectangle {anchors.bottom:parent.bottom;width:parent.width;height:2;color:"#356ac3";visible:parent.parent.checked}}
                            }
                        }
                    }
                    StackLayout {Layout.fillWidth:true;Layout.fillHeight:true;currentIndex:layoutSections.currentIndex
                        ColumnLayout {spacing:10
                        Label {text:"Страница";font.bold:true}
                        Input {Layout.fillWidth:true;placeholderText:"Название шаблона";text:layoutWindow.draft.name||"";onEditingFinished:layoutWindow.setValue("name",text)}
                        Choice {Layout.fillWidth:true;model:["A4","A3","A2","A1","A0"];currentIndex:Math.max(0,model.indexOf(layoutWindow.draft.paper||"A3"));onActivated:layoutWindow.setValue("paper",currentText)}
                        CheckBox {text:"Альбомная ориентация";checked:layoutWindow.draft.landscape===true;onClicked:layoutWindow.setValue("landscape",checked)}
                        RowLayout {Label {text:"DPI"} Counter {from:72;to:600;stepSize:50;editable:true;value:layoutWindow.draft.dpi||300;onValueModified:layoutWindow.setValue("dpi",value)}}
                        Label {text:"Область карты";font.bold:true}
                        Choice {Layout.fillWidth:true;model:["Участок KML / все листы","Текущий вид карты","Выделить рамку на карте"];currentIndex:Math.max(0,["area","view","bounds"].indexOf(layoutWindow.draft.extent||"area"))
                            onActivated:{if(currentIndex===0){layoutWindow.setValue("extent","area");layoutWindow.setValue("bounds",null)}
                                else if(currentIndex===1){layoutWindow.setValue("extent","view");layoutWindow.setValue("bounds",controller.currentMapBounds())}
                                else{layoutWindow.hide();panels.mapFrameRequested()}}}
                        Label {text:"Масштаб 1 : · 0 — вписать область";color:"#566273";font.pixelSize:12}
                        Input {Layout.fillWidth:true;placeholderText:"Например, 100000";text:String(layoutWindow.draft.scale||0);onEditingFinished:layoutWindow.setValue("scale",Number(text.replace(/\s/g,"")))}
                            Item {Layout.fillHeight:true}
                        }
                        ColumnLayout {spacing:10
                        Label {text:"Состав";font.bold:true}
                        Repeater {model:[{key:"raster",label:"Исходная карта"},{key:"polygons",label:"Полигоны"},{key:"lines",label:"Линии"},{key:"legend",label:"Легенда"},{key:"grid",label:"Координатная сетка"},{key:"north",label:"Север"},{key:"scalebar",label:"Масштабная линейка"}]
                            delegate:CheckBox {required property var modelData;text:modelData.label;checked:layoutWindow.draft[modelData.key]===true;onClicked:layoutWindow.setValue(modelData.key,checked)}}
                            Item {Layout.fillHeight:true}
                            Label {Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383";text:"Линейка показывает наземное расстояние. Контуры и текст в PDF остаются векторными."}
                        }
                        ColumnLayout {spacing:10
                        Label {text:"Легенда";font.bold:true}
                        Choice {Layout.fillWidth:true;model:[{key:"class_name",label:"Название класса"}].concat((panels.state.fields||[]).map(function(f){return {key:f.key,label:f.label}}));textRole:"label";valueRole:"key";currentIndex:Math.max(0,model.findIndex(function(f){return f.key===layoutWindow.draft.legend_field}));onActivated:layoutWindow.setValue("legend_field",currentValue)}
                        ListView {Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:8;model:layoutWindow.legendRows();ScrollBar.vertical:ScrollBar {}
                            delegate:ColumnLayout {required property var modelData;width:ListView.view.width;spacing:3
                                RowLayout {Layout.fillWidth:true
                                    CheckBox {checked:(layoutWindow.draft.class_ids||[]).indexOf(modelData.id)>=0;onClicked:{var ids=(layoutWindow.draft.class_ids||[]).slice();if(checked)ids.push(modelData.id);else ids=ids.filter(function(i){return i!==modelData.id});layoutWindow.setValue("class_ids",ids)}}
                                    Rectangle {width:12;height:12;color:modelData.style.fill;radius:2}
                                    Label {text:modelData.name;Layout.fillWidth:true;elide:Text.ElideRight;font.pixelSize:12}
                                    Action {text:"↑";enabled:(layoutWindow.draft.class_ids||[]).indexOf(modelData.id)>0;onClicked:layoutWindow.moveLegend(modelData.id,-1)}
                                    Action {text:"↓";enabled:(layoutWindow.draft.class_ids||[]).indexOf(modelData.id)>=0;onClicked:layoutWindow.moveLegend(modelData.id,1)}
                                }
                                Input {Layout.fillWidth:true;placeholderText:"Название в легенде";text:(layoutWindow.draft.legend_names||{})[String(modelData.id)]||modelData.name;onEditingFinished:layoutWindow.changeLegend(modelData.id,text)}
                            }
                        }
                        }
                        ColumnLayout {spacing:10
                        Label {text:"Подписи";font.bold:true}
                        Input {Layout.fillWidth:true;placeholderText:"Заголовок";text:layoutWindow.draft.title||"";onEditingFinished:layoutWindow.setValue("title",text)}
                        Input {Layout.fillWidth:true;placeholderText:"Подзаголовок";text:layoutWindow.draft.subtitle||"";onEditingFinished:layoutWindow.setValue("subtitle",text)}
                        Input {Layout.fillWidth:true;placeholderText:"Источник / подпись внизу";text:layoutWindow.draft.footer||"";onEditingFinished:layoutWindow.setValue("footer",text)}
                        Choice {Layout.fillWidth:true;model:[{key:"",label:"Подписи из оформления классов"},{key:"class_name",label:"Название класса"},{key:"object_id",label:"Номер объекта"}].concat((panels.state.fields||[]).map(function(f){return {key:f.key,label:f.label}}));textRole:"label";valueRole:"key";currentIndex:Math.max(0,model.findIndex(function(f){return f.key===layoutWindow.draft.labels}));onActivated:layoutWindow.setValue("labels",currentValue)}
                            Item {Layout.fillHeight:true}
                        }
                    }
                    Label {Layout.fillWidth:true;wrapMode:Text.WordWrap;color:"#687383";font.pixelSize:11;text:"«Элементы» — положение и размер рамок на листе. Растровая часть PDF — до 24 млн пикселей на страницу."}
                }
                Rectangle {Layout.minimumWidth:300;Layout.fillWidth:true;Layout.fillHeight:true;color:"#d9dee5";radius:3
                    Image {id:layoutPreview;objectName:"layoutPreview";anchors.fill:parent;anchors.margins:18;source:panels.state.layoutPreviewUrl||"";fillMode:Image.PreserveAspectFit;cache:false;smooth:true
                        Item {id:pageHandles;visible:layoutWindow.arrange&&!!layoutPreview.source
                            x:(layoutPreview.width-layoutPreview.paintedWidth)/2;y:(layoutPreview.height-layoutPreview.paintedHeight)/2;width:layoutPreview.paintedWidth;height:layoutPreview.paintedHeight
                            Repeater {model:[{key:"map",name:"Карта"},{key:"title",name:"Заголовок"},{key:"legend",name:"Легенда"},{key:"north",name:"Север"},{key:"scalebar",name:"Линейка"},{key:"footer",name:"Подвал"}]
                                delegate:Rectangle {id:handle;required property var modelData
                                    property var rect:(layoutWindow.draft.positions||{})[modelData.key]||[0,0,.1,.1]
                                    x:rect[0]*pageHandles.width;y:rect[1]*pageHandles.height;width:rect[2]*pageHandles.width;height:rect[3]*pageHandles.height
                                    color:"#08356ac3";border.color:"#356ac3";border.width:1
                                    Label {text:handle.modelData.name;color:"#356ac3";font.pixelSize:10;background:Rectangle {color:"#eaf2ff"}}
                                    MouseArea {anchors.fill:parent;cursorShape:Qt.SizeAllCursor
                                        property point origin;property var before
                                        onPressed:function(mouse){origin=mapToItem(pageHandles,mouse.x,mouse.y);before=handle.rect.slice()}
                                        onPositionChanged:function(mouse){if(!pressed)return;var p=mapToItem(pageHandles,mouse.x,mouse.y);layoutWindow.elementRect(handle.modelData.key,[Math.max(0,Math.min(1-before[2],before[0]+(p.x-origin.x)/pageHandles.width)),Math.max(0,Math.min(1-before[3],before[1]+(p.y-origin.y)/pageHandles.height)),before[2],before[3]])}
                                        onReleased:if(!panels.state.busy)controller.previewLayout(JSON.stringify(layoutWindow.draft))
                                    }
                                    Rectangle {anchors.right:parent.right;anchors.bottom:parent.bottom;width:10;height:10;color:"#356ac3"
                                        MouseArea {anchors.fill:parent;cursorShape:Qt.SizeFDiagCursor
                                            onPositionChanged:function(mouse){if(!pressed)return;var p=mapToItem(pageHandles,mouse.x,mouse.y),r=handle.rect;layoutWindow.elementRect(handle.modelData.key,[r[0],r[1],Math.max(.05,Math.min(1-r[0],p.x/pageHandles.width-r[0])),Math.max(.04,Math.min(1-r[1],p.y/pageHandles.height-r[1]))])}
                                            onReleased:if(!panels.state.busy)controller.previewLayout(JSON.stringify(layoutWindow.draft))
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Label {anchors.centerIn:parent;visible:!panels.state.layoutPreviewUrl;text:panels.state.busy?"Готовлю макет…":"Настройте страницу и нажмите «Предпросмотр»";color:"#687383"}
                }
            }
            Label {text:panels.state.status||"";color:panels.state.error?"#a43725":"#687383";Layout.fillWidth:true;elide:Text.ElideRight}
        }
        }
        FileDialog {id:layoutExport;title:"Экспорт макета";fileMode:FileDialog.SaveFile;nameFilters:["PDF (*.pdf)","PNG (*.png)","SVG (*.svg)"];defaultSuffix:selectedNameFilter.extensions.length?selectedNameFilter.extensions[0].replace("*.",""):"pdf";onAccepted:controller.exportLayout(selectedFile,JSON.stringify(layoutWindow.draft))}
        FileDialog {id:atlasExport;title:"Атлас участков KML";fileMode:FileDialog.SaveFile;nameFilters:["PDF (*.pdf)"];defaultSuffix:"pdf";onAccepted:controller.exportAtlas(selectedFile,JSON.stringify(layoutWindow.draft))}
    }
    Connections {target:controller
        function onExportFrameReady(){layoutWindow.setValue("extent","bounds");layoutWindow.setValue("bounds",controller.state.exportFrameBounds);layoutWindow.show()}
    }
}
