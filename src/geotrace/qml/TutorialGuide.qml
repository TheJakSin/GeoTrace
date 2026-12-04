import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: guide
    objectName: "tutorialGuide"

    required property var appState
    property int step: 0
    property bool collapsed: false
    signal actionRequested(string action)
    signal focusRequested(string place)
    signal dismissed()
    signal stepChangedByUser()

    readonly property bool hasSheets: (appState.sheets || []).length === 2
    readonly property bool hasArea: !!appState.areaName
    readonly property bool digitised: hasSheets && appState.sheets.every(sheet => sheet.processed) && appState.count > 0
    readonly property var lessons: [
        {
            title: "Исходники",
            body: "Добавьте два геопривязанных листа. Затем добавьте KML и подтвердите «Учебный участок». Контур ограничивает область обработки. На своей карте эти же файлы можно выбрать со стартового экрана.",
            action: !hasSheets ? "Добавить листы" : !hasArea ? "Добавить KML" : "",
            command: !hasSheets ? "sources" : "area"
        },
        {
            title: "Оцифровка",
            body: "Откройте «Листы» и оставьте «Выбранная обрезка». Выберите «С проверкой палитр». Откройте палитры обоих листов, чтобы увидеть цвета каждой карты. Подтвердите палитры, запустите расчёт и примените результат.",
            action: appState.autoReady && !appState.autoStale ? "Применить результат" : "Открыть листы",
            command: appState.autoReady && !appState.autoStale ? "accept" : "sheets"
        },
        {
            title: "Запад · выбор и объединение",
            body: "Указатель отмечает лишний жёлтый островок внутри зелёной заливки. Включите выбор (V), щёлкните по островку и по окружающему полигону, нажмите «Объединить». Для соседних объектов попробуйте также лассо (L).",
            action: "Выбор", command: "select", places: [{label:"Найти островок", key:"island"}]
        },
        {
            title: "Запад · граница и вершины",
            body: "Сверьте контакт коротким нажатием Shift. В режиме «Граница» (B) потяните часть контакта и отпустите. «Притянуть» подсвечивает будущую общую линию зелёным, когда рядом есть подходящий контур. В «Вершинах» (N) можно двигать одну точку, выбрать несколько или отметить лишние ластиком. Enter применяет отметки ластика.",
            action: "Граница", command: "boundary", places: [{label:"Найти контакт", key:"contact"}]
        },
        {
            title: "Восток · новый полигон и разделение",
            body: "На восточном листе обведите небольшую область внутри голубой заливки (P). Выберите группу, посмотрите предпросмотр и примените правку. Затем попробуйте разделение (C). Ведите линию от одной границы до другой. Магнит помогает попасть на ребро, а ПКМ по черновой точке удаляет её.",
            action: "Новый полигон", command: "polygon", places: [{label:"Найти заливку", key:"east"}]
        },
        {
            title: "Восток · разлом",
            body: "Переключитесь на линии. Создайте тип «Разлом» в окне «Типы и цвет». Нажмите P и расставьте точки по красной линии на исходнике. Enter завершает линию. После выбора линии откройте её атрибуты и посмотрите длину.",
            action: "Линии", command: "lines", places: [{label:"Найти разлом", key:"fault"}]
        },
        {
            title: "Восток · атрибуты и кисть",
            body: "Откройте атрибуты голубого полигона правой кнопкой и сохраните примечание. Включите «Кисть» (H), щёлкните по образцу и оставьте нужные поля. Щёлкните по другому полигону. Номер группы и площадь видны в атрибутах. Esc завершает работу кистью.",
            action: "К полигонам", command: "select", places: [{label:"Найти образец", key:"paint"}]
        },
        {
            title: "Сопоставление групп",
            body: "Зелёная заливка на западе и голубая на востоке обозначают одну толщу. Выберите зелёный полигон как основной, щёлкните по голубому и нажмите «Привязать». Кнопки «Запад» и «Восток» укажут места выбора. Объединение геометрии выполняется отдельной правкой.",
            action: "Сопоставить", command: "groups", places: [{label:"Запад", key:"west_match"}, {label:"Восток", key:"east_match"}]
        },
        {
            title: "Итоговая правка",
            body: "Запустите проверку стыков и покрытия. Контакт на учебном стыке чуть смещён. Посмотрите, где проходит граница на исходниках, затем потяните её или объедините соседние полигоны общей группы, если они составляют одну область.",
            action: "Проверить стыки", command: "check", places: [{label:"Найти стык", key:"seam"}]
        },
        {
            title: "Сглаживание",
            body: "Откройте сглаживание и попробуйте «Бережное» на выбранных полигонах или одной группе. Включайте и выключайте сглаженный контур в предпросмотре. Если убрались ступеньки, а изгибы остались на месте, примените правку.",
            action: "Сглаживание", command: "smooth"
        },
        {
            title: "Экспорт",
            body: "Сохраните векторные слои в GeoPackage. Для оформленной карты откройте макет, проверьте область, легенду и масштабную линейку, затем экспортируйте PDF. Учебный проект при желании сохраните отдельно через «Проект».",
            action: "Макет карты", command: "layout",
            places: [{label:"GeoPackage", command:"export"}]
        }
    ]
    readonly property var lesson: lessons[step]
    readonly property bool canAdvance: step===0 ? hasSheets && hasArea : step===1 ? digitised && !appState.autoReady : true

    function advance(offset) {
        const next = step + offset
        if (next >= 0 && next < lessons.length) {
            step = next
            stepChangedByUser()
        }
    }

    implicitHeight: content.implicitHeight + 20
    height: implicitHeight
    color: "#ffffff"
    border.color: "#b7c8de"
    radius: 8

    component TutorialButton: Button {
        id: button
        implicitHeight: 28
        leftPadding: 8
        rightPadding: 8
        hoverEnabled: true
        background: Rectangle {
            radius: 4
            color: !button.enabled ? "#f5f6f8" : button.highlighted ? "#356ac3" : button.hovered ? "#e5edf8" : "#eef2f7"
        }
        contentItem: Label {
            text: button.text
            color: !button.enabled ? "#8a96a5" : button.highlighted ? "white" : "#263445"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font.pixelSize: 12
            elide: Text.ElideRight
        }
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        onWheel: wheel => wheel.accepted = true
    }
    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 10
        spacing: 7

        RowLayout {
            Layout.fillWidth: true
            Label {
                text: "Обучение · " + (guide.step+1) + "/" + guide.lessons.length
                Layout.fillWidth: true
                font.pixelSize: 12
                font.bold: true
                color: "#315887"
            }
            TutorialButton {
                text: guide.collapsed ? "Развернуть" : "Свернуть"
                onClicked: guide.collapsed = !guide.collapsed
            }
            TutorialButton {
                text: "×"
                Accessible.name: "Закрыть подсказки"
                ToolTip.visible: hovered
                ToolTip.delay: 450
                ToolTip.text: "Закрыть подсказки и оставить учебный проект открытым"
                onClicked: guide.dismissed()
            }
        }
        Label {
            visible: !guide.collapsed
            text: guide.lesson.title
            Layout.fillWidth: true
            font.pixelSize: 16
            font.bold: true
            color: "#263445"
        }
        Label {
            visible: !guide.collapsed
            text: guide.lesson.body
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            font.pixelSize: 13
            color: "#36475d"
        }
        RowLayout {
            visible: !guide.collapsed && (!!guide.lesson.action || !!guide.lesson.places)
            Layout.fillWidth: true
            TutorialButton {
                objectName: "tutorialStepAction"
                visible: !!guide.lesson.action
                enabled: !guide.appState.busy
                highlighted: true
                text: guide.lesson.action
                onClicked: guide.actionRequested(guide.lesson.command)
            }
            Repeater {
                model: guide.lesson.places || []
                TutorialButton {
                    required property var modelData
                    objectName: "tutorialPlace_" + (modelData.key || modelData.command)
                    text: modelData.label
                    enabled: !guide.appState.busy
                    onClicked: {
                        if (modelData.key) guide.focusRequested(modelData.key)
                        else guide.actionRequested(modelData.command)
                    }
                }
            }
        }
        RowLayout {
            visible: !guide.collapsed
            Layout.fillWidth: true
            TutorialButton {
                objectName: "tutorialPrevious"
                text: "Назад"
                enabled: guide.step > 0 && !guide.appState.busy
                onClicked: guide.advance(-1)
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#526781"
                text: guide.step===guide.lessons.length-1 && guide.appState.tutorialExported ? "Файл экспортирован" : ""
            }
            TutorialButton {
                objectName: "tutorialNext"
                text: guide.step === guide.lessons.length-1 ? "Закончить" : "Дальше"
                enabled: guide.canAdvance && !guide.appState.busy
                onClicked: {
                    if (guide.step === guide.lessons.length-1) guide.dismissed()
                    else guide.advance(1)
                }
            }
        }
    }
}
