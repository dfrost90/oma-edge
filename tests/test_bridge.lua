local callback, dispatched
-- Hermetic environment: a temporary config and runtime directory.
local tmp = os.tmpname(); os.remove(tmp)
assert(os.execute("mkdir -p '" .. tmp .. "/config/omarchy' '" .. tmp .. "/run'"))
local env = {XDG_CONFIG_HOME = tmp .. "/config", XDG_RUNTIME_DIR = tmp .. "/run",
             HYPRLAND_INSTANCE_SIGNATURE = "session-1", HOME = tmp}
local real_getenv = os.getenv
os.getenv = function(name) return env[name] end
local function write_file(path, text) local f = assert(io.open(path, "w")); f:write(text); f:close() end
local function read_file(path) local f = io.open(path, "r"); if not f then return nil end; local t = f:read("a"); f:close(); return t end
local shell_json = tmp .. "/config/omarchy/shell.json"
local marker = tmp .. "/run/omarchy-edge-strip-bridge"
write_file(shell_json, '{"plugins":["io.github.dfrost90.edge-strip"]}')
local window = { floating = false }
local workspace = { tiled_layout = "scrolling" }
local special
local monitor = { name = "eDP-1" }
local layers = {}
hl = {
  on = function(event, cb) assert(event == "monitor.layout_changed"); callback = cb end,
  dsp = {
    event = function(name) return {event = name} end,
    focus = function(options) return {focus = options} end,
    layout = function(message) return {layout = message} end,
  },
  dispatch = function(action)
    if type(action) == "function" then return action() end
    dispatched = action
  end,
  get_active_window = function() return window end,
  get_active_workspace = function() return workspace end,
  get_active_special_workspace = function() return special end,
  get_active_monitor = function() return monitor end,
  get_layers = function() return layers end,
  monitor = function() error("must not modify monitor rules") end,
}
local original_monitor = hl.monitor
dofile("bridge.lua")
assert(hl.monitor == original_monitor)
callback()
assert(dispatched.event == "edge-strip-layout")
local right = hl.dsp.focus({direction = "r"})
local function expect_original(action)
  hl.dispatch(action or right)
  assert(dispatched.focus, "ordinary focus expected")
end
local function expect_column(action, direction)
  hl.dispatch(action or right)
  assert(dispatched.layout == "focus " .. (direction or "r"), "column navigation expected")
end
expect_original()
layers = {{namespace = "omarchy-edge-reserve-right", mapped = true, monitor = monitor}}
expect_column()
expect_column(hl.dsp.focus({direction = "left"}), "l")
expect_column(hl.dsp.focus({direction = "right"}))
expect_column(hl.dsp.focus({direction = "l"}), "l")
-- The callback uses live state, including after disabling/re-enabling the strip.
layers[1].mapped = false
expect_original()
layers[1].mapped = true
expect_column()
layers[1].monitor = {name = "DP-2"}
expect_original()
layers[1].monitor = monitor
layers[1].namespace = "another-panel"
expect_original()
layers[1].namespace = "omarchy-edge-reserve-left"
expect_column()
window.floating = true
expect_original()
window.floating = false
workspace.tiled_layout = "dwindle"
expect_original()
workspace.tiled_layout = "scrolling"
special = {tiled_layout = "master"}
expect_original()
special = nil
window = nil
expect_original()
window = {floating = false}
monitor = nil
expect_original()
monitor = {name = "eDP-1"}
for _, options in ipairs({{direction="u"}, {direction="d"}, {window="class:foot"}, {workspace="2"}, {monitor="r"}, {direction="r", window="class:foot"}}) do
  local action = hl.dsp.focus(options)
  assert(type(action) == "table", "unrelated dispatchers must retain their type")
  expect_original(action)
end

-- Loading records this compositor session in the runtime marker.
assert(read_file(marker) == "session-1")

-- A later load with the plugin disabled registers nothing and clears the marker;
-- the earlier layout hook (if the compositor kept it) goes silent.
local function reload_bridge()
  local registered = false
  local on = hl.on
  hl.on = function() registered = true end
  local focus_before = hl.dsp.focus
  dofile("bridge.lua")
  local wrapped = hl.dsp.focus ~= focus_before
  hl.on = on
  hl.dsp.focus = focus_before
  return registered or wrapped
end
write_file(shell_json, '{"plugins":["omarchy.bar"]}')
assert(not reload_bridge(), "disabled plugin must not register hooks")
assert(read_file(marker) == nil, "disabled plugin must clear the marker")
dispatched = nil
callback()
assert(dispatched == nil, "layout hook must be silent once disabled")

-- A marker from another compositor session doesn't count.
write_file(shell_json, '{"plugins":["io.github.dfrost90.edge-strip"]}')
assert(reload_bridge(), "enabled plugin registers hooks")
assert(read_file(marker) == "session-1")
callback()
assert(dispatched.event == "edge-strip-layout")
write_file(marker, "old-session")
dispatched = nil
callback()
assert(dispatched == nil)

-- An unreadable or mid-write shell.json keeps the bridge loaded.
os.remove(shell_json)
assert(reload_bridge())
write_file(shell_json, "")
assert(reload_bridge())

-- Same enabled-state rule as backend.plugin_enabled(): shared fixtures.
local listing = assert(io.popen("ls tests/fixtures/shell"))
local cases = 0
for name in listing:lines() do
  local f = assert(io.open("tests/fixtures/shell/" .. name, "r"))
  write_file(shell_json, f:read("a"))
  f:close()
  local expected = name:sub(1, 9) == "enabled--"
  assert(reload_bridge() == expected, name .. ": expected " .. (expected and "enabled" or "disabled"))
  assert((read_file(marker) ~= nil) == expected, name .. ": marker")
  cases = cases + 1
end
listing:close()
assert(cases > 10)

os.getenv = real_getenv
os.execute("rm -rf '" .. tmp .. "'")
print("Layout bridge: scoped column focus, live disable/re-enable, and ordinary focus fallbacks, enabled-state gate passed")
