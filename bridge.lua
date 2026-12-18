-- Load only while Omarchy has this plugin enabled. Disabling it reloads
-- Hyprland, and this check then leaves every hook below unregistered. A marker
-- in $XDG_RUNTIME_DIR tells the service whether this compositor session has
-- the bridge loaded, so enabling can reload once to bring it back.
local PLUGIN_ID = "io.github.dfrost90.edge-strip"
local getenv = os and os.getenv or function() return nil end
local runtime = getenv("XDG_RUNTIME_DIR")
local marker = runtime and (runtime .. "/omarchy-edge-strip-bridge") or nil

-- Minimal JSON reader for shell.json. Returns nil on any syntax error.
-- Objects and arrays are tagged so the enabled check can tell them apart.
local OBJECT, ARRAY = {}, {}
local function decode_json(text)
  local pos = 1
  local value
  local function space() pos = text:find("[^ \t\r\n]", pos) or (#text + 1) end
  local function str()
    local out, i = {}, pos + 1
    while true do
      local c = text:sub(i, i)
      if c == "" then error("eof") end
      if c == '"' then pos = i + 1; return table.concat(out) end
      if c == "\\" then
        local e = text:sub(i + 1, i + 1)
        local map = {['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t"}
        if map[e] then out[#out + 1] = map[e]; i = i + 2
        elseif e == "u" and text:sub(i + 2, i + 5):match("^%x%x%x%x$") then
          local code = tonumber(text:sub(i + 2, i + 5), 16)
          out[#out + 1] = code < 128 and string.char(code) or "?"; i = i + 6
        else error("escape") end
      elseif c:byte() < 32 then error("control")
      else out[#out + 1] = c; i = i + 1 end
    end
  end
  function value()
    space()
    local c = text:sub(pos, pos)
    if c == "{" then
      local obj = {[OBJECT] = true}
      pos = pos + 1; space()
      if text:sub(pos, pos) == "}" then pos = pos + 1; return obj end
      while true do
        space()
        if text:sub(pos, pos) ~= '"' then error("key") end
        local key = str(); space()
        if text:sub(pos, pos) ~= ":" then error("colon") end
        pos = pos + 1
        obj[key] = value(); space()
        local sep = text:sub(pos, pos); pos = pos + 1
        if sep == "}" then return obj end
        if sep ~= "," then error("object") end
      end
    elseif c == "[" then
      local arr = {[ARRAY] = true}
      pos = pos + 1; space()
      if text:sub(pos, pos) == "]" then pos = pos + 1; return arr end
      while true do
        arr[#arr + 1] = value(); space()
        local sep = text:sub(pos, pos); pos = pos + 1
        if sep == "]" then return arr end
        if sep ~= "," then error("array") end
      end
    elseif c == '"' then return str()
    else
      local word = text:match("^-?%d+%.?%d*[eE]?[-+]?%d*", pos) or text:match("^%a+", pos)
      if not word then error("value") end
      pos = pos + #word
      if word == "true" then return true elseif word == "false" then return false
      elseif word == "null" then return OBJECT -- any non-entry placeholder
      elseif tonumber(word) then return tonumber(word) end
      error("literal")
    end
  end
  local ok, result = pcall(function()
    local v = value(); space()
    if pos <= #text then error("trailing") end
    return v
  end)
  if ok then return result end
  return nil
end

-- Same rule as backend.plugin_enabled(): the plugin is enabled when its ID is an
-- entry (a string, or an object's "id") of the top-level "plugins" list or of a
-- section list under "bar.layout". Other mentions of the ID don't count.
-- An unreadable or invalid file keeps the bridge loaded.
local function enabled_in(shell)
  if type(shell) ~= "table" or not shell[OBJECT] then return true end
  local function is_entry(entry)
    if entry == PLUGIN_ID then return true end
    return type(entry) == "table" and entry[OBJECT] and entry.id == PLUGIN_ID
  end
  local function in_list(list)
    if type(list) ~= "table" or not list[ARRAY] then return false end
    for _, entry in ipairs(list) do
      if is_entry(entry) then return true end
    end
    return false
  end
  if in_list(shell.plugins) then return true end
  local bar = shell.bar
  local layout = type(bar) == "table" and bar[OBJECT] and bar.layout
  if type(layout) == "table" and layout[OBJECT] then
    for key, section in pairs(layout) do
      if key ~= OBJECT and in_list(section) then return true end
    end
  end
  return false
end

local function plugin_enabled()
  local config = getenv("XDG_CONFIG_HOME")
  if not config or config == "" then
    local home = getenv("HOME")
    if not home then return true end
    config = home .. "/.config"
  end
  local f = io.open(config .. "/omarchy/shell.json", "r")
  if not f then return true end -- Unreadable: keep the previous behavior.
  local text = f:read("a") or ""
  f:close()
  local shell = decode_json(text)
  if shell == nil then return true end -- Mid-write or invalid; the next reload decides.
  return enabled_in(shell)
end

local function bridge_marker_is_ours()
  if not marker then return true end
  local f = io.open(marker, "r")
  if not f then return false end
  local value = f:read("a")
  f:close()
  return value == (getenv("HYPRLAND_INSTANCE_SIGNATURE") or "")
end

if not plugin_enabled() then
  if marker and os and os.remove then os.remove(marker) end
  return
end
if marker then
  local f = io.open(marker, "w")
  if f then f:write(getenv("HYPRLAND_INSTANCE_SIGNATURE") or ""); f:close() end
end

-- Notify the controller when bar reservations or output geometry change.
-- Side reservations belong to Service.qml's transparent layer surfaces;
-- monitor rules and the selected bar are never rewritten.
hl.on("monitor.layout_changed", function()
  -- Stays silent if a later load found the plugin disabled.
  if bridge_marker_is_ours() then
    hl.dispatch(hl.dsp.event("edge-strip-layout"))
  end
end)

-- Directional focus can stall when a floating strip app overlaps an off-screen
-- scrolling column. Keep the configured bindings, but let scrolling select its
-- own columns while our reservation is present. Check live surfaces so disabling
-- the service restores ordinary focus without a config reload.
local original_focus = hl.dsp.focus
hl.dsp.focus = function(options)
  local original = original_focus(options)
  local direction = options.direction
  if direction ~= "l" and direction ~= "r" and direction ~= "left" and direction ~= "right" then
    return original
  end
  -- Preserve other focus selectors and their normal validation/precedence.
  for key in pairs(options) do
    if key ~= "direction" then return original end
  end
  local column_focus = hl.dsp.layout("focus " .. ((direction == "l" or direction == "left") and "l" or "r"))
  return function()
    local window = hl.get_active_window()
    local workspace = hl.get_active_special_workspace() or hl.get_active_workspace()
    local monitor = hl.get_active_monitor()
    if window and not window.floating and workspace and workspace.tiled_layout == "scrolling" and monitor then
      for _, layer in ipairs(hl.get_layers()) do
        if layer.mapped and layer.monitor and layer.monitor.name == monitor.name
            and (layer.namespace == "omarchy-edge-reserve-left" or layer.namespace == "omarchy-edge-reserve-right") then
          return hl.dispatch(column_focus)
        end
      end
    end
    return hl.dispatch(original)
  end
end

-- Omarchy 4.6 gives every floating window a titlebar (omarchy-hyprland-titlebars).
-- Strip apps float, so the controller tags them and the bar stays off them.
-- hyprbars doesn't re-check rules when tags change, so the controller also adds
-- this rule again (backend.TITLEBAR_RULE) after tagging or untagging windows;
-- that also covers a login where hyprbars loads after this file runs.
if hl.plugin and hl.plugin.hyprbars then
  hl.window_rule({ match = { tag = "oma-edge" }, ["hyprbars:no_bar"] = true })
end
