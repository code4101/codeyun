import { createRequire } from 'node:module'
import { defineConfig, normalizePath } from 'vite'
import vue from '@vitejs/plugin-vue'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'
import { fileViewerRenderers } from '@file-viewer/vite-plugin'
import path from 'path'
import { existsSync, readdirSync } from 'node:fs'
import { offlineLibraryPlugin } from './tooling/offlineLibraryPlugin'
import { viewportUnitFallback } from './tooling/viewportUnitFallback'
import { publicViewportFallback } from './tooling/publicViewportFallback'
import { stableSharedChunks } from './tooling/stableSharedChunks'

const devBackendTarget = process.env.CODEYUN_DEV_BACKEND_TARGET || 'http://127.0.0.1:8000'
const lingnet2Target = process.env.LINGNET2_PREVIEW_TARGET
const lingnet2Canonical = process.env.LINGNET2_PREVIEW_CANONICAL === '1'
if (lingnet2Canonical && !lingnet2Target) throw new Error('正式入口演练需要显式配置灵网二代回环预演目标')
const explicitLoopback = (value = '') => /^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(value)
  && Number(value.split(':').at(-1)) <= 65535
if (lingnet2Target && (!explicitLoopback(lingnet2Target) || !explicitLoopback(process.env.CODEYUN_DEV_BACKEND_TARGET)
  || lingnet2Target === devBackendTarget)) {
  throw new Error('灵网二代预演要求 LINGNET2_PREVIEW_TARGET 和 CODEYUN_DEV_BACKEND_TARGET 使用不同的显式回环 HTTP 端口')
}
// 灵网前端是独立仓库里的源码组件，与后端 editable 依赖（backend/pyproject.toml）同一份检出。
const lingnetWeb = path.resolve(__dirname, process.env.CODEYUN_LINGNET_WEB || '../../lingnet/lingnet/web')
const lingnetStandalone = normalizePath(path.join(lingnetWeb, 'standalone'))

// 自动导入的组件样式不在源码 import 扫描中。启动时一次性预构建，避免切换
// 到尚未访问的页面时反复优化依赖，导致已转换模块中的 hash 过期（504）。
const { lingnetVersionPlugin } = createRequire(import.meta.url)(path.join(lingnetWeb, 'build-version.cjs'))

const elementPlusComponents = path.resolve(__dirname, 'node_modules/element-plus/es/components')
const elementPlusStyles = readdirSync(elementPlusComponents).filter(name =>
  existsSync(path.join(elementPlusComponents, name, 'style/css.mjs')),
).map(name => `element-plus/es/components/${name}/style/css`)

const devOptimizedDeps = [
  '@element-plus/icons-vue',
  '@file-viewer/preset-lite',
  '@file-viewer/preset-office',
  '@file-viewer/renderer-archive',
  '@file-viewer/renderer-email',
  '@file-viewer/react',
  '@wangeditor/editor',
  'alien-signals',
  'axios',
  'dagre',
  'dompurify',
  'echarts',
  'echarts/charts',
  'echarts/components',
  'echarts/core',
  'echarts/renderers',
  'element-plus',
  'element-plus/es', // ElementPlusResolver uses this ID in lazy Vue chunks.
  ...elementPlusStyles,
  'handsontable',
  'hyperformula',
  'javascript-lp-solver',
  'jwt-decode',
  'lunar-javascript',
  'marked',
  // The React diagram is lazy in dev. Prepare Mermaid before the first open.
  'mermaid',
  'pdfjs-dist',
  'react',
  'react-dom/client',
  'sortablejs',
  'turndown',
  'vue',
]

