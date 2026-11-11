<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import CoordTree from './CoordTree.vue'
import { SURFACES, indexNodes, leavesOf, modelScores, pct, surfacesOf, taskColor, type CoordNode, type Coords } from './coords'

/** 出题坐标：左侧难点树 / 场景树（可折叠，点节点看详情），右侧节点详情：说明、例子（我们的题 / 论文与基准 / 从业者踩坑 / 常见情形）、标到这里的题、各模型在这些考点上的得分。
 * 地址 /paper-research/computer-use/coords/<节点编号>，?task=（可多个）只看勾选的题标到的节点，不带即全部；
 * ?form=web|desktop 只看这种界面形态的叶子。数据见 computer_use_coords.py。 */
const props = defineProps<{ node: string; task: string[]; form: string }>()
const BASE = '/paper-research/computer-use/coords'
const SD = '/paper-research/skill-dependency'

const data = ref<Coords | null>(null)
const error = ref('')
onMounted(async () => {
  try { data.value = (await http.get<Coords>('/paper-research/computer-use/coords')).data } catch (e) { error.value = errorMessage(e) }
})

const TREES = [{ key: 'difficulty', name: '难点树' }, { key: 'scenes', name: '场景树' }] as const
const index = computed(() => indexNodes([...(data.value?.difficulty ?? []), ...(data.value?.scenes ?? [])]))
const selectedId = computed(() => props.node && index.value.has(props.node) ? props.node : 'A')
const tree = computed(() => (selectedId.value.startsWith('S') ? 'scenes' : 'difficulty'))
const roots = computed<CoordNode[]>(() => data.value?.[tree.value] ?? [])
const form = computed(() => SURFACES.find(x => x.key === props.form)?.key ?? null)
const query = (f = form.value) => ({ ...(props.task.length ? { task: props.task } : {}), ...(f ? { form: f } : {}) })
const to = (id: string) => ({ path: `${BASE}/${encodeURIComponent(id)}`, query: query() })
const formNames = (n: CoordNode) => surfacesOf(n).map(x => SURFACES.find(f => f.key === x)?.name ?? x).join('、')
// 按界面形态筛：留下这种形态的叶子和它们的上级
const keep = computed(() => {
  if (!form.value) return null
  const ids = new Set<string>()
  for (const [id, { node, parents }] of index.value) {
    if (node.children?.length || !surfacesOf(node).includes(form.value)) continue
    ids.add(id); parents.forEach(p => ids.add(p.id))
  }
  return ids
})

// 默认展开第一层，选中节点的上级也展开
const expanded = ref(new Set<string>())
watch(data, d => { if (d) expanded.value = new Set([...d.difficulty, ...d.scenes].map(n => n.id)) })
watch(selectedId, id => {
  const parents = index.value.get(id)?.parents ?? []
  if (parents.some(p => !expanded.value.has(p.id))) expanded.value = new Set([...expanded.value, ...parents.map(p => p.id)])
}, { immediate: true })
// 窄屏单栏时详情排在树下面：点叶子后滚到详情（点父节点是在展开树，不滚）
const detailEl = ref<HTMLElement | null>(null)
watch(selectedId, async id => {
  if (index.value.get(id)?.node.children?.length || !matchMedia('(max-width: 900px)').matches) return
  await nextTick()
  detailEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
})
function toggle(id: string) {
  const s = new Set(expanded.value)
  if (!s.delete(id)) s.add(id)
  expanded.value = s
}

const tasks = computed(() => data.value?.tasks ?? [])
// 勾选的题：地址不带 ?task= 即全部
const picked = computed(() => {
  const set = new Set(props.task.filter(t => tasks.value.some(x => x.title === t)))
  return set.size ? set : null
})
const isPicked = (title: string) => !picked.value || picked.value.has(title)
const pickLabel = computed(() => !picked.value ? '全部题目'
  : picked.value.size === 1 ? [...picked.value][0] : `已选 ${picked.value.size} 道题`)
const router = useRouter()
function togglePick(title: string) {
  const s = new Set(picked.value ?? tasks.value.map(t => t.title))
  if (!s.delete(title)) s.add(title)
  if (!s.size) return
  const all = tasks.value.every(t => s.has(t.title))
  router.replace({ path: `${BASE}/${selectedId.value}`, query: { ...(all ? {} : { task: tasks.value.filter(t => s.has(t.title)).map(t => t.title) }), ...(form.value ? { form: form.value } : {}) } })
}
const menu = ref<HTMLDetailsElement | null>(null)
const closeMenu = (e: MouseEvent) => { if (menu.value?.open && !menu.value.contains(e.target as Node)) menu.value.open = false }
onMounted(() => document.addEventListener('click', closeMenu))
onBeforeUnmount(() => document.removeEventListener('click', closeMenu))

