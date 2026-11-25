import { test } from 'node:test'
import assert from 'node:assert/strict'
import { changeGallery, gallerySnapshot, galleryPreview, selectedSubgraph, galleryBounds } from '../src/plugins/modules/project-graph/gallery.ts'
import { differences, changed, type Objects } from '../src/features/collaboration/objectState.ts'

const node = (id: string) => ({ _: 'TextNode', uuid: id, text: id, details: [{ type: 'p', children: [{ text: 'body' }] }] })
const base = (): Objects => ({ a: node('a'), b: node('b'), '@order': { value: ['a', 'b'] } })

test('positioned take translates absolute geometry once, preserves identities and is atomic/reversible', () => {
  const objects = base()
  const rectangle = (x: number, y: number, w: number, h: number) => ({ shapes: [{ _: 'Rectangle', location: { _: 'Vector', x, y }, size: { _: 'Vector', x: w, y: h } }] })
  objects.a.collisionBox = rectangle(-100, 20, 80, 40)
  objects.b.collisionBox = rectangle(100, 20, 80, 40)
  objects.g = { _: 'Section', uuid: 'g', children: [{ $graphRef: 'a' }, { $graphRef: 'b' }], collisionBox: rectangle(-120, 0, 320, 100) }
  objects.e = { _: 'LineEdge', source: { $graphRef: 'a' }, target: { $graphRef: 'b' }, sourceRectangleRate: { x: .5, y: .5 } }
  objects.p = { _: 'PenStroke', segments: [{ location: { x: 20, y: 30 }, pressure: .7 }, { location: { x: 60, y: 50 }, pressure: 1 }] }
  objects['@order'].value.push('g', 'e', 'p')
  const original = structuredClone(objects)
  const stored = changeGallery(objects, { action: 'store', groupId: 'todo', selectedIds: ['g', 'p'] }, 'positioned')
  const restored = changeGallery(stored, { action: 'take', itemId: 'positioned', position: { x: 1000, y: -500 } })
  const bounds = galleryBounds(restored)
  assert.equal(bounds.x + bounds.width / 2, 1000)
  assert.equal(bounds.y + bounds.height / 2, -500)
  assert.equal(restored.b.collisionBox.shapes[0].location.x - restored.a.collisionBox.shapes[0].location.x, 200)
  assert.deepEqual(restored.a.collisionBox.shapes[0].size, objects.a.collisionBox.shapes[0].size)
  assert.deepEqual(restored.a.details, objects.a.details)
  assert.deepEqual(restored.e, objects.e)
  assert.equal(restored.p.segments[0].pressure, .7)
  assert.equal(restored.p.segments[0].location.x - restored.a.collisionBox.shapes[0].location.x, 120)
  assert.deepEqual(objects, original)
  const delta = differences(stored, restored)
  assert.deepEqual(changed(restored, delta.map(change => ({ ...change, before: change.after, after: change.before }))), stored)
  assert.throws(() => changeGallery(stored, { action: 'take', itemId: 'positioned', position: { x: NaN, y: 1 } }), /无效/)
})

test('directory preview retains geometry and internal edges without bodies, bounded for large graphs', () => {
  const objects = base()
  objects.a.collisionBox = { shapes: [{ location: { x: -1000, y: 400 }, size: { x: 80, y: 40 } }] }
  objects.b.collisionBox = { shapes: [{ location: { x: 2000, y: 400 }, size: { x: 80, y: 40 } }] }
  objects.e = { _: 'LineEdge', associationList: [{ $graphRef: 'a' }, { $graphRef: 'b' }] }
  objects['@order'].value.push('e')
  const preview = galleryPreview(objects)
  assert.equal(preview.nodes.length, 2)
  assert.ok(preview.nodes[0].x < preview.nodes[1].x)
  assert.deepEqual(preview.edges, [{ source: 'a', target: 'b' }])
  assert.ok(!JSON.stringify(preview).includes('body'))
  for (let i = 0; i < 100; i++) { objects['n' + i] = node('n' + i); objects['@order'].value.push('n' + i) }
  const large = galleryPreview(objects)
  assert.equal(large.nodes.length, 32)
  assert.ok(large.nodes.every(node => node.x >= 0 && node.y >= 0 && node.x + node.width <= 96 && node.y + node.height <= 62))
})

