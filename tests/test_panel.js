// Exercise the panel's actual profile-editing functions without a running desktop.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const ProfileModel = require('../ProfileModel.js');
const qml = fs.readFileSync(__dirname + '/../Panel.qml', 'utf8');

const FUNCTIONS = ['selectProfile','currentWorkspace','openCurrent','customizeHere','baseConfig','change','edit',
  'stepWidth','scrollWidth','appMinimum','widthHint','chooseMonitor','chooseWorkspace','windowKey','addWindow','slotAction','setWeight','submit','apply','removeProfile',
  'setEnabled','undo','reselect','finishRequest','readState'];

function panel(config, snapshot) {
  const context = {config, draft:null, savedDraft:null, profileIndex:-1, dirty:false, message:'',
                   openPending:false, request:null, undoStack:[], wheelRemainder:0, workspaceBlocks:{}, requests:[], snapshot: snapshot || {}};
  context.root = context;
  context.ProfileModel = ProfileModel;
  context.clone = ProfileModel.clone;
  context.rpc = {running: false};
  context.applyTimer = {running:false, restart() { this.running = true }, stop() { this.running = false }};
  context.state = {reload() {}, text: () => JSON.stringify(context.snapshot)};
  context.send = data => { context.requests.push(data); context.rpc.running = true; };
  vm.createContext(context);
  for (const name of FUNCTIONS) {
    const start = qml.indexOf('    function ' + name + '(');
    assert.ok(start >= 0, name);
    const end = qml.indexOf('\n    }', start) + 6;
    vm.runInContext(qml.slice(start, end), context);
  }
  Object.defineProperty(context, 'profiles', {get: () => ProfileModel.groupedProfiles(context.config)});
  Object.defineProperty(context, 'focusedMonitor', {get: () => (context.snapshot.monitors || [])[0] || null});
  Object.defineProperty(context, 'hereWorkspace', {get: () => context.currentWorkspace(context.focusedMonitor)});
  Object.defineProperty(context, 'draftIsAll', {get: () => !!context.draft && context.draft.workspaces.includes('*')});
  Object.defineProperty(context, 'canCustomizeHere', {get: () => context.draftIsAll &&
    ProfileModel.profileFor(context.profiles, context.focusedMonitor.name, context.hereWorkspace) === context.profileIndex});
  // Finish the running request as the service would.
  context.reply = result => { context.rpc.running = false; context.finishRequest(result); };
  context.last = () => context.requests[context.requests.length - 1];
  return context;
}

const monitorOn = ws => ({name:'DP-1', focused:true, activeWorkspace:{id:ws, name:String(ws)}});
const empty = () => ({version:1, enabled:true, profiles:[]});

// Opening shows a blank profile for the current workspace; nothing is saved until an edit.
let c = panel(empty(), {monitors:[monitorOn(3)]});
c.openCurrent();
assert.equal(c.profileIndex, -1);
assert.deepEqual(c.draft.workspaces, ['3']);
assert.equal(c.requests.length, 0);

// Edits apply live and record undo steps.
c.edit('width', 30);
assert.equal(c.dirty, true);
assert.equal(c.applyTimer.running, true);
c.apply();
assert.equal(c.dirty, false);
assert.equal(c.last().config.profiles[0].width, 30);
assert.equal(c.undoStack.length, 1);
c.reply({ok:true});
assert.equal(c.profileIndex, 0);
assert.ok(c.draft.group, 'saved draft knows its group');

// An edit made while a change is applying builds on the saved IDs and is applied next.
c.edit('side', 'left');
c.apply();
c.edit('width', 35);
c.apply();  // Still running: waits.
assert.equal(c.requests.length, 2);
c.reply({ok:true});
assert.equal(c.requests.length, 3);
assert.equal(c.last().config.profiles.length, 1);
assert.equal(c.last().config.profiles[0].side, 'left');
assert.equal(c.last().config.profiles[0].width, 35);
c.reply({ok:true});
assert.equal(c.undoStack.length, 3);

// A rejected change shows the error and the last applied settings.
c.edit('width', 40);
c.apply();
c.reply({ok:false, error:'Reservation timed out'});
assert.equal(c.message, 'Reservation timed out');
assert.equal(c.draft.width, 35);
assert.equal(c.dirty, false);
assert.equal(c.undoStack.length, 3);

