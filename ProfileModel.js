// Pure profile transformations, shared by the QML panel and Node tests.
function clone(value) { return JSON.parse(JSON.stringify(value)) }

var sequence = 0
function newId(prefix) { return prefix + "_" + Date.now() + "_" + (++sequence) }

function profileKey(profile) {
    return profile ? JSON.stringify([profile.monitor, profile.group ? "group" : "workspace", profile.group || profile.workspace]) : ""
}

function groupedProfiles(config) {
    var result = []
    ;(config.profiles || []).forEach(function(profile, index) {
        var item = profile.group ? result.find(function(p) {
            return p.group === profile.group && p.monitor === profile.monitor
        }) : null
        if (!item) {
            item = clone(profile)
            item.workspaces = []
            item.sourceIndices = []
            item.slots.forEach(function(slot) { slot.sourceIds = {} })
            result.push(item)
        }
        item.workspaces.push(profile.workspace)
        item.sourceIndices.push(index)
        item.slots.forEach(function(slot, i) {
            slot.sourceIds[profile.workspace] = profile.slots[i].id
        })
    })
    return result
}

// Returns the new configuration, the selection key, and the draft as it now
// exists in that configuration, so further live edits build on the saved IDs.
function saveProfile(config, draft, remove) {
    if (!remove && !draft.workspaces.length) throw new Error("Select at least one workspace.")
    var next = clone(config)
    var indices = draft.sourceIndices || []
    next.profiles = next.profiles.filter(function(p, i) {
        return draft.group ? p.group !== draft.group : indices.indexOf(i) < 0
    })
    if (remove) return {config: next, selection: "", draft: null}
    var conflict = next.profiles.find(function(p) {
        return p.monitor === draft.monitor && draft.workspaces.indexOf(p.workspace) >= 0
    })
    if (conflict) throw new Error("Workspace " + workspaceLabel(conflict.workspace) + " already has a profile. Edit that profile or unselect this workspace.")
    var group = draft.group || newId("group")
    var usedIds = new Set()
    next.profiles.forEach(function(p) { p.slots.forEach(function(s) { usedIds.add(s.id) }) })
    draft.workspaces.forEach(function(workspace) {
        var profile = clone(draft)
        profile.workspace = workspace
        profile.group = group
        delete profile.workspaces
        delete profile.sourceIndices
        profile.slots.forEach(function(slot) {
            var id = slot.sourceIds ? slot.sourceIds[workspace] : slot.id
            if (!id || usedIds.has(id)) {
                do { id = newId("slot") } while (usedIds.has(id))
            }
            slot.id = id
            usedIds.add(id)
            delete slot.sourceIds
        })
        next.profiles.push(profile)
    })
    var selection = profileKey({monitor: draft.monitor, group: group})
    var saved = groupedProfiles(next).find(function(p) { return profileKey(p) === selection }) || null
    return {config: next, selection: selection, draft: saved}
}

// The profile in effect on a monitor/workspace: its own, else All workspaces.
function profileFor(profiles, monitor, workspace) {
    var own = profiles.findIndex(function(p) { return p.monitor === monitor && p.workspaces.indexOf(workspace) >= 0 })
    if (own >= 0) return own
    return profiles.findIndex(function(p) { return p.monitor === monitor && p.workspaces.indexOf("*") >= 0 })
}

function blankProfile(monitor, workspace) {
    return {monitor: monitor, workspace: workspace, workspaces: [workspace], sourceIndices: [],
            enabled: true, side: "right", width: 20, slots: []}
}

// A workspace override that starts as a copy of the All workspaces profile.
function overrideOf(profile, workspace) {
    var copy = blankProfile(profile.monitor, workspace)
    copy.side = profile.side
    copy.width = profile.width
    copy.slots = profile.slots.map(function(slot) {
        var s = clone(slot)
        delete s.sourceIds
        s.id = newId("slot")
        return s
    })
    return copy
}

// Workspace chips: "All" is exclusive; a number while All is on starts a
// specific selection; the last specific workspace cannot be unselected.
function toggleWorkspace(workspaces, value) {
    if (value === "*") return ["*"]
    if (workspaces.indexOf("*") >= 0) return [value]
    var next = workspaces.slice()
    var i = next.indexOf(value)
    if (i >= 0) next.splice(i, 1)
    else next.push(value)
    if (!next.length) throw new Error("Select at least one workspace.")
    return next
}

