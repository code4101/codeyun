/** Shared client contract tests with a non-graph document and controlled transport.
 * The real JWT/SQLite/WebSocket path is tested by backend/test_object_collaboration.
 */
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const ts = require('typescript');

function fixture(initial = {}, provider = {}) {
  const storage = new Map(), tabStorage = new Map(), sockets = [], events = [];
  let working = structuredClone(initial), server = structuredClone(initial), revision = 0, editable = false, rejectLease = false, hold = false;
  const held = [], log = [], auths = [];
  const memoryStorage = data => ({
    get length() { return data.size; },
    key: index => [...data.keys()][index] ?? null,
    getItem: key => data.get(String(key)) ?? null,
    setItem: (key, value) => data.set(String(key), String(value)),
    removeItem: key => data.delete(String(key)),
    clear: () => data.clear(),
  });
  const storageAPI = memoryStorage(storage), sessionStorageAPI = memoryStorage(tabStorage);
  class Socket {
    static OPEN = 1;
    readyState = 1;
    constructor() { sockets.push(this); queueMicrotask(() => this.onopen?.()); }
    deliver(value) { queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(value) })); }
    send(value) {
      const m = JSON.parse(value);
      if (m.type === 'auth') {
        auths.push(m);
        const tail = log.filter(e => e.revision > m.since);
        const contiguous = provider.incrementalJoin && m.since !== undefined && tail.every((e, i) => e.revision === m.since + i + 1) && m.since + tail.length === revision;
        this.deliver(contiguous ? { type: 'joined', peerId: 'fixture', revision, resumed: true, operations: tail, accepted: [] }
          : { type: 'joined', peerId: 'fixture', revision, objects: server, accepted: [] });
      }
      if (m.type === 'acquire') this.deliver(rejectLease ? { type: 'error', id: m.id, code: 423, detail: '他人正在编辑' } :
        { type: 'locked', id: m.id, tokens: Object.fromEntries(m.objects.map(key => [key, 'lease'])) });
      if (m.type === 'commit') {
        // Like the server: a field patch is checked per field and stored as a whole change.
        m.changes = m.changes.map(c => {
          if (!('patch' in c)) return c;
          const before = server[c.id];
          for (const [key, value] of Object.entries(c.base)) assert.deepEqual(before[key] ?? null, value);
          const after = { ...before, ...c.patch }; for (const key of c.unset) delete after[key];
          return { id: c.id, before, after };
        });
        for (const c of m.changes) {
          assert.deepEqual(server[c.id] ?? null, c.before);
          if (c.after === null) delete server[c.id]; else server[c.id] = c.after;
        }
        const ack = { type: 'commit', id: m.id, mutationId: m.mutationId, revision: ++revision, changes: m.changes };
        log.push({ revision, mutationId: m.mutationId, changes: m.changes });
        if (hold) held.push(() => this.deliver(ack)); else this.deliver(ack);
      }
      if (m.type === 'renew') this.deliver({type: 'renewed', id: m.id, tokens: m.tokens});
    }
    close() { this.readyState = 3; queueMicrotask(() => this.onclose?.()); }
  }
  const context = { console, structuredClone, crypto, setTimeout, clearTimeout, setInterval, clearInterval,
    sessionStorage: sessionStorageAPI, localStorage: storageAPI,
    navigator: {onLine: true}, window: new EventTarget(), WebSocket: Socket };
  function load(name, dependencies = {}) {
    const file = path.resolve(__dirname, '../src/features/collaboration', name);
    const source = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: {
      target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
    }}).outputText;
    const module = { exports: {} };
    vm.runInNewContext(source, { ...context, module, exports: module.exports, require: id => {
      if (!(id in dependencies)) throw new Error('Unprovided VM dependency: ' + id);
      return dependencies[id];
    } }, {filename: file});
    return module.exports;
  }
  const state = load('objectState.ts'), drafts = load('draftStore.ts');
  const {ObjectSession} = load('ObjectSession.ts', {'./objectState.ts': state, './draftStore.ts': drafts});
  class ParagraphSession extends ObjectSession {
    // This is the provider's explicit "export draft and resync" action.
    discardAfterExport() { this.resetFromServer(); }
  }
  const session = new ParagraphSession(false, provider.credentials ?? (async () => ({url: 'ws://fixture', token: 'fixture'})), 'paragraph-draft',
    (type, value) => events.push({type, value}), {
      capture: async () => { provider.onCapture?.(); return structuredClone(working); }, apply: (before, after) => { provider.onApply?.(before, after); working = structuredClone(after); },
      setEditable: value => { editable = value; }, setSaveState() {},
      ...provider,
    });
  return { session, storage, events, sockets, log, auths,
    draft: () => JSON.parse(storageAPI.getItem('paragraph-draft#' + sessionStorageAPI.getItem('codeyun.collaboration.tab')) || 'null'),
    working: () => working, server: () => server, editable: () => editable,
    edit: (key, text) => { working[key] = {...working[key], text}; session.markDirty(); }, rejectLease: value => { rejectLease = value; },
    remote: (key, text) => {
      const change = {id: key, before: server[key], after: {text}}; server[key] = change.after;
      sockets.at(-1).deliver({type: 'commit', mutationId: 'other-user', revision: ++revision, changes: [change]});
      log.push({revision, mutationId: 'other-user', changes: [change]});
    },
    offline: (key, text) => {
      const change = {id: key, before: server[key] ?? null, after: {text}}; server[key] = change.after;
      log.push({revision: ++revision, mutationId: 'offline-' + revision, changes: [change]});
    },
    hold: () => { hold = true; }, release: () => { hold = false; held.splice(0).forEach(send => send()); } };
}
async function until(check) {
  const start = Date.now();
  while (!check()) { if (Date.now() - start > 4000) throw Error('condition timeout'); await new Promise(r => setTimeout(r, 10)); }
}

