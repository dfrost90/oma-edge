-- Load only while Omarchy has this plugin enabled. Disabling it reloads
-- Hyprland, and this check then leaves every hook below unregistered. A marker
-- in $XDG_RUNTIME_DIR tells the service whether this compositor session has
-- the bridge loaded, so enabling can reload once to bring it back.
local PLUGIN_ID = "io.github.dfrost90.edge-strip"
local getenv = os and os.getenv or function() return nil end
local runtime = getenv("XDG_RUNTIME_DIR")
local marker = runtime and (runtime .. "/omarchy-edge-strip-bridge") or nil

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
  if text == "" then return true end -- Mid-write; the next reload decides.
  return text:find('"' .. PLUGIN_ID .. '"', 1, true) ~= nil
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
-- Strip apps float, so the controller tags them and the bar stays off them. The
-- plugin reloads the config once loaded, so this pass finds it.
if hl.plugin and hl.plugin.hyprbars then
  hl.window_rule({ match = { tag = "oma-edge" }, ["hyprbars:no_bar"] = true })
end
