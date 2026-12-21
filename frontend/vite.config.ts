import { defineConfig } from 'vite'
import { fileViewerRenderers } from '@file-viewer/vite-plugin'
import path from 'path'
import { offlineLibraryPlugin } from './tooling/offlineLibraryPlugin'
import { viewportUnitFallback } from './tooling/viewportUnitFallback'
import { publicViewportFallback } from './tooling/publicViewportFallback'
import { stableSharedChunks } from './tooling/stableSharedChunks'

const devBackendTarget = process.env.CODEYUN_DEV_BACKEND_TARGET || 'http://127.0.0.1:8000'
const devOptimizedDeps = [
  '@file-viewer/preset-lite',
  '@file-viewer/preset-office',
  '@file-viewer/renderer-archive',
  '@file-viewer/renderer-email',
  '@file-viewer/react',
  '@visimer/core',
  '@visimer/dom',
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
]

// https://vitejs.dev/config/
export default defineConfig(() => ({
  cacheDir: 'node_modules/.vite-codeyun',
  css: { postcss: { plugins: [viewportUnitFallback()] } },
  // Keep classic worker bundles self-contained; administrative data stays off the page's initial bundle.
  worker: { rollupOptions: { output: { inlineDynamicImports: true } } },
  plugins: [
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
    },
    dedupe: ['mermaid', 'echarts', 'zrender', 'vue'],
  },
  build: {
    manifest: true,
    reportCompressedSize: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      input: {
        main: path.resolve(__dirname, 'index.html'),
        attendanceFeedback: path.resolve(__dirname, 'attendance-feedback/index.html'),
        bilibiliPanel: path.resolve(__dirname, 'bilibili-panel/index.html'),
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
    host: '0.0.0.0',
    port: 5173,
    strictPort: true,
    allowedHosts: ['code4101.com'],
    fs: { allow: [path.resolve(__dirname, '..')] },
    watch: {
      ignored: [
        '**/dist/**',
        '**/node_modules/.vite/**',
        '**/node_modules/.vite-codeyun/**',
        '**/public/flyfish-viewer-assets.json',
        '**/public/vendor/**',
      ],
    },
    proxy: {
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
      // LingNet is served under its production mount (/lingnet) by the backend
      // ingress; dev must forward that mount as well or the bridge script falls
      // through to the SPA HTML response and the workspace cannot connect.
      '/lingnet': {
        target: devBackendTarget,
        changeOrigin: true,
        ws: true,
      },
    },
  },
}))