test('provider history metadata is committed once and becomes the next redo precondition', async () => {
  let time = 20;
  const f = fixture({node: {text: 'old', createdAt: 10, updatedAt: 20}}, {
    prepareHistory(before, next) {
      return {...next, node: {...next.node, createdAt: before.node.createdAt, updatedAt: ++time}};
    },
    historyMatches(current, expected) {
      if (!current || !expected) return current === expected;
      return current.text === expected.text && current.createdAt === expected.createdAt;
    },
  });
  f.session.start();
  try {
    await until(f.editable); f.edit('node', 'middle'); await f.session.flush();
    f.edit('node', 'new'); await f.session.flush();
    await f.session.undo();
    assert.deepEqual(f.server().node, {text: 'middle', createdAt: 10, updatedAt: 21});
    await f.session.undo();
    assert.deepEqual(f.server().node, {text: 'old', createdAt: 10, updatedAt: 22});
    await f.session.redo();
    assert.deepEqual(f.server().node, {text: 'middle', createdAt: 10, updatedAt: 23});
    await f.session.redo();
    assert.deepEqual(f.server().node, {text: 'new', createdAt: 10, updatedAt: 24});
    await f.session.flush();
    assert.equal(f.server().node.updatedAt, 24, 'no metadata echo after ACK');
    assert.equal(f.draft(), null);
  } finally { f.session.dispose(); }
});

test('empty paragraph document supports save and own undo without graph metadata', async () => {
  const f = fixture(); f.session.start();
  try {
    await until(f.editable); f.edit('paragraph-1', 'hello'); await f.session.flush();
    assert.deepEqual(f.server(), {'paragraph-1': {text: 'hello'}});
    await f.session.undo(); assert.deepEqual(f.server(), {});
    await f.session.redo(); assert.deepEqual(f.server(), {'paragraph-1': {text: 'hello'}});
    assert.equal(f.draft(), null);
  } finally { f.session.dispose(); }
});

test('conflict recovery exports draft then actually resets rather than recreating it on close', async () => {
  const f = fixture({'paragraph-1': {text: 'server'}}); f.session.start();
  try {
    await until(f.editable); f.rejectLease(true); f.edit('paragraph-1', 'draft');
    await assert.rejects(f.session.flush(), /他人正在编辑/);
    assert.ok(f.draft()); assert.equal(f.editable(), false);
    const exported = structuredClone(f.working()); // Provider successfully preserves its format first.
    f.rejectLease(false); f.session.discardAfterExport();
    await until(() => f.sockets.length > 1 && f.editable());
    assert.equal(exported['paragraph-1'].text, 'draft');
    assert.equal(f.working()['paragraph-1'].text, 'server');
    assert.equal(f.draft(), null);
  } finally { f.session.dispose(); }
});

test('navigation flush drains edits made during an in-flight ACK', async () => {
  const f = fixture({'paragraph-1': {text: 'start'}}); f.session.start();
  try {
    await until(f.editable); f.hold(); f.edit('paragraph-1', 'first');
    const flushed = f.session.flush();
    await until(() => f.server()['paragraph-1'].text === 'first');
    f.edit('paragraph-1', 'latest'); f.release(); await flushed;
    assert.equal(f.server()['paragraph-1'].text, 'latest');
    assert.equal(f.session.hasUnsaved, false);
  } finally { f.session.dispose(); }
});

