/** 论文高亮笔记的定位：正文每段的各语言版本放在 [data-lang] 容器里（PaperHtml 模板标注）。
 * 一条高亮记成「块 id + 语言 + 选中的文字 + 是该容器里第几处同样文字」，渲染后按这四项找回位置包上 <mark>。 */

export interface Highlight { id: string; block: string; lang: 'en' | 'zh'; text: string; n: number; note: string; created_at: number }

const norm = (s: string) => s.replace(/\s+/g, ' ')

/** 容器里的文字节点，跳过公式（MathML 选不准）和已有标记外的辅助元素 */
function textNodes(root: Element): Text[] {
  const out: Text[] = []
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: n => (n.parentElement?.closest('math, .hl-note') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  })
  for (let n = w.nextNode(); n; n = w.nextNode()) out.push(n as Text)
  return out
}

/** 容器文字（空白折成一个空格）及每个字对应的文字节点和偏移 */
function flatten(root: Element) {
  let text = ''
  const map: [Text, number][] = []
  let space = false
  for (const node of textNodes(root)) {
    const s = node.data
    for (let i = 0; i < s.length; i++) {
      if (/\s/.test(s[i]!)) { if (space) continue; space = true; text += ' ' } else { space = false; text += s[i] }
      map.push([node, i])
    }
  }
  return { text, map }
}

/** 选区里落在 box 内的字：[容器文字, 首字下标, 末字下标]（按 flatten 的同一套规则，跳过公式、空白折叠） */
function picked(box: Element, range: Range): [string, number, number] {
  const { text, map } = flatten(box)
  let first = -1, last = -1
  map.forEach(([node, i], k) => {
    if (range.isPointInRange(node, i) && range.isPointInRange(node, i + 1)) { if (first < 0) first = k; last = k }
  })
  while (first >= 0 && first <= last && text[first] === ' ') first++
  while (last >= first && first >= 0 && text[last] === ' ') last--
  return [text, first, last]
}

/** 选区 → 高亮锚点。选中的文字直接用 range.toString() 会带上公式里的「∼」和换行，和 flatten 对不上，所以按 flatten 的规则取。
 * 拖过段尾时选区终点常落在下一段开头（或起点落在上一段末尾），这时只取选中字最多的那一段 */
export function anchorOf(range: Range): Omit<Highlight, 'id' | 'note' | 'created_at'> | null {
  const host = (n: Node) => (n.nodeType === 1 ? n as Element : n.parentElement)?.closest<HTMLElement>('[data-lang]')
  const boxes = [...new Set([host(range.startContainer), host(range.endContainer)])].filter((b): b is HTMLElement => !!b?.closest('[id]'))
  const best = boxes.map(box => ({ box, p: picked(box, range) })).filter(x => x.p[1] >= 0)
    .sort((a, b) => (b.p[2] - b.p[1]) - (a.p[2] - a.p[1]))[0]
  if (!best) return null
  const { box, p: [all, first, last] } = best
  const block = box.closest('[id]')!.id
  const text = all.slice(first, last + 1)
  if (text.length < 2) return null
  // 同样的文字可能出现多处，记下选中的是第几处
  let n = 0
  for (let i = all.indexOf(text); i >= 0 && i < first; i = all.indexOf(text, i + 1)) n++
  return { block, lang: box.dataset.lang as 'en' | 'zh', text, n }
}

/** 在 root 里给一条高亮包上 <mark>；已包过或找不到（原文改过）就跳过，返回是否找到 */
export function paint(root: Element, h: Highlight): boolean {
  if (root.querySelector(`mark[data-hl="${h.id}"]`)) return true
  const block = root.querySelector(`[id="${CSS.escape(h.block)}"]`)
  const boxes = block ? [...block.querySelectorAll<HTMLElement>(`[data-lang="${h.lang}"]`)] : []
  for (const box of boxes) {
    const { text, map } = flatten(box)
    // 第 n 处；原文少了几处就退到最后一处
    let at = -1
    for (let k = 0, i = text.indexOf(h.text); i >= 0 && k <= h.n; i = text.indexOf(h.text, i + 1), k++) at = i
    if (at < 0) continue
    // 按文字节点分段包裹（选区可能跨加粗、链接等）
    const segs = new Map<Text, [number, number]>()
    for (const [node, off] of map.slice(at, at + h.text.length)) {
      const s = segs.get(node)
      segs.set(node, s ? [s[0], off + 1] : [off, off + 1])
    }
    // 高亮范围里整个包住的公式也涂上，不然「0∼60s」的「∼」会断开一格
    const [n0, o0] = map[at]!, [n1, o1] = map[at + h.text.length - 1]!
    const span = document.createRange()
    span.setStart(n0, o0); span.setEnd(n1, o1 + 1)
    const maths = [...box.querySelectorAll('math')].filter(m => {
      const r = document.createRange(); r.selectNode(m)
      return span.compareBoundaryPoints(Range.START_TO_START, r) <= 0 && span.compareBoundaryPoints(Range.END_TO_END, r) >= 0
    })
    for (const [node, [a, b]] of segs) {
      const r = document.createRange()
      r.setStart(node, a); r.setEnd(node, b)
      const m = document.createElement('mark')
      m.className = h.note ? 'hl has-note' : 'hl'
      m.dataset.hl = h.id
      r.surroundContents(m)
    }
    for (const el of maths) {
      const m = document.createElement('mark')
      m.className = h.note ? 'hl has-note' : 'hl'
      m.dataset.hl = h.id
      el.replaceWith(m); m.append(el)
    }
    return true
  }
  return false
}

/** 去掉某条（或全部）高亮的 <mark>，文字还原 */
export function unpaint(root: Element, id?: string) {
  for (const m of root.querySelectorAll<HTMLElement>(id ? `mark[data-hl="${id}"]` : 'mark[data-hl]')) {
    m.replaceWith(...m.childNodes)
  }
  root.normalize()
}

/** 相邻的高亮交替换色：同一段里两条高亮之间只隔空白（或直接挨着）时，后一条换第二种颜色（mark.alt），隔开了就回到第一种。 */
export function stripe(root: Element) {
  const boxes = new Set<Element>()
  for (const m of root.querySelectorAll('mark[data-hl]')) { const b = m.closest('[data-lang]'); if (b) boxes.add(b) }
  for (const box of boxes) {
    const groups: HTMLElement[][] = []
    for (const m of box.querySelectorAll<HTMLElement>('mark[data-hl]')) {
      const g = groups[groups.length - 1]
      if (g && g[0].dataset.hl === m.dataset.hl) g.push(m); else groups.push([m])
    }
    let alt = false
    groups.forEach((g, i) => {
      if (i) {
        const r = document.createRange()
        r.setStartAfter(groups[i - 1][groups[i - 1].length - 1]); r.setEndBefore(g[0])
        alt = !r.collapsed && r.toString().trim() ? false : !alt
      }
      for (const m of g) m.classList.toggle('alt', alt)
    })
  }
}
