import { createRequire } from 'node:module'
import { defineConfig, normalizePath } from 'vite'
import { fileViewerRenderers } from '@file-viewer/vite-plugin'
import path from 'path'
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

const { lingnetVersionPlugin } = createRequire(import.meta.url)(path.join(lingnetWeb, 'build-version.cjs'))

const devOptimizedDeps = [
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
    // The Lingnet adapters still use Vue's precompiled runtime.
    __VUE_OPTIONS_API__: true,
    __VUE_PROD_DEVTOOLS__: false,
    __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false,
  },
  cacheDir: 'node_modules/.vite-codeyun',
  css: { postcss: { plugins: [viewportUnitFallback()] } },
  // Keep classic worker bundles self-contained; administrative data stays off the page's initial bundle.
  worker: { rollupOptions: { output: { inlineDynamicImports: true } } },
  plugins: [
    lingnetVersionPlugin(lingnetWeb, __dirname, { hostMarkdown: true, excludeStandalone: true }),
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
      '#lingnet-session-panels-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneSessionPanelViews.ts'),
      '#lingnet-ui-feedback-fallback': path.resolve(__dirname, 'src/plugins/modules/lingnet/standaloneUiFeedback.ts'),
    },
    // 灵网源码在仓库外，第三方依赖一律按宿主的 node_modules 解析。
    dedupe: ['vue', 'mermaid', 'echarts', 'zrender'],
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