test('undo refuses to overwrite another user update to the same paragraph', async () => {
  const f = fixture({'paragraph-1': {text: 'start'}}); f.session.start();
  try {
    await until(f.editable); f.edit('paragraph-1', 'mine'); await f.session.flush();
    f.remote('paragraph-1', 'theirs'); await until(() => f.working()['paragraph-1'].text === 'theirs');
    await assert.rejects(f.session.undo(), /其他人修改/);
    assert.equal(f.server()['paragraph-1'].text, 'theirs');
    assert.equal(f.editable(), true);
  } finally { f.session.dispose(); }
});

test('reconnect replays the log since our revision through the incremental commit path', async () => {
  const pulls = [], applied = [];
  let f;
  f = fixture({a: {text: 'a'}, b: {text: 'b'}}, {
    onApply: (before, after) => { applied.push(Object.keys(after).filter(k => JSON.stringify(before[k]) !== JSON.stringify(after[k]))); },
    operationsSince: async since => { pulls.push(since); return {reset: false, hasMore: false, operations: f.log.filter(e => e.revision > since)}; },
  }); f.session.start();
  try {
    await until(f.editable);
    f.edit('a', 'mine'); await f.session.flush();          // own commit, acknowledged at revision 1
    f.remote('b', 'live');                                 // live WS commit (revision 2)
    await until(() => f.working().b.text === 'live');
    f.sockets.at(-1).close(); await until(() => !f.editable());
    f.offline('b', 'missed');                              // revision 3 while disconnected
    await until(() => f.sockets.length === 2 && f.editable());
    assert.deepEqual(pulls, [2], 'resume asks only for operations after the known revision');
    assert.equal(f.working().b.text, 'missed');
    assert.equal(f.working().a.text, 'mine', 'own acknowledged commit is not reapplied');
    assert.deepEqual(applied.at(-1), ['b'], 'only the changed object is applied, no snapshot reload');
  } finally { f.session.dispose(); }
});

test('a reset or gap from the log falls back to the full snapshot', async () => {
  let f;
  f = fixture({a: {text: 'a'}}, { operationsSince: async () => ({reset: true}) }); f.session.start();
  try {
    await until(f.editable);
    f.sockets.at(-1).close(); await until(() => !f.editable());
    f.offline('a', 'snapshot');
    await until(() => f.sockets.length === 2 && f.editable());
    assert.equal(f.working().a.text, 'snapshot');
  } finally { f.session.dispose(); }
  let g;
  g = fixture({a: {text: 'a'}}, { operationsSince: async () => ({reset: false, operations: [{revision: 5, mutationId: 'x', changes: []}]}) }); g.session.start();
  try {
    await until(g.editable);
    g.sockets.at(-1).close(); await until(() => !g.editable());
    g.offline('a', 'after-gap');
    await until(() => g.sockets.length === 2 && g.editable());
    assert.equal(g.working().a.text, 'after-gap');
  } finally { g.session.dispose(); }
});

test('an idle editor never captures; reported edits are still committed', async () => {
  let captures = 0;
  let f;
  f = fixture({a: {text: 'a'}}, { onCapture: () => { captures++; } });
  f.session.start();
  try {
    await until(f.editable);
    await new Promise(resolve => setTimeout(resolve, 100));
    captures = 0;
    await new Promise(resolve => setTimeout(resolve, 1500));
    assert.equal(captures, 0, 'five autosave ticks without an edit capture nothing');
    f.edit('a', 'typed');                       // markDirty, as every editor event reports
    await until(() => f.server().a.text === 'typed');
    await new Promise(resolve => setTimeout(resolve, 400));
    captures = 0;
    await new Promise(resolve => setTimeout(resolve, 1000));
    assert.equal(captures, 0, 'idle again after the commit');
    f.remote('a', 'theirs');                    // remote commits apply without starting autosave
    await until(() => f.working().a.text === 'theirs');
    await f.session.flush();                    // explicit navigation flush still works
    assert.equal(f.server().a.text, 'theirs');
  } finally { f.session.dispose(); }
});

