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

async function loadNavigation() {
  const result = await build({
    stdin: { contents: `export { AppGate } from './src/layout/AppGate.tsx';
      export { getAppGateState } from './src/router/appGateState.ts';
      export { getMatchedPermissionKey } from './src/router/routeAccess.ts';
      export { pageRegistry } from './src/router/appPageCatalog.ts';
      export { findNativePage } from './src/router/nativePages.ts';
      export { compatibilityRoutes } from './src/router/compatibilityRoutes.ts';
      export { followCompatibilityUrl } from './src/router/resolveCompatibility.ts';`, resolveDir: root },
    alias: { '@': path.join(root, 'src') },
    loader: { '.css': 'empty', '.module.css': 'empty' },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external', logLevel: 'silent',
    plugins: [{ name: 'startup-test', setup(builder) {
      // This suite checks route metadata. Browser tests load the view chunks.
      builder.onResolve({ filter: /.*/ }, args => args.kind === 'dynamic-import'
        ? { path: args.path, external: true } : undefined)
      builder.onResolve({ filter: /\?url$/ }, args => ({ path: args.path, namespace: 'asset-url' }))
      builder.onLoad({ filter: /.*/, namespace: 'asset-url' }, args => ({ contents: args.path, loader: 'text' }))
      builder.onResolve({ filter: /\.html\?raw$/ }, args => ({
        path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: 'html-source',
      }))
      builder.onLoad({ filter: /.*/, namespace: 'html-source' }, async ({ path: file }) => ({
        contents: await readFile(file, 'utf8'), loader: 'text',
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
  return module.exports
}

const origin = 'https://codeyun.invalid'
const url = href => new URL(href, origin)

function renderGate({ AppGate, getAppGateState }, page, { user, feature }) {
  const state = getAppGateState(page, user, feature, '')
  return renderToStaticMarkup(createElement(AppGate, {
    state, isAuthenticated: user.isAuthenticated, startedAt: 0,
    mainFrame: createElement('main', { id: 'probe-main-frame' }),
    detail: feature.isVerificationPending ? '正在重试权限检查。' : '',
  }))
}

test('all registered pages resolve through React with explicit permission coverage', async () => {
  const { pageRegistry, findNativePage, getMatchedPermissionKey, compatibilityRoutes, followCompatibilityUrl } = await loadNavigation()
  for (const registered of pageRegistry) {
    const path = registered.canonicalPath.replace(/:\w+/g, '123')
    const page = findNativePage(url(path))
    assert.equal(page?.name, registered.routeName, path)
    assert.equal(typeof page.meta.reactRoute, 'function', path)
    assert.ok(page.meta.skipFeatureAccess || getMatchedPermissionKey(page), path)
  }
  for (const [path, defaultUi, supportsContentOnly] of [
    ['/tools/globe', undefined, undefined],
    ['/tools/interface-patterns', undefined, undefined],
    ['/kq5034/sheet/6?view=lookup', 0, true],
    ['/kq5034/workbook/3?sheet=6', 0, true],
    ['/sheet/6', 1, true],
    ['/reader?id=12', 1, true],
    ['/notes/project-graph', undefined, true],
    ['/notes/library', undefined, true],
  ]) {
    const { meta } = findNativePage(url(path))
    assert.equal(meta.defaultUi, defaultUi, path)
    assert.equal(meta.supportsContentOnly, supportsContentOnly, path)
  }
  assert.equal(pageRegistry.some(page => /^\/(standalone|admin)\//.test(page.canonicalPath)), false)
  for (const rule of compatibilityRoutes) {
    if (rule.prefix) continue
    assert.ok(findNativePage(followCompatibilityUrl(url(rule.path)).url), rule.path)
  }
})

test('author routes preserve encoded params, repeated queries and URL state', async () => {
  const { findNativePage } = await loadNavigation()
  const path = '/PAPER-RESEARCH/Authors/%E4%BD%9C%E8%80%85%2F1/?q=Lin&q=James&flag&ui=1#evidence'
  const native = findNativePage(url(path))
  assert.ok(findNativePage(url('/paper-research/authors')))
  assert.equal(native.meta.permissionKey, 'paper-research.papers')
  assert.equal(native.meta.requiresAuth, true)
  assert.equal(native.menuPath, null)
  assert.deepEqual(Object.values(native.params), ['作者/1'])
  assert.deepEqual({ ...native.query }, { q: ['Lin', 'James'], flag: null, ui: '1' })
  assert.equal(native.hash, '#evidence')
  assert.equal(native.fullPath, path)
  for (const path of ['/paper-research/authors//two', '/paper-research/authors/a/b']) {
    assert.equal(findNativePage(url(path)), undefined, path)
  }
})

test('public resource links resolve directly through React with the original presentation defaults', async () => {
  const { findNativePage } = await loadNavigation()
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

test('compatibility preserves address state and delegates permissions to the canonical page', async () => {
  const modules = await loadNavigation()
  const access = {
    user: { isAuthenticated: true },
    feature: { isVerified: true, context: { subject: { is_superuser: false } }, isAllowed: () => false },
  }
  for (const [old, canonical] of [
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
    const target = modules.followCompatibilityUrl(url(old)).url
    const page = modules.findNativePage(target)
    assert.equal(page?.fullPath, canonical)
    const html = renderGate(modules, page, access)
    const denied = /\/(configs|orders|center|globe|runtime)(?:[?#]|$)/.test(canonical)
    assert.equal(html.includes('data-page-access="denied"'), denied, canonical)
    assert.equal(html.includes('probe-main-frame'), !denied, canonical)
  }
  for (const path of ['/system/accounts', '/system/my-account', '/system/storage']) {
    for (const prefix of ['', '/standalone']) {
      const page = modules.findNativePage(modules.followCompatibilityUrl(url(prefix + path)).url)
      assert.match(renderGate(modules, page, access), /data-page-access="denied"/)
    }
  }
  access.feature.isAllowed = () => true
  const page = modules.findNativePage(url('/tools/globe?view=china#map'))
  assert.match(renderGate(modules, page, access), /probe-main-frame/)
  for (const path of ['/tools/downloads', '/system/url-compatibility']) {
    assert.match(renderGate(modules, modules.findNativePage(url(path)), access), /data-page-access="denied"/)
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

test('admin permission verification fails closed and can recover', async () => {
  const modules = await loadNavigation()
  const page = modules.findNativePage(url('/system/url-compatibility'))
  const access = {
    user: { isAuthenticated: true },
    feature: { isVerified: false, isVerificationPending: true, error: 'network error',
      context: { subject: { is_superuser: true } }, isAllowed: () => true },
  }
  const render = () => renderGate(modules, page, access)
  assert.match(render(), /正在重试权限检查/)
  assert.doesNotMatch(render(), /暂时无法确认页面访问权限|probe-main-frame/)
  access.feature.isVerificationPending = false
  assert.match(render(), /暂时无法确认页面访问权限/)
  access.feature.isVerified = true
  assert.match(render(), /probe-main-frame/)
  access.feature.context.subject.is_superuser = false
  assert.doesNotMatch(render(), /probe-main-frame/)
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