function tasksOf(id: string) {
  return tasks.value.map((task, index) => ({ task, index }))
    .filter(({ task }) => isPicked(task.title) && (task.difficulty.includes(id) || task.scenes.includes(id)))
}
// 只勾了部分题时只显示它们标到的叶子和上级
const visible = computed(() => {
  if (!picked.value) return null
  const ids = new Set<string>()
  for (const t of tasks.value.filter(x => picked.value!.has(x.title))) {
    for (const id of [...t.difficulty, ...t.scenes]) {
      const hit = index.value.get(id)
      if (!hit) continue
      ids.add(id); hit.parents.forEach(p => ids.add(p.id))
    }
  }
  return ids
})

// 详情
const sel = computed(() => index.value.get(selectedId.value))
const leaves = computed(() => (sel.value ? leavesOf(sel.value.node).filter(l => !keep.value || keep.value.has(l.id)) : []))
const isLeaf = computed(() => !sel.value?.node.children?.length)
const selTasks = computed(() => {
  const ids = new Set(leaves.value.map(l => l.id))
  return tasks.value.map((task, index) => ({ task, index, hits: [...task.difficulty, ...task.scenes].filter(id => ids.has(id)) }))
    .filter(x => x.hits.length)
})
const scores = computed(() => (tree.value === 'difficulty' && data.value
  ? modelScores(data.value.scores, new Set(leaves.value.map(l => l.id))).sort((a, b) => a.model.localeCompare(b.model))
  : []))
const checks = computed(() => {
  if (!data.value || tree.value !== 'difficulty') return []
  const ids = new Set(leaves.value.map(l => l.id))
  const m = new Map<string, { task: string; label: string; by: Record<string, number> }>()
  for (const r of data.value.scores) {
    if (!r.difficulty.some(d => ids.has(d))) continue
    const k = `${r.package}/${r.check}`
    const row = m.get(k) ?? { task: r.task, label: r.label, by: {} }
    row.by[r.model] = r.score
    m.set(k, row)
  }
  return [...m.values()]
})
const models = computed(() => scores.value.map(s => s.model))
const checkColumns = computed(() => ['题', '考点', ...models.value])
const checkRows = computed<SheetRow[]>(() => checks.value.map(c => ({
  题: c.task, 考点: c.label, ...Object.fromEntries(models.value.map(m => [m, c.by[m] == null ? '' : pct(c.by[m]!)])),
})))
const combos = computed(() => (tree.value === 'scenes' && data.value
  ? data.value.combos.filter(c => c.scenes.some(id => leaves.value.some(l => l.id === id))) : []))
const actionsOf = (id: string) => (data.value?.actions ?? []).filter(a => a.examples.includes(id)).map(a => a.name)
// 难点叶子的例子按来源分组；「我们的题」并入标到这里的题，没写例子的题也列出
const KINDS = [['task', '我们的题'], ['paper', '论文与基准'], ['practice', '从业者踩坑'], ['common', '常见情形']] as const
const exampleGroups = computed(() => {
  const ex = sel.value?.node.examples ?? []
  const own = ex.filter(e => e.kind === 'task')
  const titles = [...new Set([...selTasks.value.map(t => t.task.title), ...own.map(e => e.src)])]
  return KINDS.map(([kind, name]) => ({
    kind, name,
    rows: kind === 'task'
      ? titles.flatMap(title => {
        const texts = own.filter(e => e.src === title).map(e => e.text)
        return (texts.length ? texts : ['']).map(text => ({ src: title, text, board: undefined as string | undefined }))
      })
      : ex.filter(e => e.kind === kind).map(e => ({ src: e.src, text: e.text, board: e.board })),
  })).filter(g => g.rows.length)
})
const taskOf = (title: string) => {
  const index = tasks.value.findIndex(t => t.title === title)
  return index < 0 ? null : { task: tasks.value[index]!, index }
}
const uncovered = computed(() => leaves.value.filter(l => !tasksOf(l.id).length))
</script>

