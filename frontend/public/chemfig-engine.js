/*!
 * chemfig2svg.js — 把 LaTeX/chemfig 语法编译成 SVG。
 * 思路按需求：状态对象 + 逐字符编译；支链用独立作用域，返回后父状态不变。
 * 支持：直链、支链 (...)、环 *n(...)、芳香环 **n(...)、节点（_ ^ 上下标）、键 -=~<>，
 *       以及键选项 [角度,长度,出发原子,到达原子,样式]。
 * v3：补悬空键收尾、起始环朝向、节点直接接环；环起笔点与当前原子重合。
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.jsChemfig2SVG = api.jsChemfig2SVG;
  root.chemfig = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const DEG = Math.PI / 180;
  const BONDS = { '-': 'single', '=': 'double', '~': 'triple', '#': 'triple', '>': 'wedge', '<': 'wedge' };
  const r2 = (v) => Math.round(v * 100) / 100;
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  class Compiler {
    constructor(src) {
      let s = String(src == null ? '' : src);
      // chemfig 的 % 注释到行尾；\% 是转义，不剥。
      s = s.replace(/(^|[^\\])%.*$/gm, '$1');
      const inc = s.match(/angle\s*increment\s*=\s*([0-9.]+)/i);
      this.angleIncrement = inc ? parseFloat(inc[1]) : 45;
      s = s.replace(/\\setchemfig\s*\{[^}]*\}/g, ' ').trim();
      const wrapped = s.match(/^\\chemfig\s*\{([\s\S]*)\}$/);
      if (wrapped) s = wrapped[1];
      this.src = s;
      this.i = 0;
      this.nodes = [];
      this.bonds = [];
    }

    peek() { return this.src[this.i]; }
    eof() { return this.i >= this.src.length; }
    skip() { while (!this.eof() && /\s/.test(this.src[this.i])) this.i++; }

    compile() {
      const state = { x: 0, y: 0, dir: 0, len: 60 };
      this.chain(state, false, 0);
      return { nodes: this.nodes, bonds: this.bonds };
    }

    /* 直链：节点与键交替；括号进支链，* 进环。作用域由各自的 state 保证。
     * 收尾仍悬着键时按 chemfig 规则补一个隐式碳并把键画完（C-、O=N-）。
     * 连续两键之间没有原子时也补隐式碳（-X--(-OH)）。 */
    chain(state, inGroup, previousDir, startHasAtom) {
      let pending = null;
      let prev = { x: state.x, y: state.y };
      let prevDir = previousDir == null ? state.dir : previousDir;
      let hasAtom = !!startHasAtom;
      let hasBond = false;
      const emitImplicit = (spec, from, dir) => {
        const pos = this.advance(state, spec, prevDir);
        this.implicitAtom(pos);
        this.bonds.push({ from: { ...from }, to: { x: pos.x, y: pos.y }, type: spec.type,
                          style: spec.style, fromAtom: spec.fromAtom, toAtom: spec.toAtom });
        prev = { x: pos.x, y: pos.y };
        prevDir = dir;
        state.x = pos.x;
        state.y = pos.y;
        pending = null;
        hasAtom = true;
        hasBond = true;
      };
      const flush = () => {
        if (!pending) return;
        emitImplicit(pending, prev, this.direction(state, pending, prevDir));
      };
      while (true) {
        this.skip();
        if (this.eof()) { flush(); break; }
        const ch = this.peek();
        if (ch === ')') { if (inGroup) { flush(); break; } this.i++; continue; }
        if (ch === '(') {
          // 支链从当前原子出发。前面若刚有一根键，它只负责补出隐式原子，
          // 支链自己的首键完成连接；否则 -X--(-OH) 会把 OH 接到 X 上。
          pending = null;
          this.branch(state, prev, prevDir);
          continue;
        }
        if (ch === '*') {
          this.ring(state, prevDir, hasAtom, hasBond);
          prev = { x: state.x, y: state.y };
          hasAtom = true;
          hasBond = true;
          continue;
        }
        if (BONDS[ch]) {
          if (pending) emitImplicit(pending, prev, this.direction(state, pending, prevDir));
          pending = this.bondSpec();
          continue;
        }
        if (ch === '[') { this.options(state); continue; }
        const pos = this.advance(state, pending, prevDir);
        this.atom(pos);
        if (pending) {
          prevDir = this.direction(state, pending, prevDir);
          this.bonds.push({ from: { ...prev }, to: { x: pos.x, y: pos.y }, type: pending.type,
                            style: pending.style, fromAtom: pending.fromAtom, toAtom: pending.toAtom });
          hasBond = true;
        }
        prev = { x: pos.x, y: pos.y };
        pending = null;
        state.x = pos.x;
        state.y = pos.y;
        hasAtom = true;
      }
    }

    direction(state, bond, previousDir) {
      if (!bond || bond.angle == null) return state.dir;
      return bond.relative ? previousDir + bond.angle : bond.angle;
    }

    advance(state, bond, previousDir) {
      if (!bond) return { x: state.x, y: state.y };
      const dir = this.direction(state, bond, previousDir);
      const len = state.len * (bond.length || 1);
      return { x: state.x + Math.cos(dir) * len, y: state.y + Math.sin(dir) * len };
    }

    bondSpec() {
      const type = BONDS[this.src[this.i++]];
      const spec = { type, angle: null, relative: false, length: 1, fromAtom: null, toAtom: null, style: '' };
      this.skip();
      if (this.peek() === '[') Object.assign(spec, this.params());
      return spec;
    }

    options(state) {
      const p = this.params();
      if (p.angle != null) state.dir = p.relative ? state.dir + p.angle : p.angle;
      if (p.length) state.len *= p.length;
      return p;
    }

    /* [方向,长度,出发原子,到达原子,样式...]：角度规则与 chemfig 一致。 */
    params() {
      this.i++;
      let depth = 1;
      let buf = '';
      while (!this.eof()) {
        const ch = this.src[this.i++];
        if (ch === '[') depth++;
        else if (ch === ']') { depth--; if (!depth) break; }
        buf += ch;
      }
      const out = { angle: null, relative: false, length: 1, fromAtom: null, toAtom: null, style: '' };
      const parts = buf.split(',');
      const first = (parts[0] || '').trim();
      if (first.startsWith('::')) { out.relative = true; out.angle = parseFloat(first.slice(2)) * DEG; }
      else if (first.startsWith(':')) { out.angle = parseFloat(first.slice(1)) * DEG; }
      else if (first && !isNaN(parseFloat(first))) { out.angle = parseFloat(first) * this.angleIncrement * DEG; }
      if (isNaN(out.angle)) out.angle = null;
      if (parts[1] && !isNaN(parseFloat(parts[1]))) out.length = parseFloat(parts[1]);
      if (parts[2] && !isNaN(parseInt(parts[2], 10))) out.fromAtom = parseInt(parts[2], 10);
      if (parts[3] && !isNaN(parseInt(parts[3], 10))) out.toAtom = parseInt(parts[3], 10);
      out.style = parts.slice(4).join(',').trim();
      return out;
    }

    readAtom() {
      let text = '';
      let sub = '';
      let sup = '';
      while (!this.eof()) {
        const ch = this.peek();
        if (ch === '{') { text += this.group(); continue; }
        if (ch === '_') { this.i++; sub += this.script(); continue; }
        if (ch === '^') { this.i++; sup += this.script(); continue; }
        if (/[A-Za-z0-9+.]/.test(ch)) { text += ch; this.i++; continue; }
        break;
      }
      return { text: text || 'C', sub, sup };
    }

    atom(pos) {
      const node = { x: pos.x, y: pos.y, ...this.readAtom() };
      this.nodes.push(node);
      return node;
    }

    /* 键串里没写原子时补的碳：骨架式不显示 C，只留几何锚点。 */
    implicitAtom(pos) {
      const node = { x: pos.x, y: pos.y, text: '', sub: '', sup: '', implicit: true };
      this.nodes.push(node);
      return node;
    }

    group() {
      this.i++;
      let depth = 1;
      let out = '';
      while (!this.eof()) {
        const ch = this.src[this.i++];
        if (ch === '{') depth++;
        else if (ch === '}') { depth--; if (!depth) break; }
        out += ch;
      }
      return out;
    }

    script() {
      if (this.peek() === '{') return this.group();
      // chemfig 的上下标默认只吃一个字符，多字符要写 {…}
      return this.eof() ? '' : this.src[this.i++];
    }

    /* 支链：从当前节点出发，默认方向是主方向逆时针 60°，用局部 state 隔离 */
    branch(state, from, previousDir, defaultDir) {
      this.i++;
      const base = previousDir == null ? state.dir : previousDir;
      const local = { x: from.x, y: from.y, dir: defaultDir == null ? base + 60 * DEG : defaultDir, len: state.len };
      let localPrev = base;
      this.skip();
      if (this.peek() === '[') {
        const p = this.params();
        if (p.angle != null) {
          local.dir = p.relative ? base + p.angle : p.angle;
          localPrev = local.dir;
        }
        if (p.length) local.len = state.len * p.length;
      }
      this.chain(local, true, localPrev, true);
      if (this.peek() === ')') this.i++;
    }

    /* 环：正 n 边形。起笔点就是当前原子，不再另起一个顶点。
     * 位于分子开头时按 chemfig：末边垂直、始边 (360/n)-90°；
     * 接在键后时，让入键平分首末两边。 */
    ring(state, previousDir, hasAtom, afterBond) {
      this.i++;
      let aromatic = false;
      if (this.peek() === '*') { aromatic = true; this.i++; }
      let num = '';
      while (!this.eof() && this.src[this.i] >= '0' && this.src[this.i] <= '9') num += this.src[this.i++];
      const n = parseInt(num, 10);
      if (!(n >= 3)) throw new Error('环的边数必须是 >= 3 的整数：*' + num);
      const delta = (2 * Math.PI) / n;
      const radius = state.len / (2 * Math.sin(delta / 2));
      const deltaDeg = 360 / n;
      const firstDeg = afterBond && previousDir != null
        ? previousDir / DEG - 90 + deltaDeg / 2
        : deltaDeg - 90;
      const dir0 = firstDeg * DEG;
      const centerDir = dir0 + (Math.PI - delta) / 2;
      const cx = state.x + radius * Math.cos(centerDir);
      const cy = state.y + radius * Math.sin(centerDir);
      const theta0 = centerDir + Math.PI;
      const verts = [];
      for (let k = 0; k < n; k++) {
        const a = theta0 + k * delta;
        verts.push({ x: cx + radius * Math.cos(a), y: cy + radius * Math.sin(a) });
      }
      // 环节点默认是碳原子；骨架式不写 C，只保留几何锚点。
      // 环内容里的原子（如 *6(-X-...)）是顶点标签，不是环外新原子。
      const ringNodes = verts.map((v) => ({ x: v.x, y: v.y, text: '', sub: '', sup: '' }));
      const startNode = hasAtom ? this.nodes[this.nodes.length - 1] : null;
      if (startNode && Math.hypot(startNode.x - state.x, startNode.y - state.y) < 0.01) {
        ringNodes[0] = startNode; // C*3(...) 的 C 就是环的起笔点，复用该节点
      } else {
        this.nodes.push(ringNodes[0]);
      }
      for (let k = 1; k < n; k++) this.nodes.push(ringNodes[k]);
      const types = [];
      for (let k = 0; k < n; k++) types.push(aromatic ? (k % 2 === 0 ? 'double' : 'single') : 'single');
      this.skip();
      if (this.peek() === '(') {
        this.i++;
        let current = 0;
        while (true) {
          this.skip();
          if (this.eof()) break;
          const ch = this.peek();
          if (ch === ')') { this.i++; break; }
          if (BONDS[ch]) {
            const spec = this.bondSpec();
            // 芳香环 **n 的交替双键由芳香性决定，内容里的键字符只占位
            if (!aromatic) types[current % n] = spec.type;
            current = (current + 1) % n;
            continue;
          }
          if (ch === '(') {
            const v = verts[current % n];
            const external = Math.atan2(v.y - cy, v.x - cx);
            this.branch({ ...state, x: v.x, y: v.y }, v, external, external);
            continue;
          }
          Object.assign(ringNodes[current % n], this.readAtom());
          continue;
        }
      }
      for (let k = 0; k < n; k++) {
        this.bonds.push({ from: { ...verts[k] }, to: { ...verts[(k + 1) % n] }, type: types[k] });
      }
      state.x = verts[0].x;
      state.y = verts[0].y;
    }
  }

  function bondLines(bond, tx, ty) {
    const style = (() => {
      const text = String(bond.style || '').toLowerCase();
      const attrs = [];
      if (/\bred\b/.test(text)) attrs.push('stroke="#c0392b"');
      if (/\bblue\b/.test(text)) attrs.push('stroke="#2471a3"');
      if (/\bgreen\b/.test(text)) attrs.push('stroke="#1e8449"');
      if (/\bdashed\b/.test(text)) attrs.push('stroke-dasharray="6 4"');
      if (/\bdotted\b/.test(text)) attrs.push('stroke-dasharray="2 3"');
      if (/\bthick\b/.test(text)) attrs.push('stroke-width="2.4"');
      if (/\bthin\b/.test(text)) attrs.push('stroke-width="0.9"');
      return attrs.length ? ' ' + attrs.join(' ') : '';
    })();
    const x1 = bond.from.x;
    const y1 = bond.from.y;
    const x2 = bond.to.x;
    const y2 = bond.to.y;
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len;
    const ny = dx / len;
    const line = (off) => {
      const ax = x1 + nx * off;
      const ay = y1 + ny * off;
      const bx = x2 + nx * off;
      const by = y2 + ny * off;
      return `<line x1="${tx(ax)}" y1="${ty(ay)}" x2="${tx(bx)}" y2="${ty(by)}"${style}/>`;
    };
    if (bond.type === 'double') return [line(3), line(-3)];
    if (bond.type === 'triple') return [line(0), line(4.5), line(-4.5)];
    if (bond.type === 'wedge') {
      const base = 4;
      const points = [
        [x1 + nx * base, y1 + ny * base],
        [x1 - nx * base, y1 - ny * base],
        [x2, y2],
      ].map(([x, y]) => `${tx(x)},${ty(y)}`).join(' ');
      return [`<polygon points="${points}"${style}/>`];
    }
    return [line(0)];
  }

  function toSVG(model, options) {
    const opts = options || {};
    const pad = opts.padding == null ? 26 : opts.padding;
    const fontSize = opts.fontSize == null ? 18 : opts.fontSize;
    const pts = [];
    model.nodes.forEach((n) => pts.push(n));
    model.bonds.forEach((b) => { pts.push(b.from); pts.push(b.to); });
    if (!pts.length) return '<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"></svg>';
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const p of pts) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    }
    const width = r2(maxX - minX + pad * 2);
    const height = r2(maxY - minY + pad * 2);
    const tx = (x) => r2(x - minX + pad);
    const ty = (y) => r2(maxY - y + pad); // 数学坐标 y 向上，SVG 的 y 向下
    // 带标签的原子把键缩进一段，避免化学键穿过元素符号
    const key = (p) => Math.round(p.x * 100) + ',' + Math.round(p.y * 100);
    const radius = (n) => {
      const text = (n.text || '') + (n.sub || '') + (n.sup || '');
      return text ? Math.max(8, text.length * fontSize * 0.32) + 2 : 0;
    };
    const radii = new Map(model.nodes.map((n) => [key(n), radius(n)]));
    const shrink = (from, to, amount) => {
      const dx = to.x - from.x;
      const dy = to.y - from.y;
      const len = Math.hypot(dx, dy) || 1;
      const d = Math.min(amount, len / 3);
      return { x: from.x + (dx / len) * d, y: from.y + (dy / len) * d };
    };
    const trimmed = model.bonds.map((b) => ({
      ...b,
      from: radii.get(key(b.from)) ? shrink(b.from, b.to, radii.get(key(b.from))) : b.from,
      to: radii.get(key(b.to)) ? shrink(b.to, b.from, radii.get(key(b.to))) : b.to,
    }));
    const lines = trimmed.reduce((acc, b) => acc.concat(bondLines(b, tx, ty)), []);
    const texts = model.nodes.filter((n) => n.text || n.sub || n.sup).map((n) => {
      const inner = esc(n.text)
        + (n.sub ? `<tspan baseline-shift="sub" font-size="${r2(fontSize * 0.72)}">${esc(n.sub)}</tspan>` : '')
        + (n.sup ? `<tspan baseline-shift="super" font-size="${r2(fontSize * 0.72)}">${esc(n.sup)}</tspan>` : '');
      return `<text x="${tx(n.x)}" y="${ty(n.y)}">${inner}</text>`;
    });
    return [
      `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="Times New Roman, serif" font-size="${fontSize}">`,
      '  <g fill="none" stroke="#111" stroke-width="1.4" stroke-linecap="round">',
      ...lines.map((l) => '    ' + l),
      '  </g>',
      '  <g fill="#111" text-anchor="middle" dominant-baseline="middle">',
      ...texts.map((t) => '    ' + t),
      '  </g>',
      '</svg>',
    ].join('\n');
  }

  function parse(src) { return new Compiler(src).compile(); }
  function jsChemfig2SVG(src, options) { return toSVG(parse(src), options); }
  return { parse, toSVG, jsChemfig2SVG };
});
