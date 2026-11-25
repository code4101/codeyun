import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

async function loadRouter({ access } = {}) {
  const result = await build({
    stdin: { contents: `import createRouter from './src/router/index.ts'; export default createRouter();
      export { AppGate } from './src/layout/AppGate.tsx';
      export { getAppGateState } from './src/router/appGateState.ts';
      export { findNativePage } from './src/router/nativePages.ts';
      export { installRouteAuthorization } from './src/router/routeAuthorization.ts';`, resolveDir: root },
    alias: { '@': path.join(root, 'src') },
    loader: { '.css': 'empty', '.module.css': 'empty' },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external', logLevel: 'silent',
    plugins: [{ name: 'startup-test', setup(builder) {
      builder.onResolve({ filter: /\?url$/ }, args => ({ path: args.path, namespace: 'asset-url' }))
      builder.onLoad({ filter: /.*/, namespace: 'asset-url' }, args => ({ contents: args.path, loader: 'text' }))
      builder.onResolve({ filter: /\.html\?raw$/ }, args => ({
        path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: 'html-source',
      }))
      builder.onLoad({ filter: /.*/, namespace: 'html-source' }, async ({ path: file }) => ({
        contents: await readFile(file, 'utf8'), loader: 'text',
      }))
      // Exercise router construction without rendering components or touching browser history.
      if (access) {
        builder.onLoad({ filter: /[/\\]store[/\\](userStore|featureAccessStore)\.ts$/ }, ({ path: file }) => ({
          contents: file.endsWith('userStore.ts')
            ? 'export const accountSessionKey = Symbol(); export const useUserStore = () => globalThis.__routeAccessTest.user'
            : 'export const featureAccessSessionKey = Symbol(); export const useFeatureAccessStore = () => globalThis.__routeAccessTest.feature',
          loader: 'js',
        }))
        builder.onLoad({ filter: /[/\\]router[/\\]routeLoadRecovery\.ts$/ }, () => ({
          contents: 'export const installRouteLoadRecovery = () => {}; export const routeLoadError = null; export const reloadCurrentPage = () => {}', loader: 'js',
        }))
      }
      builder.onLoad({ filter: /\.vue$/ }, () => ({
        contents: 'export default { setup() { globalThis.__routeAccessTest?.mounted.push("business"); return () => "business-page" } }',
        loader: 'js',
      }))
      builder.onLoad({ filter: /[/\\]router[/\\]index\.ts$/ }, async ({ path: file }) => ({
        contents: (await readFile(file, 'utf8')).replaceAll('createWebHistory', 'createMemoryHistory'), loader: 'ts',
      }))
      builder.onLoad({ filter: /[/\\]plugins[/\\](index|permissions)\.ts$/ }, async ({ path: file }) => {
        let source = await readFile(file, 'utf8')
        const imports = []
        const globs = file.endsWith('permissions.ts')
          ? [['pluginPermissionFiles', 'permissionRegistry.json']]
          : [['pluginModuleFiles', 'index.ts']]
        for (const [variable, filename] of globs) {
          const entries = []
          for (const entry of await readdir(path.join(root, 'src/plugins/modules'), { withFileTypes: true })) {
            if (!entry.isDirectory()) continue
            const relative = `./modules/${entry.name}/${filename}`
            try { await readFile(path.resolve(path.dirname(file), relative)) } catch (error) {
              if (error.code === 'ENOENT') continue
              throw error
            }
            const name = `pluginFile${imports.length}`
            imports.push(`import * as ${name} from ${JSON.stringify(relative)}`)
            entries.push(`${JSON.stringify(relative)}: ${name}`)
          }
          source = source.replace(new RegExp(`const ${variable} = import\\.meta\\.glob[\\s\\S]*?\\n\\)`), `const ${variable} = {${entries.join(',')}}`)
        }
        return { contents: `${imports.join('\n')}\n${source}`, loader: 'ts' }
      })
    } }],
  })
  const module = { exports: {} }
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(path.join(root, 'package.json')), module, module.exports)
  if (access) module.exports.installRouteAuthorization(module.exports.default, {
    user: () => access.user,
    access: () => access.feature,
    ensureVerified: () => access.feature.ensureVerified(),
  })
  return module.exports
}