test('store/take is an identity-preserving move with reversible atomic deltas', () => {
  const before = base()
  const stored = changeGallery(before, { action: 'store', groupId: 'todo', selectedIds: ['a'] }, 'item', 10)
  assert.deepEqual(stored['@order'].value, ['b'])
  assert.equal(stored.a, undefined)
  assert.deepEqual(stored['@gallery:item:item'].objects.a, before.a)
  assert.equal(gallerySnapshot(stored).items[0].objectCount, 1)
  const delta = differences(before, stored)
  const undo = changed(stored, delta.map(change => ({ ...change, before: change.after, after: change.before })))
  assert.deepEqual(undo, before)
  const restored = changeGallery(stored, { action: 'take', itemId: 'item' })
  assert.equal(restored['@gallery:item:item'], undefined)
  assert.deepEqual(restored.a, before.a)
  assert.deepEqual(restored['@order'].value, ['b', 'a'])
  assert.throws(() => changeGallery(restored, { action: 'take', itemId: 'item' }), /不存在/)
})
test('internal edges accompany endpoints; crossing edges and partial parent groups block movement', () => {
  const objects = base()
  objects.e = { _: 'LineEdge', uuid: 'e', source: { $graphRef: 'a' }, target: { $graphRef: 'b' } }
  objects['@order'].value.push('e')
  assert.throws(() => selectedSubgraph(objects, ['a']), /连线/)
  assert.deepEqual(selectedSubgraph(objects, ['a', 'b']), ['a', 'b', 'e'])
  objects.g = { _: 'Section', uuid: 'g', children: [{ $graphRef: 'a' }, { $graphRef: 'b' }] }
  objects['@order'].value.push('g')
  assert.throws(() => selectedSubgraph(objects, ['a', 'b']), /分组/)
  assert.deepEqual(selectedSubgraph(objects, ['g']), ['a', 'b', 'e', 'g'])
})
test('custom groups, renames and moves preserve content; nonempty groups cannot be deleted', () => {
  let objects = changeGallery(base(), { action: 'create-group', title: '稍后' }, 'later')
  objects = changeGallery(objects, { action: 'store', groupId: 'later', selectedIds: ['a'] }, 'task')
  const original = objects['@gallery:item:task'].objects
  assert.throws(() => changeGallery(objects, { action: 'delete-group', groupId: 'later' }), /取回或移动/)
  objects = changeGallery(objects, { action: 'rename-item', itemId: 'task', title: '新标题' })
  objects = changeGallery(objects, { action: 'move', itemId: 'task', groupId: 'done' })
  objects = changeGallery(objects, { action: 'delete-group', groupId: 'later' })
  assert.deepEqual(objects['@gallery:item:task'].objects, original)
  assert.equal(objects['@gallery:item:task'].title, '新标题')
  assert.equal(objects['@gallery:item:task'].groupId, 'done')
  assert.equal(gallerySnapshot(objects).groups.some(group => group.id === 'later'), false)
})
test('duplicate takes and stale selections fail without mutating the source projection', () => {
  const before = base()
  assert.throws(() => changeGallery(before, { action: 'store', groupId: 'todo', selectedIds: ['missing'] }))
  const stored = changeGallery(before, { action: 'store', groupId: 'todo', selectedIds: ['a'] }, 'item')
  const duplicate = { ...stored, a: node('a'), '@order': { value: ['b', 'a'] } }
  assert.throws(() => changeGallery(duplicate, { action: 'take', itemId: 'item' }), /同一对象/)
  assert.deepEqual(before['@order'].value, ['a', 'b'])
})


test('groups fold by default once seen: by id for new graphs, by title for user-made groups', async () => {
  const { foldNewGroups } = await import('../src/plugins/modules/project-graph/gallery.ts');
  const collapsed = new Set<string>(), seen = new Set<string>();
  foldNewGroups(collapsed, seen, []);
  assert.deepEqual([...collapsed], [], 'state not loaded yet: nothing decided');
  foldNewGroups(collapsed, seen, [{ id: 'todo', title: '待办' }, { id: '7556ec78-b91a-439e-a1ed-33037e4eddfe', title: '并入' },
    { id: 'abandoned', title: '不做' }, { id: 'done', title: '完成' }]);
  assert.deepEqual([...collapsed].sort(), ['7556ec78-b91a-439e-a1ed-33037e4eddfe', 'abandoned', 'done']);
  collapsed.delete('done');
  foldNewGroups(collapsed, seen, [{ id: 'done', title: '完成' }, { id: 'x', title: '搁置' }]);
  assert.equal(collapsed.has('done'), false, 'a group the user opened stays open');
  assert.equal(collapsed.has('x'), false);
});

test('the move-to submenu opens to the left, flips right without room and stays on screen', async () => {
  const { submenuPosition } = await import('../src/plugins/modules/project-graph/submenuPosition.ts');
  const viewport = { width: 1400, height: 900 }, size = { width: 120, height: 130 };
  assert.deepEqual(submenuPosition({ left: 1200, right: 1380, top: 300, bottom: 330 }, size, viewport), { left: 1078, top: 300 });
  assert.deepEqual(submenuPosition({ left: 40, right: 220, top: 300, bottom: 330 }, size, viewport), { left: 222, top: 300 });
  assert.equal(submenuPosition({ left: 1200, right: 1380, top: 860, bottom: 890 }, size, viewport).top, 766, 'kept above the bottom edge');
});

test('dragging a group heading onto another reorders the groups (up before, down after)', () => {
  const index = { version: 1, groups: [{ id: 'a', title: 'A' }, { id: 'b', title: 'B' }, { id: 'c', title: 'C' }] }
  const objects = { '@order': { value: [] }, '@gallery:index': index } as unknown as Objects
  const up = changeGallery(objects, { action: 'place-group', groupId: 'c', beforeId: 'a' })
  assert.deepEqual((up['@gallery:index'] as any).groups.map((g: any) => g.id), ['c', 'a', 'b'])
  const down = changeGallery(objects, { action: 'place-group', groupId: 'a', beforeId: 'c' })
  assert.deepEqual((down['@gallery:index'] as any).groups.map((g: any) => g.id), ['b', 'c', 'a'])
})