// Omarchy gives each monitor a block of ten Hyprland workspaces (1-10, 11-20, ...)
// and labels them 1-10 (default/hypr/monitor-workspaces.lua). Profiles keep the
// real Hyprland ids; only what the panel shows follows Omarchy's numbering.
var BLOCK_SLOTS = 10

function blockOf(id) { return Math.floor((id - 1) / BLOCK_SLOTS) }

// ~/.local/state/omarchy/monitors/workspaces: "block<TAB>connector<TAB>identity" lines.
function parseBlocks(text) {
    var blocks = {}
    String(text || "").split("\n").forEach(function(line) {
        var f = line.split("\t")
        if (f.length >= 3 && f[1] !== "") blocks[f[1]] = parseInt(f[0], 10)
    })
    return blocks
}

function monitorBlock(blocks, monitor) {
    if (!monitor) return 0
    var block = blocks[monitor.name]
    if (block !== undefined && !isNaN(block)) return block
    var id = monitor.activeWorkspace ? monitor.activeWorkspace.id : 0
    return id > 0 ? blockOf(id) : 0
}

// The same positions (1-10) in the block of another monitor, when Omarchy lists it.
function workspacesOn(blocks, name, workspaces) {
    var block = blocks[name]
    if (block === undefined || isNaN(block)) return workspaces.slice()
    return workspaces.map(function(v) {
        return /^\d+$/.test(v) ? String(block * BLOCK_SLOTS + (Number(v) - 1) % BLOCK_SLOTS + 1) : v
    }).filter(function(v, i, arr) { return arr.indexOf(v) === i })
}

function workspaceLabel(value) {
    if (value === "*") return "All"
    if (value.indexOf("name:") === 0) return value.slice(5)
    return /^\d+$/.test(value) ? String((Number(value) - 1) % BLOCK_SLOTS + 1) : value
}

// Chips like Omarchy's Workspaces widget: the block's first five, plus any of its
// others that exist, plus whatever the draft or the focus already uses.
function workspaceChoices(block, workspaces, extras) {
    var base = block * BLOCK_SLOTS
    var values = [1, 2, 3, 4, 5].map(function(n) { return String(base + n) })
    ;(workspaces || []).forEach(function(w) {
        if (w.id > 0 && blockOf(w.id) === block) values.push(String(w.id))
    })
    ;(extras || []).forEach(function(v) { if (v !== "*") values.push(v) })
    values = values.filter(function(v, i, arr) { return arr.indexOf(v) === i })
    values.sort(function(a,b) { return /^\d+$/.test(a) && /^\d+$/.test(b) ? Number(a) - Number(b) : a.localeCompare(b) })
    return values.map(function(v) { return {value: v, label: workspaceLabel(v)} })
        .concat([{value: "*", label: "All"}])
}

// appName maps a window class to a friendly name (the desktop entry's Name).
// A slot is named by its app (Telegram, Discord). The window title is added only
// when another slot in the list has the same app, e.g. two terminals.
function slotLabel(slot, appName, slots) {
    var app = slot.class && typeof appName === "function" ? appName(slot.class) || slot.class : slot.class
    var shared = (slots || []).some(function(other) { return other !== slot && other.class === slot.class })
    var label = slot.label && slot.label !== slot.class ? slot.label : app
    return app && shared && label !== app ? app + " · " + label : app || label
}

// Open windows that are not already in this profile or another strip.
function availableWindows(windows, draft, bindings) {
    var preferred = (draft ? draft.slots : []).map(function(s) { return s.preferred }).filter(Boolean)
    var bound = Object.keys(bindings || {}).map(function(k) { return bindings[k] })
    return windows.filter(function(c) {
        return preferred.indexOf(String(c.stableId || "")) < 0 && bound.indexOf(c.address) < 0
    })
}

function pushUndo(stack, entry, limit) {
    var next = stack.concat([clone(entry)])
    return next.slice(Math.max(0, next.length - (limit || 20)))
}

if (typeof module !== "undefined") module.exports = {
    clone, newId, profileKey, groupedProfiles, saveProfile, profileFor, blankProfile,
    overrideOf, toggleWorkspace, slotLabel, availableWindows, pushUndo,
    blockOf, parseBlocks, monitorBlock, workspacesOn, workspaceLabel, workspaceChoices
}