// Undo restores the previous configuration.
c.undo();
assert.equal(c.last().config.profiles[0].width, 30);
c.reply({ok:true});
assert.equal(c.draft.width, 30);
assert.equal(c.draft.side, 'left');
assert.equal(c.message, 'Undone');
c.undo(); c.reply({ok:true});
assert.equal(c.draft.side, 'right');
c.undo(); c.reply({ok:true});
assert.equal(c.config.profiles.length, 0);
assert.equal(c.profileIndex, -1);
assert.deepEqual(c.draft.workspaces, ['3']);
assert.equal(c.undoStack.length, 0);
console.log('Live apply, queued edits, failure recovery and undo passed');

// Workspace chips: All is exclusive and the last workspace cannot be unselected.
c.chooseWorkspace('3');
assert.match(c.message, /at least one/);
assert.deepEqual(c.draft.workspaces, ['3']);
c.chooseWorkspace('4');
assert.deepEqual(c.draft.workspaces, ['3', '4']);
c.chooseWorkspace('*');
assert.deepEqual(c.draft.workspaces, ['*']);
c.chooseWorkspace('2');
assert.deepEqual(c.draft.workspaces, ['2']);
c.apply(); c.reply({ok:true});

// Conflicting workspaces are refused before anything is applied.
c.config.profiles.push({monitor:'DP-1', workspace:'5', enabled:true, side:'right', width:20, slots:[]});
const before = c.requests.length;
c.chooseWorkspace('5');
assert.match(c.message, /already has a profile/);
assert.deepEqual(c.draft.workspaces, ['2']);
assert.equal(c.requests.length, before);

// Removing a profile is applied at once and can be undone.
c.removeProfile();
assert.ok(!c.last().config.profiles.some(p => p.workspace === '2'));
c.reply({ok:true});
assert.equal(c.message, 'Profile removed');
c.undo();
c.reply({ok:true});
assert.ok(c.config.profiles.some(p => p.workspace === '2'));
console.log('Workspace chips, conflicts and undoable removal passed');

// An All workspaces profile is shown where no own profile exists, and can be customized.
c = panel({version:1, enabled:true, profiles:[{monitor:'DP-1', workspace:'*', enabled:true, side:'left', width:25,
  group:'g', slots:[{id:'s1', class:'chat', label:'Chat', weight:2}]}]}, {monitors:[monitorOn(4)]});
c.openCurrent();
assert.equal(c.profileIndex, 0);
assert.equal(c.canCustomizeHere, true);
c.customizeHere();
const custom = c.last().config.profiles.find(p => p.workspace === '4');
assert.equal(custom.side, 'left');
assert.equal(custom.slots[0].class, 'chat');
assert.notEqual(custom.slots[0].id, 's1');
c.reply({ok:true});
assert.deepEqual(c.draft.workspaces, ['4']);
c.edit('enabled', false);
c.apply();
assert.equal(c.last().config.profiles.find(p => p.workspace === '4').enabled, false);
c.reply({ok:true});

// The global switch is undoable like any other change.
c.setEnabled(false);
assert.equal(c.last().config.enabled, false);
c.reply({ok:true});
assert.equal(c.config.enabled, false);

// Changes made outside the panel clear undo history.
c.snapshot = {monitors:[monitorOn(4)], config: Object.assign(c.clone(c.config), {enabled: true})};
c.applyTimer.running = false;  // The timer already fired.
c.readState();
assert.equal(c.undoStack.length, 0);
assert.equal(c.config.enabled, true);
console.log('All-workspaces customization, overrides and external changes passed');

// Window picker: already assigned windows are hidden; labels name the app.
c = panel(empty(), {monitors:[monitorOn(1)]});
c.openCurrent();
c.windows = [
  {class: 'kitty', title: 'Cliamp', stableId: '11', address: '0x11'},
  {class: 'kitty', title: 'Nvim', stableId: '12', address: '0x12'},
  {class: 'kitty', title: '', stableId: '13', address: '0x13'}
];
const selectedKeys = c.windows.map(w => c.windowKey(w));
c.windows.reverse(); // Snapshot order can change while the picker is open.
selectedKeys.forEach(key => { c.addWindow(key); });
assert.equal(c.draft.slots.map(s => s.label).join(','), 'Cliamp,Nvim,kitty');
assert.equal(c.draft.slots.map(s => s.preferred).join(','), '11,12,13');
assert.equal(c.draft.slots[0].windowTitle, 'Cliamp');
assert.deepEqual(c.draft.slots.map(s => ProfileModel.slotLabel(s, null, c.draft.slots)), ['kitty · Cliamp', 'kitty · Nvim', 'kitty']);
assert.equal(ProfileModel.availableWindows(c.windows, c.draft, {}).length, 0);
const others = [{class:'chat', stableId:'20', address:'0x20'}, {class:'mail', stableId:'21', address:'0x21'}];
assert.deepEqual(ProfileModel.availableWindows(others, c.draft, {slot_x:'0x21'}).map(w => w.class), ['chat']);
c.windows = [];
c.addWindow(selectedKeys[0]);
assert.equal(c.draft.slots.length, 3);
assert.match(c.message, /closed/);
console.log('Window picker filtering and app labels passed');