test('inline rename commits on Enter or blur, but not blank or unchanged titles', async () => {
  const { renameCommand } = await import('../src/plugins/modules/project-graph/gallery.ts');
  assert.deepEqual(renameCommand({ kind: 'item', id: 'i1', title: ' 新名 ', original: '旧名' }), { action: 'rename-item', itemId: 'i1', title: '新名' });
  assert.deepEqual(renameCommand({ kind: 'group', id: 'g1', title: '搁置区', original: '搁置' }), { action: 'rename-group', groupId: 'g1', title: '搁置区' });
  assert.equal(renameCommand({ kind: 'group', id: 'g1', title: '   ', original: '搁置' }), null, 'blank is not committed');
  assert.equal(renameCommand({ kind: 'item', id: 'i1', title: '旧名 ', original: '旧名' }), null, 'unchanged is not committed');
});

test('gallery inline inputs commit on blur and Esc cancels before blur', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../src/plugins/modules/project-graph/GalleryTool.tsx', import.meta.url), 'utf8');
  assert.match(source, /nameInput\(groupEdit\)/);
  assert.match(source, /nameInput\(editing\)/);
  assert.match(source, /onKeyDown=\{nameKeyDown\} onBlur=\{rename\}/);
  assert.match(source, /if \(event\.key === 'Escape'\) \{\s*event\.preventDefault\(\)\s*event\.stopPropagation\(\)\s*changeEdit\(null\)/);
  assert.match(source, /if \(event\.key === 'Enter'\) \{\s*event\.preventDefault\(\)\s*rename\(\)/);
  assert.match(source, /const edit = renaming\.current\s*if \(!edit\) return\s*changeEdit\(null\)/, 'a trailing blur cannot duplicate the command');
});

test('gallery rows carry no repeated filler text', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../src/plugins/modules/project-graph/GalleryTool.tsx', import.meta.url), 'utf8');
  const style = await readFile(new URL('../src/plugins/modules/project-graph/graphPanels.css', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /<span>收纳<\/span>/, 'store destinations list only group names');
  assert.doesNotMatch(source, /item\.objectCount|个对象/, 'item rows show only the thumbnail and title');
  assert.doesNotMatch(style, /\.item-row\s*\{[^}]*min-height/, 'row height follows the thumbnail');
});

test('with a canvas selection the group row stores in one click; the chevron alone folds', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../src/plugins/modules/project-graph/GalleryTool.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /收纳选中<|choosingGroup|selection-area|gallery-selection/, 'no bottom store button or destination list');
  assert.match(source, /<button className="fold"[\s\S]*?onClick=\{\(\) => toggle\(group\.id\)\}/);
  assert.match(source, /<button className="group-title"[\s\S]*?onClick=\{\(\) => clickGroup\(group\.id\)\} onDoubleClick=\{\(\) => doubleClickGroup\(group\)\}/);
  assert.match(source, /className="store-hint"[^>]*>\+\{selected\}</);
  assert.match(source, /if \(!selected\) return toggle\(groupId\)/, 'without a selection the row still folds');
  assert.match(source, /!selected && Date\.now\(\) - storedAt\.current >= 500/, 'rename only without a selection, never right after a store');
});

test('gallery applies per entry: one changed item rebuilds only that preview', async () => {
  const { gallerySnapshot, galleryPreviewStats } = await import('../src/plugins/modules/project-graph/gallery.ts')
  const item = (id: string) => ({ id, groupId: 'todo', title: id, createdAt: 1, objects: { '@order': { value: ['n'] }, n: { uuid: 'n', _: 'TextNode', location: [0, 0], size: [10, 10] } } })
  const objects: Record<string, any> = { '@gallery:index': { version: 1, groups: [{ id: 'todo', title: '待办' }] } }
  for (const id of ['a', 'b', 'c']) objects['@gallery:item:' + id] = item(id)
  const start = galleryPreviewStats.built
  gallerySnapshot(objects)
  assert.equal(galleryPreviewStats.built - start, 3)
  gallerySnapshot(objects)
  assert.equal(galleryPreviewStats.built - start, 3, 'unchanged entries are not rebuilt')
  gallerySnapshot({ ...objects, '@gallery:item:b': { ...item('b'), title: 'renamed' } })
  assert.equal(galleryPreviewStats.built - start, 4, 'only the changed item')
  const { readFile } = await import('node:fs/promises')
  const archive = await readFile(new URL('../../integrations/project-graph/overlay/galleryArchive.ts', import.meta.url), 'utf8')
  assert.match(archive, /for \(const key of keys\) \{ if \(objects\[key\]\) next\[key\] = objects\[key\]; else delete next\[key\]; \}/)
  const document = await readFile(new URL('../../integrations/project-graph/overlay/graphDocument.ts', import.meta.url), 'utf8')
  assert.match(document, /applyGallery\(project, next, changedIds\)/, 'object application patches only changed gallery entries')
})