<template>
  <div v-if="error" class="status" role="status">加载失败：{{ error }}</div>
  <div v-else-if="data" class="coords">
    <aside class="side">
      <nav class="switch">
        <RouterLink v-for="t in TREES" :key="t.key" :to="to(data[t.key][0]?.id ?? '')" :class="{ on: tree === t.key }">{{ t.name }}</RouterLink>
      </nav>
      <div class="pick">
        <details ref="menu" class="multi">
          <summary>{{ pickLabel }}</summary>
          <div class="menu">
            <label v-for="(t, i) in tasks" :key="t.title" :class="{ retired: t.retired }">
              <input type="checkbox" :checked="isPicked(t.title)" :disabled="picked?.size === 1 && picked.has(t.title)" @change="togglePick(t.title)">
              <i :style="{ background: taskColor(i) }" />{{ t.title }}<small v-if="t.retired">停用</small>
            </label>
          </div>
        </details>
        <nav class="forms" aria-label="界面形态">
          <RouterLink :to="{ path: `${BASE}/${selectedId}`, query: query(null) }" :class="{ on: !form }">全部</RouterLink>
          <RouterLink v-for="f in SURFACES" :key="f.key" :to="{ path: `${BASE}/${selectedId}`, query: query(f.key) }" :class="{ on: form === f.key }">{{ f.name }}</RouterLink>
        </nav>
        <span class="help" tabindex="0" title="树上节点后的彩色圆点表示哪道题标到了这个难点或场景，颜色对应下拉里的题。只勾选部分题时，树只留下这些题标到的节点。右边的「网页 / 桌面」按界面形态筛叶子：桌面指本地客户端、Office、文件和跨应用操作；难点没标形态的两种都算，场景没标的只算网页。叶子后的「桌面」「+桌面」「网页」标出和默认不同的形态。">?</span>
      </div>
      <CoordTree :roots="roots" :selected="selectedId" :expanded="expanded" :visible="visible"
        :keep="keep" :tasks-of="tasksOf" :task-color="taskColor" :to="to" @toggle="toggle" />
    </aside>
    <section v-if="sel" ref="detailEl" class="detail">
      <div class="crumbs">
        <template v-for="p in sel.parents" :key="p.id"><RouterLink :to="to(p.id)">{{ p.id }} {{ p.name }}</RouterLink><span>›</span></template>
      </div>
      <h2><span class="hid">{{ sel.node.id }}</span>{{ sel.node.name }}
        <span v-if="sel.node.star" class="star" title="有真实案例、能造仿真站，优先出题">★</span>
      </h2>
      <p v-if="sel.node.desc || sel.node.note" class="desc">{{ sel.node.desc || sel.node.note }}</p>
      <dl v-if="isLeaf" class="kv">
        <template v-if="sel.node.systems"><dt>系统</dt><dd>{{ sel.node.systems }}</dd></template>
        <template v-if="sel.node.work"><dt>工作</dt><dd>{{ sel.node.work }}</dd></template>
        <dt>形态</dt><dd>{{ formNames(sel.node) }}</dd>
        <template v-if="actionsOf(sel.node.id).length"><dt>动作</dt><dd>{{ actionsOf(sel.node.id).join('、') }}</dd></template>
      </dl>

      <template v-if="sel.node.skilldep?.length">
        <h3>SkillDep 里的相关场景<span class="help" tabindex="0" title="SkillDep 场景问题图里同一类工作的三级场景，和为它收的素材，出题时可从这里取真实规则和数据">?</span></h3>
        <ul class="sd">
          <li v-for="p in sel.node.skilldep" :key="p.label + p.name">
            <RouterLink :to="`${SD}/plan/${p.domain}`" :title="p.domain_name">{{ p.label }} {{ p.name }}</RouterLink>
            <p>{{ p.desc }}</p>
            <div v-if="p.materials.length" class="mats">
              <RouterLink v-for="m in p.materials" :key="m.id" :to="`${SD}/data/${m.id}`">{{ m.name }}</RouterLink>
            </div>
          </li>
        </ul>
      </template>

      <template v-if="isLeaf && tree === 'difficulty'">
        <h3>例子<span class="help" tabindex="0" title="这个难点在哪里出现过、在那里是什么样子。我们的题是标到这里的题；论文与基准、从业者踩坑是总结难点时参考的外部材料；常见情形是没有具体出处的一般情况">?</span></h3>
        <p v-if="!exampleGroups.length" class="empty">还没有例子</p>
        <div v-else class="examples">
          <template v-for="g in exampleGroups" :key="g.kind">
            <div class="group">{{ g.name }}</div>
            <template v-for="(r, i) in g.rows" :key="g.kind + i">
              <span class="src">
                <template v-if="g.kind === 'task'">
                  <i :style="{ background: taskColor(taskOf(r.src)?.index ?? 0) }" />
                  <RouterLink v-if="taskOf(r.src)?.task.package" :to="`/paper-research/computer-use/tasks/${taskOf(r.src)!.task.package}`"
                    :class="{ retired: taskOf(r.src)!.task.retired }" :title="taskOf(r.src)!.task.retired || undefined">{{ r.src }}</RouterLink>
                  <span v-else>{{ r.src }}</span>
                </template>
                <RouterLink v-else-if="r.board" :to="`/paper-research/computer-use/boards/${r.board}/paper`" title="读论文">{{ r.src }}</RouterLink>
                <template v-else>{{ r.src }}</template>
              </span>
              <span class="text">{{ r.text }}</span>
            </template>
          </template>
        </div>
      </template>

      <h3 v-if="!(isLeaf && tree === 'difficulty')">标到这里的题<small v-if="!isLeaf">（{{ leaves.length - uncovered.length }}/{{ leaves.length }} 个叶子有题）</small></h3>
      <template v-if="!(isLeaf && tree === 'difficulty')">
      <p v-if="!selTasks.length" class="empty">还没有题考这里</p>
      <ul v-else class="task-list">
        <li v-for="t in selTasks" :key="t.task.title" :class="{ retired: t.task.retired }">
          <i :style="{ background: taskColor(t.index) }" />
          <RouterLink v-if="t.task.package" :to="`/paper-research/computer-use/tasks/${t.task.package}`">{{ t.task.title }}</RouterLink>
          <span v-else>{{ t.task.title }}</span>
          <span v-if="!isLeaf" class="hits">
            <RouterLink v-for="id in t.hits" :key="id" :to="to(id)" :title="index.get(id)?.node.name">{{ id }}</RouterLink>
          </span>
        </li>
      </ul>
      </template>

      <template v-if="scores.length">
        <h3>各模型在这里的得分<small>（标到这些难点的考点平均得分率）</small></h3>
        <div class="bars">
          <div v-for="s in scores" :key="s.model" class="bar" :title="`${s.checks} 个考点、${s.runs} 次运行`">
            <span class="m">{{ s.model }}</span>
            <span class="track"><span class="fill" :style="{ width: pct(s.score) }" /></span>
            <span class="v">{{ pct(s.score) }}</span>
          </div>
        </div>
        <SheetGrid :key="checkColumns.join()" :model-value="checkRows" :columns="checkColumns" read-only :min-rows="0" />
      </template>

      <template v-if="!isLeaf && uncovered.length">
        <h3>还没出题的叶子</h3>
        <ul class="gaps">
          <li v-for="l in uncovered" :key="l.id">
            <RouterLink :to="to(l.id)"><span class="hid">{{ l.id }}</span>{{ l.name }}</RouterLink>
            <span v-if="l.star" class="star">★</span>
          </li>
        </ul>
      </template>

      <template v-if="combos.length">
        <h3>常见跨系统组合</h3>
        <ul class="gaps"><li v-for="c in combos" :key="c.title">{{ c.title }}<span v-if="c.has_task" class="has">有题</span></li></ul>
      </template>
    </section>
  </div>