// Execute the real sender and Process startup handler: payload must use stdin.
const t = {rpc: {running: false}, backend: '/plugin/backend.py'};
vm.createContext(t);
const sendStart = qml.indexOf('    function send(data) {');
const sendEnd = qml.indexOf('\n    }', sendStart) + 6;
t.rpc = {running: false};
t.backend = '/plugin/backend.py';
vm.runInContext(qml.slice(sendStart, sendEnd), t);
const privateRequest = {action: 'save', config: {title: 'Private title\nКиїв'}};
t.send(privateRequest);
assert.deepEqual(Array.from(t.rpc.command), ['python3', '/plugin/backend.py', 'request-stdin']);
assert.equal(t.rpc.payload, JSON.stringify(privateRequest));
const rpcBlock = qml.slice(qml.indexOf('        id: rpc'));
assert.match(rpcBlock, /stdinEnabled: true/);
t.payload = t.rpc.payload;
t.write = data => { t.pipeData = data; };
vm.runInContext(rpcBlock.match(/onStarted: \{([\s\S]*?)\n        \}/)[1], t);
assert.equal(t.pipeData, JSON.stringify(privateRequest) + '\n');
assert.equal(t.payload, '');
console.log('Private panel requests use stdin, not command-line arguments');

// Slot IDs survive workspace additions/removals, app reordering and weight edits.
let config = {version:1, enabled:true, profiles:[{
  monitor:'DP-1', workspace:'1', enabled:true, side:'right', width:20,
  slots:[{id:'first', class:'chat', weight:1}, {id:'second', class:'browser', weight:1}]
}]};
let draft = ProfileModel.groupedProfiles(config)[0];
draft.workspaces.push('2');
config = ProfileModel.saveProfile(config, draft, false).config;
const original = JSON.parse(JSON.stringify(config));
const idsByWorkspace = Object.fromEntries(config.profiles.map(p => [p.workspace, p.slots.map(s=>s.id)]));
assert.deepEqual(idsByWorkspace['1'], ['first','second']);
assert.equal(new Set(config.profiles.flatMap(p=>p.slots.map(s=>s.id))).size, 4);
draft = ProfileModel.groupedProfiles(config)[0];
draft.slots.reverse();
draft.slots[0].weight = 3;
draft.workspaces = ['2','1','3'];
config = ProfileModel.saveProfile(config, draft, false).config;
for (const p of config.profiles.filter(p=>p.workspace!=='3')) {
  assert.deepEqual(p.slots.map(s=>s.id), idsByWorkspace[p.workspace].slice().reverse());
}
assert.equal(new Set(config.profiles.flatMap(p=>p.slots.map(s=>s.id))).size, 6);
assert.ok(config.profiles.every(p=>p.slots.every(s=>!('sourceIds' in s))));
assert.equal(original.profiles[0].slots[0].weight, 1);
draft = ProfileModel.groupedProfiles(config)[0];
draft.workspaces = ['2'];
const reduced = ProfileModel.saveProfile(config, draft, false).config;
assert.deepEqual(reduced.profiles[0].slots.map(s=>s.id), idsByWorkspace['2'].slice().reverse());
console.log('Stable slot IDs passed');

// Workspace chips follow Omarchy's per-monitor blocks: DP-2 on block 2 owns 21-30, shown as 1-10.
const blocks = ProfileModel.parseBlocks('0\t\tLaptop panel\n2\tDP-2\tLG 34GP950G\n');
assert.equal(ProfileModel.monitorBlock(blocks, {name:'DP-2', activeWorkspace:{id:21}}), 2);
assert.equal(ProfileModel.monitorBlock({}, {name:'HDMI-A-1', activeWorkspace:{id:14}}), 1);
assert.equal(ProfileModel.monitorBlock({}, {name:'eDP-1', activeWorkspace:{id:-98}}), 0);
const chips = ProfileModel.workspaceChoices(2, [{id:21}, {id:27}, {id:3}, {id:-98}], ['21', 'name:mail']);
assert.deepEqual(chips.map(c => c.value), ['21','22','23','24','25','27','name:mail','*']);
assert.deepEqual(chips.map(c => c.label), ['1','2','3','4','5','7','mail','All']);
assert.deepEqual(ProfileModel.workspaceChoices(0, [], []).map(c => c.label), ['1','2','3','4','5','All']);
assert.equal(ProfileModel.workspaceLabel('30'), '10');