test('reconnect asks for operations since its revision and applies them without a snapshot', async () => {
  let f;
  f = fixture({a: {text: 'a'}, b: {text: 'b'}}, { incrementalJoin: true }); f.session.start();
  try {
    await until(f.editable);
    f.edit('a', 'mine'); await f.session.flush();
    f.sockets.at(-1).close(); await until(() => !f.editable());
    f.offline('b', 'missed');
    await until(() => f.sockets.length === 2 && f.editable());
    assert.equal(f.auths[0].since, undefined, 'the first join takes the snapshot');
    assert.equal(f.auths[1].since, 1, 'the reconnect sends its revision');
    assert.equal(f.working().b.text, 'missed'); assert.equal(f.working().a.text, 'mine');
    f.edit('a', 'after'); await f.session.flush();
    assert.equal(f.server().a.text, 'after', 'edits after an incremental join still commit');
  } finally { f.session.dispose(); }
});

test('a log gap on reconnect falls back to the snapshot', async () => {
  let f;
  f = fixture({a: {text: 'a'}}, { incrementalJoin: true }); f.session.start();
  try {
    await until(f.editable);
    f.sockets.at(-1).close(); await until(() => !f.editable());
    f.offline('a', 'x'); f.log.length = 0;  // History pruned: not contiguous after revision 0.
    await until(() => f.sockets.length === 2 && f.editable());
    assert.equal(f.working().a.text, 'x');
  } finally { f.session.dispose(); }
});

test('firstSnapshot settles on the first joined snapshot, or rejects when the connection is refused', async () => {
  const ok = fixture({a: {text: 'x'}});
  try { ok.session.start(); await ok.session.firstSnapshot; assert.equal(ok.working().a.text, 'x'); } finally { ok.session.dispose(); }
  const refused = fixture({}, {credentials: async () => { throw new Error('403 拒绝'); }});
  try { refused.session.start(); await assert.rejects(refused.session.firstSnapshot, /403/); } finally { refused.session.dispose(); }
});

test('edits travel as field patches; creations stay whole; both wire forms apply', () => {
  const state = (() => { const ts = require('typescript'), fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
    const file = path.resolve(__dirname, '../src/features/collaboration/objectState.ts'); const module = { exports: {} };
    vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText, { module, exports: module.exports });
    return module.exports; })();
  const plain = value => JSON.parse(JSON.stringify(value));  // Values come from another VM realm.
  const node = { text: 'A', location: [0, 0], color: 1 };
  const [drag] = state.toWire([{ id: 'n', before: node, after: { ...node, location: [5, 5] } }]);
  assert.deepEqual(plain(drag), { id: 'n', patch: { location: [5, 5] }, unset: [], base: { location: [0, 0] } }, 'a drag sends only the geometry');
  const [rename] = state.toWire([{ id: 'n', before: node, after: { ...node, text: 'B' } }]);
  assert.deepEqual(plain(Object.keys(rename.patch)), ['text'], 'a rename sends only text');
  const [unset] = state.toWire([{ id: 'n', before: node, after: { text: 'A', location: [0, 0] } }]);
  assert.deepEqual(plain([unset.unset, unset.base]), [['color'], { color: 1 }]);
  const reordered = { id: 'n', before: node, after: { color: 1, location: [0, 0], text: 'A' } };
  assert.deepEqual(plain(state.toWire([reordered])), plain([reordered]), 'a key-order-only difference never sends an empty patch');
  const created = { id: 'm', before: null, after: { text: 'M' } };
  assert.deepEqual(plain(state.toWire([created])), [created], 'creations stay whole-object');
  // Replay mixing both forms resolves to whole changes against the current objects.
  const objects = { n: node };
  const mixed = state.fromWire(objects, [drag, created]);
  assert.deepEqual(plain(mixed[0]), { id: 'n', before: node, after: { ...node, location: [5, 5] } });
  assert.deepEqual(plain(mixed[1]), created);
  assert.deepEqual(plain(state.changed(objects, state.fromWire(objects, [unset])).n), { text: 'A', location: [0, 0] });
});

test('a key-order-only difference is adopted locally and never committed', async () => {
  const f = fixture({node: {text: 'A', createdAt: 1}}, {});
  try {
    f.session.start(); await until(() => f.events.some(e => e.type === 'collaboration-access'));
    await new Promise(r => setTimeout(r, 30));
    const before = f.log.length;
    f.edit('node', 'A'); // Same values, rebuilt object: only the key order differs from the server copy.
    f.working().node = {createdAt: 1, text: 'A'};
    await f.session.flush();
    assert.equal(f.log.length, before, 'no commit for a reorder');
  } finally { f.session.dispose(); }
});
