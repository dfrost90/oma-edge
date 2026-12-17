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
    if (conflict) throw new Error("Workspace " + conflict.workspace.replace("name:", "") + " already has a profile. Edit that profile or unselect this workspace.")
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

function slotLabel(slot) {
    var label = slot.label || slot.class
    return slot.class && label !== slot.class ? slot.class + " · " + label : label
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
    overrideOf, toggleWorkspace, slotLabel, availableWindows, pushUndo
}