// https://vitejs.dev/config/
export default defineConfig(({ command, mode }) => ({
  define: {
    __LINGNET2_PREVIEW_ENABLED__: Boolean(command === 'serve' && lingnet2Target),
    __LINGNET2_PREVIEW_CANONICAL__: command === 'serve' ? lingnet2Canonical : mode === 'lingnet2-release',
  },
  cacheDir: 'node_modules/.vite-codeyun',
  css: { postcss: { plugins: [viewportUnitFallback()] } },
  // Keep classic worker bundles self-contained; administrative data stays off the page's initial bundle.
  worker: { rollupOptions: { output: { inlineDynamicImports: true } } },
  plugins: [
    lingnetVersionPlugin(lingnetWeb, __dirname, { hostMarkdown: true, excludeStandalone: true }),
    vue(),
    publicViewportFallback(),
    offlineLibraryPlugin(__dirname),
    fileViewerRenderers({
      preset: 'auto',
      renderers: ['archive', 'email'],
      // Keep file-viewer renderers local to GenericFileViewer instead of
      // injecting them into every Vite HTML entry and unrelated page.
      inject: false,
      // Its renderer-oriented manual chunks also absorb shared runtime helpers,
      // which can make the app entry import Office renderers through those helpers.
      chunkStrategy: 'none',
      copyAssets: { mode: 'build' },
      missingRenderer: 'warn',
    }),
    Components({
      // Only the regular dev server owns the generated declaration file.
      dts: command === 'serve' && !lingnet2Target ? 'src/components.d.ts' : false,
      // The remaining Vue tools import their own components. Only Element Plus
      // template components and directives still need automatic resolution.
      dirs: [],
      resolvers: [
        ElementPlusResolver({
          importStyle: 'css',
          directives: true,
        }),
      ],
    }),
  ],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      '@lingnet': lingnetWeb,
      '#lingnet-queue-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneQueueViews.ts'),
      '#lingnet-message-metrics-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneMessageMetricViews.ts'),
      '#lingnet-message-feedback-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneMessageFeedbackView.ts'),
      '#lingnet-message-menu-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneMessageMenuView.ts'),
      '#lingnet-message-image-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneMessageImageViews.ts'),
      '#lingnet-conversation-chrome-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneConversationViews.ts'),
    },
    // 灵网源码在仓库外，第三方依赖一律按宿主的 node_modules 解析。
    dedupe: ['vue', 'element-plus', 'mermaid', 'echarts', 'zrender'],
  },
  build: {
    manifest: true,
    reportCompressedSize: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      input: {
        main: path.resolve(__dirname, 'index.html'),
        attendanceFeedback: path.resolve(__dirname, 'attendance-feedback/index.html'),
      },
      output: {
        onlyExplicitManualChunks: false,
        hoistTransitiveImports: false,
        manualChunks: stableSharedChunks(
          path.resolve(__dirname, 'index.html'),
          path.resolve(__dirname, 'src/startReactNavigation.ts'),
        ),
      },
    },
  },
  optimizeDeps: {
    include: devOptimizedDeps,
  },
  server: {
    // CodeYun is used from other devices on the LAN; keep the dev entry reachable by IPv4.
    host: lingnet2Target ? '127.0.0.1' : '0.0.0.0',
    port: 5173,
    strictPort: true,
    allowedHosts: ['code4101.com'],
    fs: { allow: [path.resolve(__dirname, '..'), lingnetWeb] },
    watch: {
      ignored: [
        file => file === lingnetStandalone || file.startsWith(`${lingnetStandalone}/`),
        '**/dist/**',
        '**/node_modules/.vite/**',
        '**/node_modules/.vite-codeyun/**',
        '**/public/flyfish-viewer-assets.json',
        '**/public/vendor/**',
      ],
    },
    proxy: {
      ...(lingnet2Target ? { '^/cluster/lingnet-preview(?:[/?]|$)': { target: lingnet2Target, changeOrigin: true } } : {}),
      '/api': {
        target: devBackendTarget,
        changeOrigin: true,
        ws: true,
        // rewrite: (path) => path.replace(/^\/api/, ''), // Don't rewrite if backend uses /api prefix
      },
      '/static': {
        target: devBackendTarget,
        changeOrigin: true,
      },
    },
  },
}))