function renderGate({ default: router, AppGate, getAppGateState }, { user, feature }) {
  const state = getAppGateState(router.currentRoute.value, user, feature, '')
  return renderToStaticMarkup(createElement(AppGate, {
    state, isAuthenticated: user.isAuthenticated, startedAt: 0,
    mainFrame: createElement('main', { id: 'probe-main-frame' }),
    detail: feature.isVerificationPending ? '正在重试权限检查。' : '',
  }))
}

test('all registered routes pass the real startup permission check', async () => {
  const module = { exports: await loadRouter() }
  const router = module.exports.default
  assert.ok(router.resolve('/tools/globe').matched.length)
  for (const [url, defaultUi, supportsContentOnly] of [
    ['/tools/globe', undefined, undefined],
    ['/kq5034/sheet/6?view=lookup', 0, true],
    ['/kq5034/workbook/3?sheet=6', 0, true],
    ['/sheet/6', 1, true],
    ['/reader?id=12', 1, true],
    ['/notes/project-graph', undefined, true],
    ['/notes/library', undefined, true],
  ]) {
    const { meta } = router.resolve(url)
    assert.equal(meta.defaultUi, defaultUi, url)
    assert.equal(meta.supportsContentOnly, supportsContentOnly, url)
  }
  assert.equal(router.getRoutes().filter(route => route.path.startsWith('/standalone')).length, 1, 'standalone is only a compatibility redirect')
  for (const prefix of ['', '/standalone']) {
    for (const path of ['/system/accounts', '/system/my-account', '/system/storage']) {
      assert.ok(router.resolve(`${prefix}${path}`).matched.length, `missing system page: ${prefix}${path}`)
    }
  }
  assert.equal(router.getRoutes().some(route => /^\/(standalone\/)?admin\//.test(route.path)), false, 'old admin page URLs are removed without redirects')
  for (const route of router.getRoutes()) {
    if (typeof route.redirect !== 'string') continue
    const target = router.resolve(route.redirect)
    assert.ok(target.matched.length, `redirect target missing: ${route.redirect}`)
  }
})

test('native author routes retain legacy matcher params, permissions, and URL state', async () => {
  const { default: router, findNativePage } = await loadRouter()
  for (const href of [
    '/paper-research/authors',
    '/PAPER-RESEARCH/Authors/%E4%BD%9C%E8%80%85%2F1/?q=Lin&q=James&flag&ui=1#evidence',
  ]) {
    const native = findNativePage(new URL(href, 'https://codeyun.invalid'))
    const legacy = router.resolve(href)
    assert.ok(native, href)
    assert.equal(native.name, legacy.name)
    assert.equal(native.meta.permissionKey, 'paper-research.papers')
    assert.equal(native.meta.requiresAuth, true)
    assert.equal(native.menuPath, null)
    assert.deepEqual({ ...native.params }, { ...legacy.params })
    assert.deepEqual({ ...native.query }, { ...legacy.query })
    assert.equal(native.hash, legacy.hash)
    assert.equal(native.fullPath, legacy.fullPath)
  }
  for (const path of ['/paper-research/authors//two', '/paper-research/authors/a/b']) {
    assert.equal(findNativePage(new URL(path, 'https://codeyun.invalid')), undefined, path)
  }
})

test('public resource links resolve directly through React with the original presentation defaults', async () => {
  const { findNativePage } = await loadRouter()
  for (const [path, name, ui] of [
    ['/workbook/3?sheet=6', 'PublicWorkbookResource', 1],
    ['/sheet/6', 'PublicSheetResource', 1],
    ['/kq5034/workbook/3', 'IndependentAttendanceWorkbookResource', 0],
    ['/kq5034/sheet/6?view=lookup', 'IndependentAttendanceSheetResource', 0],
    ['/doc/shared-id', 'NoteDocResource', 1],
    ['/fanxiu-resource/item/123', 'FanxiuResource', 1],
  ]) {
    const page = findNativePage(new URL(path, 'https://codeyun.invalid'))
    assert.equal(page?.name, name, path)
    assert.equal(page.meta.defaultUi, ui)
    assert.equal(page.meta.skipFeatureAccess, true)
    assert.equal(typeof page.meta.reactRoute, 'function')
  }
})

test('denied routes render 403 at the requested URL without mounting business pages', async () => {
  const access = {
    user: { isAuthenticated: true, user: {}, isAdmin: false },
    feature: { isVerified: true, context: { subject: { is_superuser: false } }, isAllowed: () => false },
    mounted: [],
  }
  globalThis.__routeAccessTest = access
  globalThis.document = { title: '' }
  try {
    const modules = await loadRouter({ access })
    const { default: router } = modules
    for (const [legacy, canonical] of [
      ['/attendance/workbook/22?sheet=62623&view=lookup#row7', '/kq5034/workbook/22?sheet=62623&view=lookup#row7'],
      ['/attendance/sheet/62623?view=lookup', '/kq5034/sheet/62623?view=lookup'],
      ['/standalone/notes/calendar?ui=0&keep=yes#day', '/notes/center?ui=0&keep=yes&tab=calendar#day'],
      ['/standalone/tools/globe?ui=2#map', '/tools/globe?ui=2#map'],
      ['/attendance-feedback?course=5034#form', '/kq5034/feedback?course=5034#form'],
      ['/attendance/configs?tab=account', '/kq5034/configs?tab=account'],
      ['/standalone/attendance/orders?order=12#detail', '/kq5034/orders?order=12&ui=1#detail'],
      ['/cluster/hardware-temperature?ui=0', '/cluster/runtime?ui=0#hardware-temperature'],
      ['/tools/hardware-temperature?ui=0', '/cluster/runtime?ui=0#hardware-temperature'],
    ]) {
      await router.push(legacy)
      assert.equal(router.currentRoute.value.fullPath, canonical)
      assert.ok(router.currentRoute.value.matched.length)
      assert.equal(router.currentRoute.value.meta.accessDenied, canonical.includes('/configs') || canonical.includes('/orders') || canonical.includes('/notes/center') || canonical.includes('/tools/globe') || canonical.includes('/cluster/runtime'))
    }
    for (const prefix of ['', '/standalone']) {
      await router.push(`${prefix}/system/my-account?tab=storage#usage`)
      assert.equal(router.currentRoute.value.fullPath, `/system/my-account?tab=storage${prefix ? '&ui=1' : ''}#usage`)
      assert.equal(router.currentRoute.value.meta.accessDenied, true, 'system pages enforce feature permissions')
    }
    const render = () => renderGate(modules, access)
    for (const url of ['/tools/globe?view=china#map', '/standalone/tools/globe?view=china#map']) {
      await router.push(url)
      assert.equal(router.currentRoute.value.fullPath, url.startsWith('/standalone/') ? '/tools/globe?view=china&ui=1#map' : url)
      assert.equal(router.currentRoute.value.meta.accessDenied, true)
      assert.match(await render(), /data-page-access="denied"/)
      assert.doesNotMatch(await render(), /probe-main-frame/)
      assert.deepEqual(access.mounted, [])
    }
    router.addRoute({ path: '/test-admin', component: {}, meta: { requiresAdmin: true, skipFeatureAccess: true } })
    await router.push('/test-admin?tab=users#list')
    assert.equal(router.currentRoute.value.fullPath, '/test-admin?tab=users#list')
    assert.equal(router.currentRoute.value.meta.accessDenied, true)
    router.addRoute({ path: '/test-unmapped', component: {} })
    await router.push('/test-unmapped')
    assert.equal(router.currentRoute.value.meta.accessDenied, true)
    await router.push('/doc/public-note')
    assert.equal(router.currentRoute.value.meta.accessDenied, false)
    access.feature.isAllowed = () => true
    for (const path of ['/tools/downloads', '/system/url-compatibility']) {
      await router.push(path)
      assert.equal(router.currentRoute.value.meta.accessDenied, true)
      assert.match(await render(), /data-page-access="denied"/)
      assert.deepEqual(access.mounted, [])
    }
    await router.push('/tools/globe?view=china#map')
    assert.equal(router.currentRoute.value.meta.accessDenied, false)
    assert.doesNotMatch(await render(), /data-page-access="denied"/)
    assert.match(render(), /probe-main-frame/)
    access.feature.isAllowed = () => false
    await router.push('/tools/globe?view=world#map')
    assert.equal(router.currentRoute.value.meta.accessDenied, true)
    const returned = new Promise(resolve => { const stop = router.afterEach(() => { stop(); resolve() }) })
    router.back()
    await returned
    assert.equal(router.currentRoute.value.fullPath, '/tools/globe?view=china#map')
    assert.equal(router.currentRoute.value.meta.accessDenied, true)
  } finally {
    delete globalThis.__routeAccessTest
    delete globalThis.document
  }
})

test('startup shell preserves errors and tracks total wait independently of resource timings', async () => {
  const html = await readFile(path.join(root, 'index.html'), 'utf8')
  const source = [...html.matchAll(/<script>\s*([\s\S]*?)<\/script>/g)]
    .map(match => match[1]).find(script => script.includes('const resourceState'))
  function harness() {
    const handlers = new Map()
    const elements = new Map()
    const timers = new Map()
    let now = 0, observeResources
    class PerformanceObserver {
      constructor(callback) { observeResources = callback }
      observe() {}
      disconnect() {}
    }
    const window = { PerformanceObserver, location: { href: 'https://example.test/' }, addEventListener(name, callback) {
      handlers.set(name, [...(handlers.get(name) ?? []), callback])
    } }
    const document = { getElementById(id) {
      if (!elements.has(id)) elements.set(id, { textContent: '' })
      return elements.get(id)
    } }
    new Function('window', 'document', 'Element', 'performance', 'setInterval', 'clearInterval', 'PerformanceObserver', source)(
      window, document, class {}, { now: () => now },
      callback => { timers.set(1, callback); return 1 }, id => timers.delete(id), PerformanceObserver,
    )
    return {
      emit: (name, event = {}) => handlers.get(name)?.forEach(callback => callback(event)),
      detail: () => elements.get('app-shell-loading-detail').textContent,
      elapsed: () => elements.get('app-shell-loading-elapsed').textContent,
      advance: value => { now = value; timers.forEach(callback => callback()) },
      resource: entry => observeResources({ getEntries: () => [entry] }),
      timerCount: () => timers.size,
    }
  }
  const sync = harness()
  sync.emit('error', { message: 'startup failed' })
  sync.emit('codeyun:module-loaded')
  assert.equal(sync.detail(), 'startup failed')
  const async = harness()
  async.emit('unhandledrejection', { reason: new Error('async startup failed') })
  assert.equal(async.detail(), 'async startup failed')
  const mounted = harness()
  mounted.emit('codeyun:app-mounted')
  mounted.emit('error', { message: 'later unrelated error' })
  assert.equal(mounted.detail(), '')
  const navigating = harness()
  navigating.emit('codeyun:startup-phase', { detail: '正在确认页面访问权限。' })
  navigating.emit('codeyun:module-loaded')
  assert.equal(navigating.detail(), '')
  const waiting = harness()
  waiting.advance(5000)
  assert.equal(waiting.elapsed(), '总等待 5 秒', 'no resource completion is needed to update the clock')
  waiting.resource({ name: 'https://example.test/assets/main.js', initiatorType: 'script', duration: 1500, transferSize: 5120 })
  assert.equal(waiting.detail(), '最近完成：脚本 assets/main.js')
  assert.equal(waiting.elapsed(), '总等待 5 秒')
  waiting.emit('codeyun:startup-phase', { detail: '正在确认页面访问权限。' })
  waiting.advance(8000)
  assert.equal(waiting.elapsed(), '总等待 8 秒', 'phase transitions retain the original navigation clock')
  waiting.emit('codeyun:app-mounted')
  assert.equal(waiting.timerCount(), 0)
  waiting.advance(10000)
  assert.equal(waiting.elapsed(), '总等待 8 秒')
  const failed = harness()
  failed.advance(2500)
  failed.emit('error', { message: 'startup failed' })
  assert.equal(failed.timerCount(), 0)
  failed.advance(9000)
  assert.equal(failed.elapsed(), '总等待 2 秒', 'terminal failures stop their clock')
})

test('admin page downloads once in parallel with permission verification and fails closed', async () => {
  let finishVerification
  const access = {
    user: { isAuthenticated: true },
    feature: { isVerified: false, context: { subject: { is_superuser: true } }, isAllowed: () => true,
      ensureVerified: () => new Promise(resolve => { finishVerification = resolve }) },
    mounted: [],
  }
  globalThis.__routeAccessTest = access
  globalThis.document = { title: '' }
  try {
    const modules = await loadRouter({ access })
    const { default: router } = modules
    let downloads = 0
    router.addRoute({ path: '/test-parallel-admin', meta: { requiresAdmin: true, skipFeatureAccess: true },
      component: () => { downloads++; return Promise.resolve({ setup() { access.mounted.push('admin'); return () => 'admin-page' } }) } })
    const navigation = router.push('/test-parallel-admin')
    await new Promise(resolve => setTimeout(resolve, 0))
    assert.equal(downloads, 1, 'download starts before permission verification finishes')
    assert.deepEqual(access.mounted, [])
    access.feature.error = 'network error'
    finishVerification()
    await navigation
    assert.equal(router.currentRoute.value.path, '/test-parallel-admin')
    assert.equal(downloads, 1, 'Vue Router reuses the in-flight preload')
    const render = () => renderGate(modules, access)
    access.feature.isVerificationPending = true
    const retrying = await render()
    assert.match(retrying, /正在重试权限检查/)
    assert.doesNotMatch(retrying, /暂时无法确认页面访问权限|probe-main-frame/)
    access.feature.isVerificationPending = false
    assert.match(await render(), /暂时无法确认页面访问权限/)
    assert.deepEqual(access.mounted, [])
    access.feature.isVerified = true
    assert.match(await render(), /probe-main-frame/)
    access.feature.context.subject.is_superuser = false
    assert.doesNotMatch(await render(), /probe-main-frame/)
  } finally {
    delete globalThis.__routeAccessTest
    delete globalThis.document
  }
})

test('both account entry paths accept only local return URLs', async () => {
  const result = await build({
    entryPoints: [path.join(root, 'src/standard/account/authRedirect.ts')],
    bundle: true, write: false, format: 'esm',
  })
  const { authRedirectPath } = await import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString('base64')}`)
  const origin = 'https://code4101.com'
  assert.equal(authRedirectPath('/tools/downloads?filter=win#file', origin), '/tools/downloads?filter=win#file')
  for (const target of [undefined, ['/allowed'], 'https://other.invalid/', '//other.invalid/', '/\\other.invalid/', '/\t/other.invalid/', '/page/..//other.invalid/']) {
    assert.equal(authRedirectPath(target, origin), '/', String(target))
  }
})

test('account sessions coalesce reads and discard late profile, refresh and login responses', async () => {
  const result = await build({
    entryPoints: [path.join(root, 'src/features/account/accountSession.ts')], bundle: true, write: false,
    alias: { '@': path.join(root, 'src') },
    platform: 'node', format: 'cjs', packages: 'external', metafile: true,
    plugins: [{ name: 'profile-api', setup(builder) {
      builder.onResolve({ filter: /^@\/api$/ }, () => ({ path: 'api', namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({ contents: 'export default globalThis.__profileApi', loader: 'js' }))
    } }],
  })
  assert.ok(!Object.keys(result.metafile.inputs).some(file => file.includes('/store/')))
  assert.ok(!Object.values(result.metafile.outputs)
    .flatMap(output => output.imports).some(({ path }) => /^(vue|pinia)(?:\/|$)/.test(path)))
  let finish
  let finishPost
  let calls = 0
  let posts = 0
  const storage = new Map()
  globalThis.localStorage = {
    getItem: key => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  }
  globalThis.__profileApi = { defaults: { headers: { common: {} } },
    get: () => { calls++; return new Promise(resolve => { finish = resolve }) },
    post: () => { posts++; return new Promise(resolve => { finishPost = resolve }) },
  }
  try {
    const module = { exports: {} }
    new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(path.join(root, 'package.json')), module, module.exports)
    const session = module.exports.createAccountSession()
    session.setTokens('first-session', 'old-refresh')
    const first = session.fetchUserProfile()
    const duplicate = session.fetchUserProfile()
    assert.equal(calls, 1)
    finish({ data: { username: 'first' } })
    await Promise.all([first, duplicate])
    assert.equal(session.getSnapshot().user.username, 'first')
    const stale = session.fetchUserProfile()
    const refresh = session.refreshAccessToken()
    assert.equal(refresh, session.refreshAccessToken())
    assert.equal(posts, 1)
    session.logout()
    session.setTokens('second-session')
    finish({ data: { username: 'first' } })
    finishPost({ data: { access_token: 'old-renewal' } })
    await stale
    assert.equal(await refresh, false)
    assert.equal(session.getSnapshot().user, null)
    assert.equal(storage.get('token'), 'second-session')
    assert.ok(!storage.has('refresh_token'))

    const login = session.login('old-account', 'fixture')
    session.logout()
    finishPost({ data: { access_token: 'old-login' } })
    assert.equal(await login, false)
    assert.ok(!storage.has('token'))
    assert.equal(session.getSnapshot().loading, false)
  } finally {
    delete globalThis.localStorage
    delete globalThis.__profileApi
  }
})

test('API session refresh works without Pinia and retries each waiting request once', async () => {
  const result = await build({
    entryPoints: [path.join(root, 'src/api/index.ts')],
    alias: { '@': path.join(root, 'src') },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external', metafile: true,
  })
  assert.ok(!Object.keys(result.metafile.inputs).some(file => file.endsWith('/store/userStore.ts')))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(path.join(root, 'package.json')), module, module.exports)
  const { default: api, configureSessionRefresh } = module.exports
  let token = 'expired'
  let generation = 0
  let renewals = 0
  let finishRefresh
  let signalRefresh
  const refreshStarted = new Promise(resolve => { signalRefresh = resolve })
  globalThis.localStorage = { getItem: () => token }
  try {
    configureSessionRefresh(() => {
      renewals++
      signalRefresh()
      return new Promise(resolve => { finishRefresh = resolve })
    }, () => generation)
    const attempts = []
    api.defaults.adapter = async config => {
      const authorization = config.headers.get('Authorization')
      attempts.push([config.url, authorization])
      if (config.url === '/allowed' && authorization === 'Bearer renewed') {
        return { config, status: 200, headers: {}, data: true }
      }
      throw Object.assign(new Error('401'), { config, response: { status: 401, headers: {} } })
    }
    const allowed = api.get('/allowed')
    const denied = api.get('/denied')
    const deniedResult = assert.rejects(denied, /401/)
    await refreshStarted
    await assert.rejects(api.post('/auth/login/json', {}), /401/)
    token = 'renewed'
    finishRefresh(token)
    assert.equal((await allowed).data, true)
    await deniedResult
    assert.equal(renewals, 1)
    for (const path of ['/allowed', '/denied']) {
      assert.deepEqual(attempts.filter(([url]) => url === path).map(([, header]) => header), ['Bearer expired', 'Bearer renewed'])
    }

    const nextRefresh = new Promise(resolve => { signalRefresh = resolve })
    token = 'expired-again'
    const stale = assert.rejects(api.post('/old-account-write', {}), /401/)
    await nextRefresh
    generation += 1
    token = 'another-account'
    finishRefresh(token)
    await stale
    assert.deepEqual(attempts.filter(([url]) => url === '/old-account-write'), [['/old-account-write', 'Bearer expired-again']])
  } finally {
    delete globalThis.localStorage
  }
})
