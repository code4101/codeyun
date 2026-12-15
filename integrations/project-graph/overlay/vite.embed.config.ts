import { createRequire } from 'node:module';
import { defineConfig, mergeConfig } from 'vite';
import upstream from './vite.config';
import path from 'node:path';
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

// Mermaid/Visimer are CodeYun frontend dependencies shared with the Plate code-block plugin.
const frontendNodeModules = process.env.CODEYUN_FRONTEND_NODE_MODULES;
const frontendDependencyAliases = frontendNodeModules ? [
  { find: /^mermaid$/, replacement: path.resolve(frontendNodeModules, 'mermaid/dist/mermaid.core.mjs') },
  { find: /^@visimer\/core$/, replacement: path.resolve(frontendNodeModules, '@visimer/core/dist/index.js') },
  { find: /^@visimer\/dom$/, replacement: path.resolve(frontendNodeModules, '@visimer/dom/dist/index.js') },
] : [];

// Same split as upstream utils/yaml.tsx parseYamlWithFrontmatter, run once at build time with the
// same parser the browser would use (yaml's ESM build).
let themes: { metadata: unknown; content: unknown }[] | undefined;
async function loadBuiltinThemes() {
  const root = path.dirname(createRequire(import.meta.url).resolve('yaml/package.json'));
  const YAML: typeof import('yaml') = await import(pathToFileURL(path.join(root, 'browser/dist/index.js')).href);
  const dir = path.resolve('src/themes');
  themes = fs.readdirSync(dir).filter(name => name.endsWith('.yml')).sort().map(name => {
    const [frontmatter, content] = fs.readFileSync(path.join(dir, name), 'utf8').trim().split('---').filter(Boolean);
    return { metadata: YAML.parse(frontmatter!), content: YAML.parse(content!) };
  });
}
function builtinThemes() { if (!themes) throw new Error('codeyun-lazy-heavy: themes not loaded'); return themes; }