// Friendly app names replace raw classes, without repeating a title that matches.
const names = {'org.telegram.desktop':'Telegram'};
const appName = cls => names[cls] || cls;
assert.equal(ProfileModel.slotLabel({class:'org.telegram.desktop', label:'Telegram'}, appName), 'Telegram');
assert.equal(ProfileModel.slotLabel({class:'org.telegram.desktop', label:'Saved Messages'}, appName), 'Telegram');
assert.equal(ProfileModel.slotLabel({class:'org.telegram.desktop', label:'org.telegram.desktop'}, appName), 'Telegram');
assert.equal(ProfileModel.slotLabel({class:'kitty', label:'Nvim'}, appName), 'kitty');
// Only apps that appear twice keep their window title, to tell them apart.
const mixed = [{class:'org.telegram.desktop', label:'General'}, {class:'discord', label:'Friends - Discord'},
               {class:'kitty', label:'Nvim'}, {class:'kitty', label:'Cliamp'}];
assert.deepEqual(mixed.map(s => ProfileModel.slotLabel(s, appName, mixed)),
                 ['Telegram', 'discord', 'kitty · Nvim', 'kitty · Cliamp']);

// Scrolling over the preview resizes the strip: one wheel notch is 1%, within 10-45%.
c = panel(empty(), {monitors:[monitorOn(1)]});
c.openCurrent();
c.scrollWidth(120);
assert.equal(c.draft.width, 21);
c.scrollWidth(-360);
assert.equal(c.draft.width, 18);
// Touchpad deltas add up to a notch; reversing direction starts over.
c.scrollWidth(60); c.scrollWidth(50);
assert.equal(c.draft.width, 18);
c.scrollWidth(10);
assert.equal(c.draft.width, 19);
c.scrollWidth(100); c.scrollWidth(-100);
assert.equal(c.draft.width, 19);
c.scrollWidth(120 * 40);
assert.equal(c.draft.width, 45);
c.stepWidth(-50);
assert.equal(c.draft.width, 10);
c.stepWidth(-1);
assert.equal(c.draft.width, 10);
console.log('Scroll resizing passed');

// The hint shows the limits and when an app keeps the strip wider than the setting.
c = panel(empty(), {monitors:[monitorOn(1)]});
c.openCurrent();
assert.equal(c.widthHint(), 'Scroll preview to resize · 20%');
c.stepWidth(-20);
assert.equal(c.widthHint(), 'Scroll preview to resize · 10% (smallest)');
c.stepWidth(50);
assert.equal(c.widthHint(), 'Scroll preview to resize · 45% (largest)');
c.stepWidth(-30);
c.draft.slots = [{id:'a', sourceIds:{'1':'a', '2':'b'}}];
c.snapshot.minimums = {b: 23};
assert.equal(c.appMinimum(), 23);
assert.equal(c.widthHint(), 'Scroll preview to resize · 15%, apps need 23%');
c.stepWidth(10);
assert.equal(c.widthHint(), 'Scroll preview to resize · 25%');
console.log('Width hint passed');

// Changing monitor keeps the workspace numbers shown, in the other monitor's block.
c = panel(empty(), {monitors:[monitorOn(3), {name:'DP-2', activeWorkspace:{id:11, name:'11'}}]});
c.workspaceBlocks = {'DP-1': 0, 'DP-2': 1};
c.openCurrent();
c.chooseMonitor('DP-2');
assert.equal(c.draft.monitor, 'DP-2');
assert.deepEqual([...c.draft.workspaces], ['13']);
c.chooseMonitor('DP-1');
assert.deepEqual([...c.draft.workspaces], ['3']);
assert.deepEqual(ProfileModel.workspacesOn({'DP-2': 1}, 'DP-2', ['*']), ['*']);
assert.deepEqual(ProfileModel.workspacesOn({'DP-2': 1}, 'DP-2', ['name:mail', '10', '20']), ['name:mail', '20']);
assert.deepEqual(ProfileModel.workspacesOn({}, 'DP-2', ['3']), ['3']);
console.log('Monitor changes keep workspace numbers passed');
