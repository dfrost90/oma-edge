import QtQuick
import QtQuick.Window
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Ui as Ui
import qs.Commons
import qs.Commons as Commons
import "ProfileModel.js" as ProfileModel

Ui.Panel {
    id: root
    moduleName: "io.github.dfrost90.edge-strip"
    ipcTarget: "edge-strip"
    implicitWidth: button.implicitWidth
    implicitHeight: button.implicitHeight
    property var snapshot: ({})
    property var config: ({version: 1, enabled: true, profiles: []})
    property var draft: null
    property var savedDraft: null
    property int profileIndex: -1
    // Edits apply live: dirty means an edit is waiting to be applied.
    property bool dirty: false
    property bool openPending: false
    property string message: ""
    property string requestResult: ""
    property var request: null
    property var undoStack: []
    property real wheelRemainder: 0  // Touchpads scroll in fractions of a wheel notch.
    readonly property string backend: decodeURIComponent(Qt.resolvedUrl("backend.py").toString().replace("file://", ""))
    readonly property var monitors: snapshot.monitors || []
    readonly property var windows: (snapshot.clients || []).filter(function(c) {
        return c.mapped && !c.fullscreen && !(c.grouped || []).length
    })
    readonly property var pickableWindows: ProfileModel.availableWindows(windows, draft, snapshot.bindings)
    readonly property var profiles: groupedProfiles()
    function groupedProfiles() { return ProfileModel.groupedProfiles(config) }
    readonly property var focusedMonitor: monitors.filter(function(m) { return m.focused })[0] || monitors[0] || null
    readonly property string hereWorkspace: currentWorkspace(focusedMonitor)
    // Omarchy's monitor -> workspace block assignment, as its own bar reads it.
    property var workspaceBlocks: ({})
    FileView {
        path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/omarchy/monitors/workspaces"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: root.workspaceBlocks = ProfileModel.parseBlocks(text())
        onLoadFailed: root.workspaceBlocks = ({})
    }
    // The monitor being edited, which may not be the focused or even a connected one.
    readonly property var draftMonitor: !draft ? focusedMonitor
        : monitors.filter(function(m) { return m.name === draft.monitor })[0] || {name: draft.monitor}
    readonly property var workspaceOptions: ProfileModel.workspaceChoices(
        ProfileModel.monitorBlock(workspaceBlocks, draftMonitor), snapshot.workspaces || [],
        (draftMonitor && draftMonitor.activeWorkspace ? [currentWorkspace(draftMonitor)] : []).concat(draft ? draft.workspaces : []))
    readonly property bool draftIsAll: draft !== null && draft.workspaces.indexOf("*") >= 0
    readonly property bool hasAllProfile: draft !== null && profiles.some(function(p) {
        return p.monitor === draft.monitor && p.workspaces.indexOf("*") >= 0
    })
    // The All workspaces profile is shown because this workspace has none of its own.
    readonly property bool canCustomizeHere: draftIsAll && focusedMonitor !== null &&
        draft.monitor === focusedMonitor.name && ProfileModel.profileFor(profiles, focusedMonitor.name, hereWorkspace) === profileIndex
    readonly property var profileLabels: profiles.map(function(p) {
        return p.monitor + " · " + (p.workspaces.indexOf("*") >= 0 ? "All workspaces" : "Workspaces " + p.workspaces.map(ProfileModel.workspaceLabel).join(", "))
    })
    function clone(v) { return ProfileModel.clone(v) }
    // Friendly app name from the desktop entry, e.g. org.telegram.desktop -> Telegram.
    function appName(cls) {
        if (!cls || !DesktopEntries.applications.values.length) return cls || ""
        var entry = DesktopEntries.heuristicLookup(cls)
        return entry && entry.name ? entry.name : cls
    }
    function selectProfile(i) {
        profileIndex = i
        draft = i >= 0 && i < profiles.length ? clone(profiles[i]) : null
        savedDraft = draft ? clone(draft) : null
        dirty = false
        message = ""
    }
    function currentWorkspace(m) {
        if (!m || !m.activeWorkspace) return "1"
        return m.activeWorkspace.id > 0 ? String(m.activeWorkspace.id) : "name:" + m.activeWorkspace.name
    }
    // Show the profile in effect here, or a blank one ready to fill in.
    function openCurrent() {
        var m = focusedMonitor
        if (!m) { selectProfile(-1); message = "No connected monitor"; return }
        var i = ProfileModel.profileFor(profiles, m.name, hereWorkspace)
        if (i >= 0) { selectProfile(i); return }
        selectProfile(-1)
        draft = ProfileModel.blankProfile(m.name, hereWorkspace)
        savedDraft = clone(draft)
    }
    function customizeHere() {
        if (!canCustomizeHere) return
        profileIndex = -1
        savedDraft = ProfileModel.blankProfile(draft.monitor, hereWorkspace)
        draft = ProfileModel.overrideOf(draft, hereWorkspace)
        dirty = true
        apply()
    }
    // The configuration edits are validated against: the one being applied, if any.
    function baseConfig() { return request && request.config ? request.config : config }
    function change(next) {
        try {
            ProfileModel.saveProfile(baseConfig(), next, false)
        } catch (e) { message = e.message; return }
        message = ""
        draft = next
        dirty = true
        applyTimer.restart()
    }
    function edit(key, value) {
        if (!draft) return
        var next = clone(draft)
        next[key] = value
        change(next)
    }
    // Strip width in whole percent, 10–45: one wheel notch or arrow key is 1%.
    function stepWidth(steps) {
        if (!draft) return
        var width = Math.max(10, Math.min(45, draft.width + steps))
        if (width !== draft.width) edit("width", width)
    }
    // Scrolling up widens the strip.
    function scrollWidth(delta) {
        if (Math.sign(delta) !== Math.sign(wheelRemainder)) wheelRemainder = 0
        wheelRemainder += delta
        var steps = Math.trunc(wheelRemainder / 120)
        if (!steps) return
        wheelRemainder -= steps * 120
        stepWidth(steps)
    }
    // Smallest width the draft's apps accept, in percent, or 0 when they fit any width.
    function appMinimum() {
        var minimums = snapshot.minimums || {}
        var need = 0
        ;(draft ? draft.slots : []).forEach(function(slot) {
            var ids = slot.sourceIds ? Object.keys(slot.sourceIds).map(function(k) { return slot.sourceIds[k] }) : [slot.id]
            ids.forEach(function(id) { need = Math.max(need, minimums[id] || 0) })
        })
        return need
    }
    // What the width hint says: the setting, its limits, and when apps keep the strip wider.
    function widthHint() {
        var width = draft ? draft.width : 20
        var need = appMinimum()
        var text = "Scroll preview to resize · " + width + "%"
        if (need > width) return text + ", apps need " + need + "%"
        if (width <= 10) return text + " (smallest)"
        if (width >= 45) return text + " (largest)"
        return text
    }
    // Each monitor has its own workspaces: keep the numbers shown, not the IDs.
    function chooseMonitor(name) {
        if (!draft) return
        var next = clone(draft)
        next.monitor = name
        next.workspaces = ProfileModel.workspacesOn(workspaceBlocks, name, draft.workspaces)
        change(next)
    }
    function chooseWorkspace(value) {
        if (!draft) return
        try {
            edit("workspaces", ProfileModel.toggleWorkspace(draft.workspaces, value))
        } catch (e) { message = e.message }
    }
    function windowKey(c) {
        return JSON.stringify([String(c.stableId || ""), c.address, c.pid])
    }
    function addWindow(key) {
        if (!draft) return
        var c = windows.find(function(w) { return root.windowKey(w) === key })
        if (!c) { message = "That window has closed. Select an open window."; return }
        var slots = clone(draft.slots)
        if (slots.length >= 6) { message = "Maximum six app slots"; return }
        slots.push({id: ProfileModel.newId("slot"), class: c.class,
                    label: c.title || c.class, preferred: String(c.stableId || ""),
                    windowTitle: c.title || "", weight: 1})
        edit("slots", slots)
    }
    function slotAction(i, action) {
        var slots = clone(draft.slots)
        if (action === "remove") slots.splice(i, 1)
        else {
            var other = i + (action === "up" ? -1 : 1)
            if (other < 0 || other >= slots.length) return
            var temp = slots[i]; slots[i] = slots[other]; slots[other] = temp
        }
        edit("slots", slots)
    }
    function setWeight(i, weight) {
        var slots = clone(draft.slots)
        slots[i].weight = weight
        edit("slots", slots)
    }
    function send(data) {
        if (rpc.running) return
        requestResult = ""
        rpc.payload = JSON.stringify(data)
        rpc.command = ["python3", backend, "request-stdin"]
        rpc.running = true
    }
    // Every applied change records the configuration it replaced.
    function submit(config, kind, extra) {
        undoStack = ProfileModel.pushUndo(undoStack, {config: root.config, selection: ProfileModel.profileKey(savedDraft)})
        request = Object.assign({kind: kind, config: config}, extra || {})
        send({action: "save", config: config})
    }
    function apply() {
        if (!draft || !dirty) return
        if (rpc.running) return  // Applied again when the running request finishes.
        var result
        try {
            result = ProfileModel.saveProfile(config, draft, false)
        } catch (e) { message = e.message; return }
        draft = result.draft
        dirty = false
        submit(result.config, "apply", {selection: result.selection, draft: clone(result.draft)})
    }
    function removeProfile() {
        if (!draft || rpc.running) return
        applyTimer.stop()
        if (profileIndex < 0 && !draft.group) { dirty = false; openCurrent(); return }
        var result = ProfileModel.saveProfile(config, draft, true)
        dirty = false
        submit(result.config, "remove")
    }
    function setEnabled(enabled) {
        if (rpc.running || dirty) return
        var next = clone(config); next.enabled = enabled
        submit(next, "enable")
    }
    function undo() {
        if (rpc.running || dirty || !undoStack.length) return
        var stack = undoStack.slice()
        var entry = stack.pop()
        undoStack = stack
        request = {kind: "undo", config: entry.config, selection: entry.selection}
        send({action: "save", config: entry.config})
    }
    function reselect(selection) {
        var i = profiles.findIndex(function(p) { return ProfileModel.profileKey(p) === selection })
        if (i >= 0) selectProfile(i)
        else openCurrent()
    }
    function finishRequest(result) {
        var done = request
        request = null
        if (!done) return
        if (result.ok) {
            config = clone(done.config)
            if (done.kind === "apply") {
                profileIndex = profiles.findIndex(function(p) { return ProfileModel.profileKey(p) === done.selection })
                savedDraft = done.draft
                if (!dirty) draft = clone(done.draft)
            } else if (done.kind !== "enable") reselect(done.selection || "")
            message = done.kind === "remove" ? "Profile removed" : done.kind === "undo" ? "Undone" : ""
            state.reload()
        } else {
            message = result.error || "Could not apply changes"
            if (done.kind !== "undo") undoStack = undoStack.slice(0, -1)
            // The service restored the previous settings; show them again.
            if (done.kind === "apply") {
                applyTimer.stop()
                dirty = false
                draft = savedDraft ? clone(savedDraft) : null
            }
        }
        if (dirty) apply()
    }
    function readState() {
        try {
            snapshot = JSON.parse(state.text())
        } catch(e) { message = "Waiting for Edge Strip service…"; return }
        if (dirty || rpc.running || applyTimer.running) return
        if (JSON.stringify(snapshot.config) !== JSON.stringify(config)) {
            undoStack = []  // Changed outside the panel; old undo steps no longer apply.
            config = clone(snapshot.config)
        }
        if (openPending) {
            openPending = false
            openCurrent()
        } else if (profileIndex >= 0 || (draft && draft.group)) {
            var shown = message
            reselect(ProfileModel.profileKey(savedDraft || draft))
            message = shown
        } else if (!draft) openCurrent()
    }
    Timer {
        id: applyTimer
        interval: 350
        onTriggered: root.apply()
    }
    FileView {
        id: state
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/omarchy-edge-strip/state.json"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.readState()
    }
    Process {
        id: rpc
        property string payload: ""
        stdinEnabled: true
        onStarted: {
            write(payload + "\n")
            payload = ""
        }
        stdout: StdioCollector { onStreamFinished: root.requestResult = text }
        onExited: {
            var result
            try {
                result = JSON.parse(root.requestResult)
            } catch(e) { result = {ok: false, error: "Service unavailable. Check installation or restart the shell."} }
            root.finishRequest(result)
        }
    }
    onOpenedChanged: if (opened) {
        // Show the current workspace right away, then again once fresh state arrives.
        openPending = true
        if (!dirty && !rpc.running && snapshot.config) openCurrent()
        state.reload()
    }
    Ui.BarIconButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        iconComponent: Component {
            EdgeIcon { ink: button.active && button.useActiveColor ? button.activeColor : button.foreground }
        }
        tooltipText: "Edge Strip"
        active: root.opened
        onPressed: root.toggle()
    }
    // A work-area frame with two solid app tiles docked on its right edge.
    component EdgeIcon: Item {
        property color ink: Commons.Color.foreground
        Rectangle {
            anchors.fill: parent
            anchors.margins: Math.max(1, parent.width * 0.06)
            color: "transparent"
            radius: width * 0.12
            border.color: parent.ink
            border.width: Math.max(1, parent.width * 0.075)
        }
        Repeater {
            model: [0.21, 0.54]
            Rectangle {
                required property real modelData
                x: parent.width * 0.6
                y: parent.height * modelData
                width: parent.width * 0.21
                height: parent.height * 0.25
                radius: Math.max(1, parent.width * 0.04)
                color: parent.ink
            }
        }
    }
    component Caption: Text {
        color: Commons.Color.foreground
        font.family: Style.font.family
        font.pixelSize: Style.font.body
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
    component Action: Ui.Button {
        focusable: true
        bordered: true
        opacity: enabled ? 1 : 0.4
    }
    component IconAction: Ui.PanelActionButton {
        focusable: true
        opacity: enabled ? 1 : 0.4
    }
    Ui.KeyboardPanel {
        id: panel
        anchorItem: button
        owner: root
        bar: root.bar
        open: root.opened
        // Fit the content, capped for long window titles. The floor keeps the header
        // subtitle and profile picker whole, since PanelHero reports no implicit width.
        contentWidth: panel.fittedContentWidth(Math.max(Style.space(320), Math.ceil(body.implicitWidth + scrollArea.effectiveScrollBarWidth)), Style.space(460))
        contentHeight: panel.fittedContentHeight(body.implicitHeight + footer.implicitHeight + Style.space(16), Style.space(880))
        focusTarget: form
        ColumnLayout {
            id: form
            anchors.fill: parent
            spacing: Style.space(10)
            focus: true
            Keys.onEscapePressed: root.close()
            ScrollView {
                id: scrollArea
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                // Keep keyboard-focused form controls inside the scroll viewport.
                Connections {
                    target: form.Window.window
                    function onActiveFocusItemChanged() {
                        var item = form.Window.window.activeFocusItem
                        if (!item) return
                        var ancestor = item
                        while (ancestor && ancestor !== body) ancestor = ancestor.parent
                        if (!ancestor) return
                        var y = item.mapToItem(body, 0, 0).y
                        var flick = scrollArea.contentItem
                        var margin = Style.space(8)
                        if (y < flick.contentY + margin) flick.contentY = Math.max(0, y - margin)
                        else if (y + item.height > flick.contentY + scrollArea.availableHeight - margin)
                            flick.contentY = Math.min(Math.max(0, body.height - scrollArea.availableHeight), y + item.height - scrollArea.availableHeight + margin)
                    }
                }
                ColumnLayout {
                    id: body
                    width: scrollArea.availableWidth
                    spacing: Style.space(10)
                    Ui.PanelHero {
                        Layout.fillWidth: true
                        title: "Edge Strip"
                        meta: root.config.enabled ? "Apps beside your layout" : "Paused"
                        iconComponent: Component {
                            EdgeIcon { implicitWidth: Style.font.display; implicitHeight: Style.font.display }
                        }
                        trailingControl: Component {
                            Ui.ToggleSwitch {
                                checked: root.config.enabled
                                enabled: !rpc.running && !root.dirty
                                opacity: enabled ? 1 : 0.5
                                activeFocusOnTab: true
                                hasCursor: activeFocus
                                Accessible.name: "Enable Edge Strip"
                                Keys.onSpacePressed: toggled()
                                Keys.onReturnPressed: toggled()
                                onToggled: root.setEnabled(!checked)
                            }
                        }
                    }
                    Ui.PanelSeparator { Layout.fillWidth: true }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Style.spacing.controlGap
                        Ui.PanelSectionHeader { text: "PROFILE"; Layout.fillWidth: true }
                        Ui.Dropdown {
                            visible: root.profiles.length > 0
                            Layout.preferredWidth: Style.space(220)
                            showLabel: false
                            value: root.profileIndex >= 0 ? String(root.profileIndex) : "here"
                            options: (root.profileIndex >= 0 ? [] : [{value: "here", label: "This workspace (new)"}])
                                .concat(root.profileLabels.map(function(label, i) { return {value: String(i), label: label} }))
                            enabled: !rpc.running && !root.dirty
                            onChanged: function(value) { if (value !== "here") root.selectProfile(Number(value)) }
                        }
                    }
                    ColumnLayout {
                        visible: root.draft !== null
                        Layout.fillWidth: true
                        spacing: Style.space(10)
                        ColumnLayout {
                            visible: root.monitors.length > 1
                            Layout.fillWidth: true
                            spacing: Style.spacing.controlGap
                            Caption { text: "Monitor"; font.pixelSize: Style.font.bodySmall; opacity: 0.65 }
                            Flow {
                                Layout.fillWidth: true
                                spacing: Style.space(5)
                                Repeater {
                                    model: root.monitors
                                    delegate: Action {
                                        required property var modelData
                                        text: modelData.name
                                        tooltipText: modelData.description || modelData.name
                                        horizontalPadding: Style.space(9)
                                        selected: root.draft !== null && root.draft.monitor === modelData.name
                                        onClicked: if (!selected) root.chooseMonitor(modelData.name)
                                    }
                                }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Style.spacing.controlGap
                            Caption { text: "Workspaces"; font.pixelSize: Style.font.bodySmall; opacity: 0.65 }
                            Flow {
                                Layout.fillWidth: true
                                spacing: Style.space(5)
                                Repeater {
                                    model: root.workspaceOptions
                                    delegate: Action {
                                        id: workspaceChoice
                                        required property var modelData
                                        text: modelData.label
                                        tooltipText: modelData.value === "*" ? "All workspaces, including future ones" : "Workspace " + modelData.label
                                        horizontalPadding: Style.space(9)
                                        implicitWidth: Math.max(Style.space(31), implicitContentWidth)
                                        readonly property real implicitContentWidth: labelMetrics.width + horizontalPadding * 2 + Style.space(4)
                                        TextMetrics { id: labelMetrics; font.family: Style.font.family; font.pixelSize: Style.font.body; text: workspaceChoice.text }
                                        selected: root.draft !== null && root.draft.workspaces.indexOf(modelData.value) >= 0
                                        onClicked: root.chooseWorkspace(modelData.value)
                                    }
                                }
                            }
                        }
                        RowLayout {
                            visible: root.canCustomizeHere
                            Layout.fillWidth: true
                            spacing: Style.spacing.controlGap
                            Caption {
                                Layout.fillWidth: true
                                text: "Workspace " + ProfileModel.workspaceLabel(root.hereWorkspace) + " uses this profile."
                                font.pixelSize: Style.font.caption
                                opacity: 0.7
                            }
                            Action {
                                text: "Customize " + ProfileModel.workspaceLabel(root.hereWorkspace)
                                tooltipText: "Give this workspace its own strip, or none"
                                enabled: !rpc.running
                                onClicked: root.customizeHere()
                            }
                        }
                        RowLayout {
                            // Only meaningful as an override of an All workspaces profile.
                            visible: !root.draftIsAll && (root.hasAllProfile || (root.draft !== null && !root.draft.enabled))
                            Layout.fillWidth: true
                            spacing: Style.space(5)
                            Caption { text: "Strip"; font.pixelSize: Style.font.bodySmall; opacity: 0.65; Layout.fillWidth: true }
                            Ui.ToggleSwitch {
                                checked: root.draft !== null && root.draft.enabled
                                activeFocusOnTab: true
                                hasCursor: activeFocus
                                Accessible.name: "Strip on this workspace"
                                Keys.onSpacePressed: toggled()
                                Keys.onReturnPressed: toggled()
                                onToggled: if (root.draft !== null) root.edit("enabled", !checked)
                            }
                        }
                        ColumnLayout {
                            visible: root.draft !== null && root.draft.enabled
                            Layout.fillWidth: true
                            spacing: Style.space(10)
                            Ui.PanelSeparator { Layout.fillWidth: true }
                            Ui.PanelSectionHeader { text: "LAYOUT" }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Style.space(10)
                                RowLayout {
                                    spacing: Style.space(5)
                                    Action { text: "L"; tooltipText: "Strip on the left"; selected: root.draft !== null && root.draft.side === "left"; onClicked: if (!selected) root.edit("side", "left") }
                                    Action { text: "R"; tooltipText: "Strip on the right"; selected: root.draft !== null && root.draft.side === "right"; onClicked: if (!selected) root.edit("side", "right") }
                                }
                                // The strip is resized by scrolling over the preview below.
                                Caption {
                                    Layout.fillWidth: true
                                    text: root.widthHint()
                                    font.pixelSize: Style.font.bodySmall
                                    opacity: 0.65
                                    elide: Text.ElideRight
                                    wrapMode: Text.NoWrap
                                }
                            }
                            Ui.BorderSurface {
                                id: preview
                                Layout.fillWidth: true
                                Layout.preferredHeight: Style.space(84)
                                color: "transparent"
                                borderSpec: Border.controlSpec(activeFocus ? "focus" : "normal", Commons.Color.foreground, Commons.Color.accent)
                                radius: Style.cornerRadius
                                // Drawn at the width on screen: apps can keep the strip wider than the setting.
                                readonly property real shownWidth: Math.max(root.draft ? root.draft.width : 20, root.appMinimum())
                                readonly property real stripWidth: (width - Style.space(12)) * shownWidth / 100
                                readonly property bool onLeft: root.draft && root.draft.side === "left"
                                activeFocusOnTab: true
                                Accessible.name: "Strip width, scroll or use arrow keys to resize"
                                Keys.onLeftPressed: root.stepWidth(-1)
                                Keys.onRightPressed: root.stepWidth(1)
                                Keys.onUpPressed: root.stepWidth(1)
                                Keys.onDownPressed: root.stepWidth(-1)
                                // Click either half of the preview to move the strip there;
                                // scroll over it to resize the strip.
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: function(mouse) {
                                        var side = mouse.x < preview.width / 2 ? "left" : "right"
                                        if (root.draft && root.draft.side !== side) root.edit("side", side)
                                    }
                                    onWheel: function(wheel) {
                                        var delta = wheel.angleDelta.y || -wheel.angleDelta.x
                                        root.scrollWidth(wheel.inverted ? -delta : delta)
                                        wheel.accepted = true
                                    }
                                }
                                Rectangle {
                                    x: Style.space(6)
                                    y: Style.space(6)
                                    width: preview.width - Style.space(12)
                                    height: Style.space(5)
                                    color: Commons.Color.foreground; opacity: 0.5
                                }
                                Caption {
                                    x: Style.space(6) + (preview.onLeft ? preview.stripWidth : 0)
                                    y: Style.space(18)
                                    width: preview.width - preview.stripWidth - Style.space(12)
                                    height: preview.height - Style.space(24)
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Layout · " + (100 - preview.shownWidth) + "%"
                                    font.pixelSize: Style.font.caption
                                    opacity: 0.65
                                }
                                Column {
                                    x: preview.onLeft ? Style.space(6) : preview.width - preview.stripWidth - Style.space(6)
                                    y: Style.space(18)
                                    width: preview.stripWidth
                                    spacing: Style.space(3)
                                    readonly property var slots: root.draft && root.draft.slots.length ? root.draft.slots : [{label:"Apps", weight:1}]
                                    readonly property real total: slots.reduce(function(sum, s) { return sum + s.weight }, 0)
                                    Repeater {
                                        model: parent.slots
                                        Rectangle {
                                            required property var modelData
                                            width: parent.width
                                            height: (preview.height - Style.space(24) - (parent.slots.length - 1) * parent.spacing) * modelData.weight / parent.total
                                            color: Style.selectedFillFor(Commons.Color.foreground, Commons.Color.accent)
                                            radius: Style.cornerRadius
                                            Caption { anchors.fill: parent; anchors.margins: Style.space(3); text: root.appName(modelData.class) || modelData.label; font.pixelSize: Style.font.caption; elide: Text.ElideRight; wrapMode: Text.NoWrap; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                        }
                                    }
                                }
                            }
                            Ui.PanelSeparator { Layout.fillWidth: true }
                            RowLayout {
                                Layout.fillWidth: true
                                Ui.PanelSectionHeader { text: "APPS · TOP TO BOTTOM"; Layout.fillWidth: true }
                                Caption { text: "Height share"; font.pixelSize: Style.font.caption; opacity: 0.6 }
                            }
                            Repeater {
                                model: root.draft ? root.draft.slots : []
                                delegate: RowLayout {
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    spacing: Style.spacing.controlGap
                                    Caption { text: ProfileModel.slotLabel(modelData, root.appName, root.draft ? root.draft.slots : []); Layout.fillWidth: true; elide: Text.ElideRight; wrapMode: Text.NoWrap }
                                    Ui.Dropdown {
                                        showLabel: false
                                        Layout.preferredWidth: Style.space(70)
                                        value: String(modelData.weight)
                                        options: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]
                                        onChanged: function(value) { root.setWeight(index, Number(value)) }
                                    }
                                    IconAction { iconText: "↑"; tooltipText: "Move up"; enabled: index > 0; onClicked: root.slotAction(index, "up") }
                                    IconAction { iconText: "↓"; tooltipText: "Move down"; enabled: index < root.draft.slots.length - 1; onClicked: root.slotAction(index, "down") }
                                    IconAction { iconText: "×"; tooltipText: "Remove app"; onClicked: root.slotAction(index, "remove") }
                                }
                            }
                            WindowPicker {
                                id: windowPicker
                                Layout.fillWidth: true
                                showLabel: false
                                triggerLabel: "+ Add an open window"
                                placeholderText: "Search apps and window titles…"
                                emptyText: "No other open windows"
                                options: root.pickableWindows.map(function(c) { return {value:root.windowKey(c), label:c.title || root.appName(c.class), description:root.appName(c.class)} })
                                enabled: root.draft !== null && root.draft.slots.length < 6
                                onChanged: function(selectedWindow) {
                                    root.addWindow(selectedWindow)
                                    // This is an add action, not a persistent selection.
                                    // A closed window otherwise exposes its raw key.
                                    windowPicker.value = ""
                                }
                            }
                        }
                    }
                }
            }
            ColumnLayout {
                id: footer
                Layout.fillWidth: true
                spacing: Style.space(10)
                Ui.PanelSeparator { Layout.fillWidth: true }
                RowLayout {
                    Layout.fillWidth: true
                    IconAction { iconText: "󰆴"; tooltipText: "Remove profile"; visible: root.profileIndex >= 0; enabled: !rpc.running && !root.dirty; onClicked: root.removeProfile() }
                    Caption {
                        Layout.fillWidth: true
                        text: root.dirty || rpc.running ? "Applying…" : (root.message || root.snapshot.error || "Changes apply as you edit")
                        opacity: root.message || root.snapshot.error ? 1 : 0.6
                        font.pixelSize: Style.font.caption
                    }
                    Action { text: "Undo"; enabled: root.undoStack.length > 0 && !root.dirty && !rpc.running; onClicked: root.undo() }
                }
            }
        }
    }
}