// Separate build entry: upstream rendering/editor sources remain untouched.
export default mergeConfig(upstream, defineConfig({
  base: './',
  // Add a presentation output to the pinned provider at build time. Its matching,
  // paging and key lifecycle remain authoritative; no private state is read by the host.
  plugins: [{
    // Heavy upstream modules the first frame never uses load on first use instead: the AI
    // service (ai/@ai-sdk/zod), SVG export (react-dom/server) and katex (only formula nodes and
    // their edit preview need it).
    // Each rewrite must match exactly, so an upstream upgrade fails the build instead of
    // silently loading them eagerly again.
    name: 'codeyun-lazy-heavy', enforce: 'pre',
    buildStart: loadBuiltinThemes,
    transform(source: string, id: string) {
      const file = id.replaceAll('\\', '/');
      const rewrites: Record<string, [string, string][]> = {
        '/src/core/loadAllServices.tsx': [
          ['import { AIEngine } from "@/core/service/dataManageService/aiEngine/AIEngine";\n', ''],
          ['  project.loadService(AIEngine);\n', '  void import("@/core/service/dataManageService/aiEngine/AIEngine").then(({ AIEngine }) => project.loadService(AIEngine));\n'],
          ['import { StageExportSvg } from "@/core/service/dataGenerateService/stageExportEngine/StageExportSvg";\n', ''],
          ['  project.loadService(StageExportSvg);\n', '  void import("@/core/service/dataGenerateService/stageExportEngine/StageExportSvg").then(({ StageExportSvg }) => project.loadService(StageExportSvg));\n'],
        ],
        '/src/core/stage/stageObject/entity/LatexNode.tsx': [
          ['import katex from "katex";\n', ''],
          ['import katexCssRaw from "katex/dist/katex.min.css?inline";\n', ''],
          ['const htmlContent = katex.renderToString(', 'const katex = (await import("katex")).default;\n      const htmlContent = katex.renderToString('],
          ['const katexCss = katexCssRaw;', 'const katexCss = (await import("katex/dist/katex.min.css?inline")).default;'],
        ],
        '/src/core/service/controlService/controller/concrete/utilsControlTools.tsx': [
          ['import katex from "katex";\n', 'let katex: typeof import("katex").default | undefined;\n'],
          ['      const previewHtml = katex.renderToString(', '      if (!katex) {\n        void import("katex").then(module => { katex = module.default; if (!this.dismissed) this.update(latexContent, rectView); });\n        return;\n      }\n      const previewHtml = katex.renderToString('],
        ],
      };
      // The extension manager's readme renderer (unified/remark/rehype) shows only in that panel.
      rewrites['/src/core/extension/Extension.tsx'] = [
        ['import Markdown from "@/components/ui/markdown";\n', 'import { createElement as codeyunCreateElement, lazy as codeyunLazy, Suspense as CodeyunSuspense } from "react";\n'
          + 'const CodeyunMarkdown = codeyunLazy(() => import("@/components/ui/markdown"));\n'
          + 'const Markdown = (props: { source: string; className?: string }) => codeyunCreateElement(CodeyunSuspense, { fallback: null }, codeyunCreateElement(CodeyunMarkdown, props));\n'],
      ];
      // Built-in themes are parsed at build time, so the yaml parser stays out of the startup set.
      if (file.endsWith('/src/core/service/Themes.tsx')) rewrites['/src/core/service/Themes.tsx'] = [
        ['import { parseYamlWithFrontmatter } from "@/utils/yaml";\n', ''],
        [`  export const builtinThemes = Object.values(
    import.meta.glob<string>("../../themes/*.yml", {
      eager: true,
      import: "default",
      query: "?raw",
    }),
  ).map((theme) => {
    const data = parseYamlWithFrontmatter<Themes.Metadata, any>(theme);
    return {
      metadata: data.frontmatter,
      content: data.content,
    };
  });\n`, `  export const builtinThemes: Theme[] = ${JSON.stringify(builtinThemes())};\n`],
      ];
      const entry = Object.entries(rewrites).find(([suffix]) => file.endsWith(suffix));
      if (!entry) return;
      let code = source.replaceAll('\r\n', '\n');
      for (const [from, to] of entry[1]) {
        if (!code.includes(from)) throw new Error(`codeyun-lazy-heavy: ${entry[0]} no longer contains ${JSON.stringify(from.slice(0, 60))}`);
        code = code.replace(from, to);
      }
      return code;
    },
  }, {
    // Two whole-library imports dominate the startup bytes of the graph frame. Upstream sources use
    // only lodash's cloneDeep/debounce and zod (v4) with its default English messages, so they resolve
    // to equivalents without the full lodash build and zod's ~40 bundled translations. Dependencies
    // outside app/src keep the real packages; a new lodash member fails the build.
    name: 'codeyun-lean-deps', enforce: 'pre',
    resolveId(source: string, importer: string | undefined) {
      const fromApp = importer && /\/app\/src\//.test(importer.replaceAll('\\', '/'));
      if (source === 'lodash' && fromApp) return '\0codeyun-lodash';
      if ((source === 'zod' || source === 'zod/v4') && fromApp) return '\0codeyun-zod';
      if (source === '\0codeyun-zod-classic' || source === '\0codeyun-zod-core') return source;
      // zod's own schema modules hold the core barrel as a namespace, which would keep its locales.
      if (source === '../core/index.js' && importer && /\/zod\/v4\/classic\/[^/]+\.js$/.test(importer.replaceAll('\\', '/'))) return '\0codeyun-zod-core';
    },
    load(id: string) {
      const zodRoot = path.dirname(createRequire(path.resolve('package.json')).resolve('zod/package.json')).replaceAll('\\', '/');
      const at = (dir: string, code: string) => code.replace(/from "(\.\.?\/[^"]+)"/g, (_m, rel: string) => `from ${JSON.stringify(path.posix.join(zodRoot, dir, rel))}`);
      const read = (file: string) => fs.readFileSync(path.join(zodRoot, file), 'utf8').replaceAll('\r\n', '\n');
      const drop = (code: string, line: string) => { if (!code.includes(line)) throw new Error(`codeyun-lean-deps: zod no longer contains ${line}`); return code.replace(line, ''); };
      if (id === '\0codeyun-lodash') return 'import cloneDeep from "lodash/cloneDeep.js";\nimport debounce from "lodash/debounce.js";\nexport default { cloneDeep, debounce };\n';
      if (id === '\0codeyun-zod') return 'import * as z from "\0codeyun-zod-classic";\nexport * from "\0codeyun-zod-classic";\nexport { z };\nexport default z;\n';
      if (id === '\0codeyun-zod-classic') return at('v4/classic', drop(read('v4/classic/external.js'),
        'export * as locales from "../locales/index.js";\n').replaceAll('"../core/index.js"', '"\0codeyun-zod-core"'));
      if (id === '\0codeyun-zod-core') return at('v4/core', drop(read('v4/core/index.js'), 'export * as locales from "../locales/index.js";\n'));
    },
    transform(source: string, id: string) {
      if (!/\/app\/src\//.test(id.replaceAll('\\', '/')) || !/^import _ from "lodash";$/m.test(source)) return;
      const extra = [...source.matchAll(/\b_\.(\w+)/g)].map(match => match[1]).filter(name => name !== 'cloneDeep' && name !== 'debounce');
      if (extra.length) throw new Error(`codeyun-lean-deps: ${id} uses lodash ${[...new Set(extra)].join(', ')}`);
    },
  }, {
    // The locale is a dynamic import awaited right after the startup chunks run; preloading it
    // with them saves a serial round trip before the first frame (embed and each plate frame).
    name: 'codeyun-preload-locale',
    transformIndexHtml: { order: 'post', handler(html, context) {
      const chunk = Object.values(context.bundle ?? {}).find(item => item.type === 'chunk' && item.facadeModuleId?.replaceAll('\\', '/').endsWith('/locales/zh_CN.yml'));
      if (!chunk) { if (context.bundle) throw new Error('codeyun-preload-locale: zh_CN chunk not found'); return html; }
      return html.replace('</head>', `  <link rel="modulepreload" crossorigin href="./${chunk.fileName}">\n</head>`);
    } },
  }, {
    // Dynamic icon lookups by name keep working against the lucide subset (see lucideLazy.tsx).
    name: 'codeyun-lucide-lazy', enforce: 'pre',
    transform(code: string, id: string) {
      if (!/components[\/](context-menu-content|global-menu-content|ui[\/]dynamic-icon)\.tsx$|setupComlink[\/]host\.tsx$/.test(id)) return;
      return code.replace(/import \* as (\w+) from "lucide-react";/, 'import { LucideIcons as $1 } from "@/codeyun/lucideLazy";')
        .replace(/import \{ icons, LucideProps \} from "lucide-react";/, 'import type { LucideProps } from "lucide-react";\nimport { icons } from "@/codeyun/lucideLazy";');
    },
  }, {
    // Startup downloads only what draws the structure. Node details' Plate/markdown stack and the
    // sub windows (AI, settings, export...) load on first use or after the canvas shows.
    name: 'codeyun-lazy-startup', enforce: 'pre',
    transform(source: string, id: string) {
      const file = id.replaceAll('\\', '/');
      if (file.endsWith('/stageObject/tools/entityDetailsManager.tsx')) return 'export { DetailsManager } from "@/codeyun/lazyDetails";\n';
      // Sub windows imported by core code are only ever opened (`X.open(...)`, `fn(...)`); any other
      // use (JSX, new, instanceof, types) keeps that import static.
      if (!/\/app\/src\/(core|components|utils)\/.*\.tsx?$/.test(file) || !source.includes('from "@/sub/')) return;
      source = source.replaceAll('\r\n', '\n');
      const bindings = (fallback: string | undefined, named: string | undefined) => [...(fallback ? [`default as ${fallback}`] : []), ...(named ?? '').split(',')]
        .map(item => item.trim()).filter(Boolean).map(item => { const [name, local = name] = item.split(/\s+as\s+/); return { name: name.trim(), local: local.trim() }; });
      const body = (statement: string) => source.replace(statement, '');
      const calledOnly = (statement: string, local: string) => {
        const uses = [...body(statement).matchAll(new RegExp(`(<|new\\s+|instanceof\\s+|extends\\s+|typeof\\s+|:\\s*|\\.)?\\b${local}\\b(\\s*[.(])?`, 'g'))];
        return uses.length > 0 && uses.every(use => !use[1] && use[2]);
      };
      let count = 0;
      source = source.replace(/^import (?:(\w+)(?:, )?)?(?:\{([^}]*)\})? from "(@\/sub\/[^"]+)";$/gm, (statement: string, fallback: string | undefined, named: string | undefined, path: string) => {
        const items = bindings(fallback, named);
        if (!items.length || items.some(item => !calledOnly(statement, item.local))) return statement;
        count++;
        return items.map(item => `const ${item.local} = lazyExport(() => import("${path}"), "${item.name}");`).join('\n');
      });
      return count ? 'import { lazyExport } from "@/codeyun/lazyModules";\n' + source : undefined;
    },
  }, {
    name: 'codeyun-shared-keyboard-hints', enforce: 'pre',
    transform(source, id) {
      const file = id.replaceAll('\\', '/');
      const replace = (before: string, after: string) => {
        if (!source.includes(before)) throw new Error(`Keyboard hint integration needs updating: ${id}`);
        source = source.replace(before, after);
      };
      if (file.endsWith('/entityRenderer/textNode/TextNodeRenderer.tsx')) {
        // Graph todos render faint (unfinished) or grey (paused); see codeyun/todoAppearance.ts.
        replace('  renderTextNode(node: TextNode) {', `  renderTextNode(node: TextNode) {
    const codeyunCtx = this.project.canvas.ctx, codeyunTodo = todoAppearance(node as any);
    if (codeyunTodo) { codeyunCtx.save(); codeyunCtx.globalAlpha *= codeyunTodo.alpha; if (codeyunTodo.filter) codeyunCtx.filter = codeyunTodo.filter; }
    try { this.renderTextNodeBody(node); } finally { if (codeyunTodo) codeyunCtx.restore(); }
  }
  renderTextNodeBody(node: TextNode) {`);
        return 'import { todoAppearance } from "@/codeyun/todoAppearance";' + String.fromCharCode(10) + source;
      }
      if (file.endsWith('/core/service/Settings.tsx')) {
        // Use the schema default so reset and first use agree; saved choices still apply.
        replace('showBackgroundCartesian: z.boolean().default(true)',
          'showBackgroundCartesian: z.boolean().default(false)');
        return source;
      }
      if (file.endsWith('/components/docked-area.tsx')) {
        // Vue owns the single tab strip (files and auxiliary views). Keep the
        // provider's content/focus/split behavior, but never render another strip.
        const heading = source.match(/        <ProjectTabs\s[\s\S]*?\n        \/>/g);
        if (heading?.length !== 1) throw new Error(`Embedded tab integration needs updating: ${id}`);
        replace(heading[0], '');
        return source;
      }
      if (file.endsWith('/controller/concrete/ControllerCamera.tsx')) {
        // The browser has no Tauri OS plugin, so upstream's Mac camera branch never ran.
        // Enable it for this controller only; other isMac shortcuts keep upstream behaviour.
        source = source.replaceAll('\r\n', '\n');
        replace('import { isIpad, isMac } from "@/utils/platform";',
          'import { isIpad, isMac as upstreamIsMac } from "@/utils/platform";\nimport { classifyMacWheel, isDesktopMacBrowser } from "@/codeyun/browserPlatform";\nimport { macInputDevice } from "@/codeyun/macInputDevice";\nimport { scrollSensitivity, wheelPixels, zoomSensitivity } from "@/codeyun/cameraSensitivity";\nconst isMac = upstreamIsMac || isDesktopMacBrowser;');
        // After the lock/draw gates, before upstream's integer/fractional wheel guess.
        replace('    // 禁用触控板在这里的滚动\n', `    if (isMac) {
      const kind = classifyMacWheel(event, this.project.controller.pressingKeySet.has("control"), macInputDevice());
      if (kind === "wheel") {
        this.mousewheelFunction(event);
        return;
      }
      if (!Settings.enableWindowsTouchPad) return;
      if (kind === "pinch") this.mac.handleTwoFingerScale(event);
      else this.moveCameraByTouchPadTwoFingerMove(event);
      return;
    }
    // 禁用触控板在这里的滚动\n`);
        // User-controlled multipliers (default 1 = upstream) for every wheel/trackpad pan and zoom path.
        const replaceAll = (before: string, after: string) => {
          if (!source.includes(before)) throw new Error(`Wheel sensitivity integration needs updating: ${id}`);
          source = source.replaceAll(before, after);
        };
        replace('    const dx = event.deltaX / 500;\n    const dy = event.deltaY / 500;',
          '    const dx = wheelPixels(event.deltaX, event.deltaMode) * scrollSensitivity() / 500;\n    const dy = wheelPixels(event.deltaY, event.deltaMode) * scrollSensitivity() / 500;');
        replaceAll('Settings.moveAmplitude * deltaY * 0.5', 'Settings.moveAmplitude * wheelPixels(deltaY, event.deltaMode) * scrollSensitivity() * 0.5');
        replaceAll('Settings.moveAmplitude * event.deltaX * 0.5', 'Settings.moveAmplitude * wheelPixels(event.deltaX, event.deltaMode) * scrollSensitivity() * 0.5');
        replaceAll('this.project.camera.targetScale *= 0.8;', 'this.project.camera.targetScale *= 0.8 ** zoomSensitivity();');
        replaceAll('this.project.camera.targetScale *= 1.2;', 'this.project.camera.targetScale *= 1.2 ** zoomSensitivity();');
        replace('this.project.camera.targetScale *= 1 + deltaY / 500;',
          'this.project.camera.targetScale *= Math.max(0.1, 1 + (wheelPixels(deltaY, event.deltaMode) * zoomSensitivity()) / 500);');
        return source;
      }
      if (file.endsWith('/controller/concrete/ControllerCamera/mac.tsx')) {
        source = source.replaceAll('\r\n', '\n');
        replace('const diffX = event.deltaY * -1;', 'const diffX = wheelPixels(event.deltaY, event.deltaMode) * zoomSensitivity() * -1;');
        replace('    const dx = event.deltaX / 400;\n    const dy = event.deltaY / 400;',
          '    const dx = wheelPixels(event.deltaX, event.deltaMode) * scrollSensitivity() / 400;\n    const dy = wheelPixels(event.deltaY, event.deltaMode) * scrollSensitivity() / 400;');
        return 'import { scrollSensitivity, wheelPixels, zoomSensitivity } from "@/codeyun/cameraSensitivity";\n' + source;
      }
      if (file.endsWith('/controller/ControllerClass.tsx')) {
        replace('\n      now - this.lastClickTime < 300 &&',
          '\n      (event.pointerType === "codeyun-touch" ? event.detail === 2 : now - this.lastClickTime < 300) &&');
        // Explicit touch double taps already validate target, travel and timing.
        replace('\n      this.lastClickLocation.distance(new Vector(event.clientX, event.clientY)) < 20',
          '\n      (event.pointerType === "codeyun-touch" || this.lastClickLocation.distance(new Vector(event.clientX, event.clientY)) < 20)');
        return source;
      }
      if (file.endsWith('/concrete/ControllerPenStrokeDrawing.tsx')) {
        replace('const events = coalescedEvents ?? [event];', 'const events = coalescedEvents?.length ? coalescedEvents : [event];');
        return source;
      }
      if (file.endsWith('/concrete/ControllerEntityCreate.tsx')) {
        replace('this.project.controllerUtils.addTextNodeByLocation(pressLocation, true);',
          `this.project.controllerUtils.addTextNodeByLocation(pressLocation, true).then(uuid => {
            if ((event as PointerEvent).pointerType === "codeyun-touch") {
              const node = this.project.stageManager.getTextNodeByUUID(uuid);
              if (node) this.project.controllerUtils.editTextNode(node);
            }
          });`);
        return source;
      }
      if (file.endsWith('/shortcutKeysEngine/KeyBindHintEngine.tsx')) {
        replace('  render() {', '  render() { if (!shouldShowHeldKeyHints(this.project)) { relayShortcutHints([]); return; }');
        replace('if (!Settings.showKeyBindHint || !this.isShowingHint || this.cachedKeyBinds.length === 0) {',
          'if (!Settings.showKeyBindHint || !this.isShowingHint || this.cachedKeyBinds.length === 0) { relayShortcutHints([]);');
        replace('const pageItems = this.cachedKeyBinds.slice(startIndex, endIndex);',
          'const pageItems = this.cachedKeyBinds.slice(startIndex, endIndex); if (relayShortcutHints(pageItems, totalPages > 1 ? `${actualPage + 1}/${totalPages}` : "")) return;');
        return 'import { shouldShowHeldKeyHints } from "@/codeyun/keyboardLifecycle";\nimport { relayShortcutHints } from "@/codeyun/sharedKeyboardHints";\n' + source;
      }
      if (file.endsWith('/core/Tab.tsx')) {
        const start = source.indexOf('    const startTime = performance.now();');
        const end = source.indexOf('      this.rafHandle = requestAnimationFrame(animationFrame);', start);
        if (start < 0 || end < 0) throw new Error('Frame pacing integration needs updating');
        source = source.slice(0, start) + `    const advance = createFramePacer(() => this.tick(), () => document.hasFocus() ? Settings.maxFps : Settings.maxFpsUnfocused);
    const animationFrame = (time: number) => {
      advance(time);
` + source.slice(end);
        return 'import { createFramePacer } from "@/codeyun/framePacer";\n' + source;
      }
      if (file.endsWith('/render/canvas2d/renderer.tsx')) {
        // Canvas dimensions clear its bitmap. Finish the resize with an unconditional
        // frame inside the renderer itself, independent of focus and idle throttling.
        replace('this.project.canvas.ctx.scale(scale, scale);',
          'this.project.canvas.ctx.scale(scale, scale); this.tick_();');
        replace('private renderSpecialKeys() {',
          'private renderSpecialKeys() { const visible = shouldShowHeldKeyHints(this.project); if (relayPressedKeys(visible ? [...this.project.controller.pressingKeySet] : [])) return; if (!visible) return;');
        return 'import { shouldShowHeldKeyHints } from "@/codeyun/keyboardLifecycle";\nimport { relayPressedKeys } from "@/codeyun/sharedKeyboardHints";\n' + source;
      }
    },
  }],
  resolve: { alias: [
    { find: /^lucide-react$/, replacement: path.resolve('src/codeyun/lucideSubset.ts') },
    // lowlight's package exports hide lib/; the wrapper reaches its grammar sets by path.
    { find: /^lowlight$/, replacement: path.resolve('src/codeyun/lowlightLazy.ts') },
    { find: /^codeyun-lowlight\//, replacement: path.dirname(createRequire(import.meta.url).resolve('lowlight')) + '/' },
    ...frontendDependencyAliases,
    ...Object.entries({
    '@tauri-apps/plugin-store': path.resolve('src/codeyun/store.ts'),
    '@tauri-apps/plugin-clipboard-manager': path.resolve('src/codeyun/clipboard.ts'),
    '@tauri-apps/api/image': path.resolve('src/codeyun/image.ts'),
    '@tauri-apps/plugin-shell': path.resolve('src/codeyun/shell.ts'),
  }).map(([find, replacement]) => ({ find, replacement })),
  ] },
  build: {
    target: 'esnext',
    outDir: 'dist-codeyun',
    rollupOptions: { input: { main: path.resolve('embed.html'), plate: path.resolve('plate.html') } },
  },
}));
