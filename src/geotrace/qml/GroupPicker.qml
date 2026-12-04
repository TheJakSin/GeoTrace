import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ComboBox {
    id: picker
    textRole: "name"
    valueRole: "id"
    property string emptyLabel: "Выберите группу"
    property string description: ""
    displayText: currentValue > 0 ? currentValue + " · " + currentText : emptyLabel
    Accessible.description: description
    ToolTip.visible: hovered && !popup.visible && description.length>0
    ToolTip.delay: 450
    ToolTip.text: description

    popup: Popup {
        id: menu
        y: picker.height+3
        width: Math.max(picker.width, 250)
        height: Math.min(290, Math.max(26,rows.contentHeight)+search.height+21)
        padding: 6
        onOpened: {
            search.clear()
            rows.currentIndex=Math.max(0,rows.visibleRows.findIndex(row=>row.index===picker.currentIndex))
            rows.forceActiveFocus()
        }
        contentItem: ColumnLayout {
            spacing: 5
            TextField {
                id: search
                objectName: picker.objectName+"Search"
                Layout.fillWidth: true
                placeholderText: "Номер или название группы"
                selectByMouse: true
                onTextChanged: rows.currentIndex=0
                Keys.onDownPressed: rows.forceActiveFocus()
                Keys.onReturnPressed: rows.activateCurrent()
            }
            ListView {
                id: rows
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                readonly property var visibleRows: {
                    var query=search.text.trim().toLocaleLowerCase()
                    return (picker.model||[]).map((group,index)=>({group:group,index:index})).filter(row=>
                        !query || row.group.id>0 && (String(row.group.id).includes(query) ||
                        row.group.name.toLocaleLowerCase().includes(query)))
                }
                model: visibleRows
                function activateCurrent(){
                    if(currentIndex<0||currentIndex>=visibleRows.length)return
                    picker.currentIndex=visibleRows[currentIndex].index
                    picker.activated(picker.currentIndex)
                    menu.close()
                }
                Keys.onReturnPressed: activateCurrent()
                Keys.onEnterPressed: activateCurrent()
                Keys.onPressed: function(event){
                    if(event.key===Qt.Key_Home || event.key===Qt.Key_End){
                        currentIndex=event.key===Qt.Key_Home?0:count-1
                        event.accepted=true
                    }else if(event.text.length===1 && !(event.modifiers & (Qt.ControlModifier|Qt.MetaModifier))){
                        search.forceActiveFocus()
                        search.insert(search.cursorPosition,event.text)
                        event.accepted=true
                    }
                }
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property var modelData
                    required property int index
                    width: rows.width
                    height: 32
                    highlighted: ListView.isCurrentItem
                    onClicked: {rows.currentIndex=index;rows.activateCurrent()}
                    contentItem: RowLayout {
                        spacing: 8
                        Rectangle {width:12;height:12;radius:2;visible:modelData.group.id>0
                            color:modelData.group.color||"transparent";border.color:"#8b96a5"}
                        Label {Layout.fillWidth:true;elide:Text.ElideRight
                            text:modelData.group.id>0 ? modelData.group.id+" · "+modelData.group.name : picker.emptyLabel}
                    }
                }
            }
            Label {visible:rows.count===0;text:"Группы не найдены";color:"#687383";Layout.fillWidth:true}
        }
    }
}