</template>

<style scoped>
.status { padding: 24px 0; color: #525252; }
.coords { display: grid; grid-template-columns: minmax(360px, 460px) minmax(0, 820px); gap: 24px; margin-top: 12px; align-items: start; }
.side { position: sticky; top: 8px; max-height: calc(100vh - 80px); overflow: auto; padding-right: 4px; }
.switch { display: flex; gap: 4px; margin-bottom: 8px; }
.switch a { padding: 4px 12px; border-radius: 4px; color: #526174; text-decoration: none; }
.switch a.on { background: #e8f2ff; color: #1767c7; font-weight: 600; }
.pick { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 8px; }
.forms { display: flex; height: 26px; box-sizing: border-box; border: 1px solid #d5dce3; border-radius: 6px; overflow: hidden; font-size: 12px; }
.forms a { display: grid; place-items: center; padding: 0 9px; color: #526174; text-decoration: none; }
.forms a + a { border-left: 1px solid #d5dce3; }
.forms a.on { background: #e8f2ff; color: #1767c7; font-weight: 600; }
.multi { position: relative; }
.multi summary {
  display: flex; align-items: center; height: 26px; box-sizing: border-box; padding: 0 26px 0 8px;
  border: 1px solid #d5dce3; border-radius: 6px; color: #526174; font-size: 12px; cursor: pointer; list-style: none;
  background: #fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' viewBox='0 0 10 6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%236b7785' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat right 9px center / 10px 6px;
}
.multi summary::-webkit-details-marker { display: none; }
.menu {
  position: absolute; z-index: 300; top: calc(100% + 4px); left: 0; width: max-content; padding: 4px 0;
  border: 1px solid #d5dce3; border-radius: 6px; background: #fff; box-shadow: 0 6px 20px rgb(0 0 0 / 12%);
}
.menu label { display: flex; align-items: center; gap: 6px; padding: 4px 12px; color: #26384d; font-size: 13px; cursor: pointer; }
.menu label:hover { background: #f0f3f6; }
.menu label.retired { color: #8a97a8; }
.menu small { margin-left: auto; padding-left: 16px; color: #8a97a8; }
.help { display: inline-grid; place-items: center; width: 16px; height: 16px; border: 1px solid #c3ccd6; border-radius: 50%; color: #8a97a8; font-size: 11px; cursor: help; }
.menu i, .task-list i { width: 9px; height: 9px; border-radius: 50%; flex: none; }
.detail { min-width: 0; line-height: 1.7; }
.crumbs { display: flex; flex-wrap: wrap; gap: 6px; color: #8a97a8; font-size: 12px; }
.crumbs a { color: #8a97a8; text-decoration: none; }
.crumbs a:hover, .gaps a:hover, .hits a:hover { color: #1767c7; }
h2 { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; margin: 2px 0 6px; font-size: 20px; color: #173454; }
h3 { margin: 18px 0 6px; font-size: 15px; color: #173454; }
h3 small { margin-left: 4px; color: #8a97a8; font-weight: 400; font-size: 12px; }
.hid { margin-right: 8px; color: #8a97a8; font: 13px ui-monospace, 'SF Mono', Menlo, monospace; }
.desc { margin: 0; color: #4b5563; }
.kv { display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; margin: 10px 0 0; }
.kv dt { color: #8a97a8; }
.kv dd { margin: 0; }
.empty { margin: 0; color: #a3aab5; }
.task-list, .gaps { margin: 0; padding: 0; list-style: none; }
.task-list li { display: flex; align-items: center; gap: 8px; min-height: 26px; }
.task-list li.retired { opacity: .5; }
.task-list a { color: #1767c7; text-decoration: none; }
.hits { display: flex; flex-wrap: wrap; gap: 6px; color: #8a97a8; font: 12px ui-monospace, 'SF Mono', Menlo, monospace; }
.hits a { color: #8a97a8 !important; }
.bars { display: grid; gap: 4px; max-width: 520px; }
.bar { display: grid; grid-template-columns: max-content 1fr 40px; align-items: center; gap: 10px; }
.bar .m { min-width: 120px; color: #4b5563; font-size: 13px; }
.track { height: 10px; border-radius: 5px; background: #eef2f7; overflow: hidden; }
.fill { display: block; height: 100%; background: #3b82f6; }
.bars + :deep(*) { margin-top: 10px; }
.bar .v { text-align: right; font-variant-numeric: tabular-nums; font-size: 13px; }
.gaps li { display: flex; align-items: baseline; gap: 8px; min-height: 26px; }
.gaps a { color: #26384d; text-decoration: none; }
.star { color: #d97706; font-size: 12px; }
h3 .help { margin-left: 6px; vertical-align: middle; font-weight: 400; }
.sd { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
.sd p { margin: 2px 0 4px; color: #4b5563; font-size: 13px; line-height: 1.5; }
.mats { display: flex; flex-wrap: wrap; gap: 4px 6px; }
.mats a { font-size: 12px; padding: 1px 6px; border-radius: 4px; background: #f1f5f9; color: #334155; text-decoration: none; }
.mats a:hover { background: #e2e8f0; }
.examples { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 4px 16px; }
.examples .group { grid-column: 1 / -1; margin-top: 6px; color: #8a97a8; font-size: 12px; }
.examples .group:first-child { margin-top: 0; }
.examples .src { display: flex; align-items: baseline; gap: 6px; padding-left: 12px; color: #26384d; }
.examples .src i { width: 8px; height: 8px; border-radius: 50%; flex: none; align-self: center; }
.examples .src a { color: #1767c7; text-decoration: none; }
.examples .src a.retired { opacity: .55; }
.examples .text { color: #374151; }
@media (max-width: 600px) { .examples { grid-template-columns: minmax(0, 1fr); gap: 0 } .examples .text { padding: 0 0 6px 12px; } }
.has { color: #16a34a; font-size: 12px; }
@media (max-width: 900px) { .coords { grid-template-columns: minmax(0, 1fr); } .side { position: static; max-height: none; } }
</style>
