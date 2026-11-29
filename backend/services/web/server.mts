import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { createServer, type IncomingMessage, type OutgoingHttpHeaders, type ServerResponse } from 'node:http'
import { unescape as decodePath } from 'node:querystring'
import { createMystiaCatalogHandler, mystiaCatalogPath } from '../mystia/http.mts'
import { createMystiaAssetHandler, mystiaAssetPrefix, type MystiaAssetSource } from '../mystia/assets.mts'
import { mystiaKinds } from '../mystia/catalog.mts'
import { createTheaterCatalogReader } from '../volcano_princess/catalog.mts'
import { createVolcanoAudioHandler, isVolcanoAudioPath } from '../volcano_princess/http.mts'
import { createExchangeRatesHandler, exchangeRatesPath } from '../reference_data/http.mts'
import { createMusicInstrumentRegistryHandler, musicInstrumentRegistryPath } from '../music_tools/http.mts'
import { createMusicJobMediaReader, isMusicJobMediaRead, musicJobMediaType, type MusicMediaRoots } from '../music_tools/job-media.mts'
import { createOpenScoreDetailHandler, isOpenScoreDetail, openScoresPath, readOpenScoreCatalog,
  type OpenScoreCacheConfig } from '../music_tools/open_scores.mts'
import { createFeatureAccessCheck } from './feature-access.mts'
import { createPythonForwarder, type JsonProjection } from './forward-python.mts'
import { createTheaterImageHandler, isTheaterImagePath } from '../volcano_princess/theater-images.mts'
import { createFurnaceHandler, isFurnacePath } from '../zaohua/furnaces.mts'
import { createFreebillInterpretRuleProjection, freebillInterpretRulesPath } from '../freebill/interpret-rules.mts'
import { freebillDashboardPath, freebillDashboardProgramPath, freebillDashboardProjection } from '../freebill/dashboard.mts'
import { freebillBranchRecordsPath, freebillFiltersPath, freebillFiltersProjection,
  freebillRecordsPath, freebillRecordsProjection } from '../freebill/records.mts'
import { calendarWorkloadPath, calendarWorkloadProjection } from '../notes/calendar-workload.mts'
import { calendarMemosPath, calendarMemosProjection, createCalendarMemoReader } from '../notes/calendar-memos.mts'
import { preparationEvidencePath, preparationEvidenceProjection,
  preparationOverviewPath, preparationOverviewProjection } from '../notes/preparation.mts'
import { calendarSummaryPath, calendarSummaryProjection } from '../notes/calendar-summary.mts'
import { noteCategoryPalettePaths, noteCategoryPaletteProjection } from '../notes/category-palette.mts'
import { createPaperDiscoveryReader, paperDiscoveryPath } from '../paper_research/discovery.mts'
import { createPaperFileReader, isPaperFileRead, paperFileMediaType } from '../paper_research/media.mts'
import { paperReferencesPath, paperReferencesProjection } from '../paper_research/references.mts'
import { paperAnalysisPath, paperAnalysisProjection } from '../paper_research/analysis.mts'
import { paperArticlePath, paperArticleProjection } from '../paper_research/article.mts'
import { paperCatalogPath, paperCatalogProjection } from '../paper_research/catalog.mts'
import { paperAuthorSearchPath, paperAuthorSearchProjection } from '../paper_research/author-search.mts'
import { accountUsagePath, accountUsageProjection } from '../resources/account-usage.mts'
import { tcgCardsPath, tcgCardsProjection, tcgMetaPath, tcgMetaProjection } from '../pokemon_tcg/catalog.mts'
import { createTcgImageReader, tcgImageMediaType, tcgImagePrefix } from '../pokemon_tcg/images.mts'
import { createPaperReadingItemsReader, paperReadingItemsRoute } from '../paper_research/reading-items.mts'
import { createHostedPdfReader, hostedPdfMediaType, isHostedPdfRead } from '../library/hosted-pdf.mts'
import { pdfSearchPath, pdfSearchProjection } from '../library/pdf-search.mts'
import { musicScoreDetailPath, musicScoreDetailProjection, musicScoreListPath,
  musicScoreListProjection } from '../music_tools/job-scores.mts'
import { createEbookResourceReader, ebookResourceMediaType, isEbookResourceRead } from '../library/ebook-resources.mts'
import { ebookDetailPath, ebookDetailProjection, ebookListPath, ebookListProjection } from '../library/ebook-views.mts'
import { skillBookReadingPath, skillBookReadingProjection } from '../library/skill-book-reading.mts'
import { jobExportPath, jobExportProjection } from '../job_intel/export.mts'
import { videoVttPath, videoVttProjection } from '../video_study/vtt.mts'
import { createVideoFileReader, isVideoFileRead, videoFileMediaType } from '../video_study/media.mts'
import { videoGroupPath, videoGroupProjection } from '../video_study/library-group.mts'
import { personalSubtitlesPath, personalSubtitlesProjection } from '../video_study/personal-subtitles.mts'
import { codexWeeklyQuotaAccessType, codexWeeklyQuotaPath, createCodexWeeklyQuotaReader } from '../notes/codex-weekly-quota.mts'
import { createAdminDownloadHandler, isAdminDownloadRead } from '../admin_downloads/catalog.mts'
import { createAuthorResumeReader, isAuthorResumeRead, type ResumeReaderConfig } from '../author_resume/reader.mts'
import { commonSiteLogoMetadataPath, commonSiteLogoPath, createCommonSiteLogoReader } from '../reference_data/common-site-logos.mts'

const guidePath = '/api/guigubahuang/guide'
const theaterPath = '/api/volcano-princess/theater'
const port = Number(process.argv[2])
if (!Number.isInteger(port) || port < 0 || port > 65535) {
  throw new Error('Usage: node backend/services/web/server.mts <port from 0 to 65535>')
}

// Load the same snapshot as the existing guide API before announcing readiness.
const guideBytes = readFileSync(new URL('../../core/guigubahuang/guide.json', import.meta.url))
const guide = JSON.parse(guideBytes.toString('utf8'))
const openScoreCatalog = readOpenScoreCatalog()
const publicCatalogs = new Map<string, unknown>([
  [guidePath, guide],
  [openScoresPath, openScoreCatalog],
  ['/api/music-tools/multitrack-library', {
    sources: JSON.parse(readFileSync(new URL('../../core/music/multitrack_catalog.json', import.meta.url), 'utf8')),
  }],
])
const manifest = readFileSync(new URL('./release-files.json', import.meta.url))
const releaseRoot = new URL('../../../', import.meta.url)
const fileHash = (bytes: Buffer) => createHash('sha256').update(bytes).digest()
const digest = createHash('sha256').update(fileHash(manifest))
for (const file of JSON.parse(manifest.toString('utf8')) as string[]) {
  digest.update(fileHash(readFileSync(new URL(file, releaseRoot))))
}
const revision = digest.digest('hex')
const runtimeHeaders = { 'X-CodeYun-Web-Runtime': 'nodejs', 'X-CodeYun-Web-Revision': revision }
const pythonPort = Number(process.env.CODEYUN_WEB_PYTHON_PORT || 0)
const gateway = process.env.CODEYUN_WEB_PYTHON_PORT
  ? createPythonForwarder(pythonPort, runtimeHeaders)
  : null
const defaultApi = process.env.CODEYUN_WEB_DEFAULT_API === '1'
if (defaultApi && !gateway) throw new Error('The default API entry requires a Python upstream')
const gatewayProjections = new Map<string, JsonProjection>(defaultApi ? [
  [freebillInterpretRulesPath, createFreebillInterpretRuleProjection()],
  [freebillDashboardPath, freebillDashboardProjection],
  [freebillRecordsPath, freebillRecordsProjection],
  [freebillFiltersPath, freebillFiltersProjection],
  [calendarWorkloadPath, calendarWorkloadProjection],
  [calendarMemosPath, calendarMemosProjection],
  [preparationOverviewPath, preparationOverviewProjection],
  [paperAuthorSearchPath, paperAuthorSearchProjection],
  [accountUsagePath, accountUsageProjection],
  [ebookListPath, ebookListProjection],
  [skillBookReadingPath, skillBookReadingProjection],
  [jobExportPath, jobExportProjection],
  [tcgCardsPath, tcgCardsProjection],
  [tcgMetaPath, tcgMetaProjection],
  ...noteCategoryPalettePaths.map(path => [path, noteCategoryPaletteProjection] as const),
] : [])
const gatewayPostProjections = new Map<string, JsonProjection>([
  [calendarSummaryPath, calendarSummaryProjection],
  [freebillDashboardProgramPath, freebillDashboardProjection],
  [freebillBranchRecordsPath, freebillRecordsProjection],
])
const downloadsRoot = process.env.CODEYUN_WEB_ADMIN_DOWNLOADS_ROOT
const adminDownloads = defaultApi && downloadsRoot ? createAdminDownloadHandler(downloadsRoot, pythonPort) : null
const resumeConfig: ResumeReaderConfig | null = JSON.parse(process.env.CODEYUN_WEB_AUTHOR_RESUME || 'null')
const authorResume = defaultApi && resumeConfig ? createAuthorResumeReader(resumeConfig, pythonPort, runtimeHeaders) : null
const logoCache = process.env.CODEYUN_WEB_COMMON_SITE_LOGO_CACHE
const commonSiteLogo = defaultApi && logoCache ? createCommonSiteLogoReader(logoCache, pythonPort, runtimeHeaders) : null
const quotaHistory = process.env.CODEYUN_WEB_CODEX_WEEKLY_QUOTA_HISTORY
const codexWeeklyQuota = defaultApi && quotaHistory ? createCodexWeeklyQuotaReader(quotaHistory, pythonPort) : null
const paperDiscoveryRoot = process.env.CODEYUN_WEB_PAPER_DISCOVERY_ROOT
const paperDiscovery = defaultApi && paperDiscoveryRoot ? createPaperDiscoveryReader(paperDiscoveryRoot, pythonPort) : null
const paperFiles = defaultApi && paperDiscoveryRoot ? createPaperFileReader(paperDiscoveryRoot, pythonPort, runtimeHeaders) : null
const paperItems = defaultApi && paperDiscoveryRoot ? createPaperReadingItemsReader(paperDiscoveryRoot, pythonPort) : null
const furnaceConfig: { path: string } | null = JSON.parse(process.env.CODEYUN_WEB_ZAOHUA_FURNACES || 'null')
const furnaces = defaultApi && furnaceConfig ? createFurnaceHandler(furnaceConfig.path) : null
const openScoreCache: OpenScoreCacheConfig | null = JSON.parse(process.env.CODEYUN_WEB_OPEN_SCORE_CACHE || 'null')
const openScoreDetail = defaultApi && openScoreCache ? createOpenScoreDetailHandler(openScoreCache, openScoreCatalog) : null
const musicMediaRoots: MusicMediaRoots | null = JSON.parse(process.env.CODEYUN_WEB_MUSIC_MEDIA || 'null')
const musicJobMedia = defaultApi && musicMediaRoots ? createMusicJobMediaReader(musicMediaRoots, pythonPort, runtimeHeaders) : null
const hostedPdfRoot = process.env.CODEYUN_WEB_HOSTED_PDF_ROOT
const hostedPdf = defaultApi && hostedPdfRoot ? createHostedPdfReader(hostedPdfRoot, pythonPort, runtimeHeaders) : null
const ebookResourceRoot = process.env.CODEYUN_WEB_EBOOK_RESOURCE_ROOT
const ebookResources = defaultApi && ebookResourceRoot ? createEbookResourceReader(ebookResourceRoot, pythonPort, runtimeHeaders) : null
const videoStudyRoot = process.env.CODEYUN_WEB_VIDEO_STUDY_ROOT
const videoFiles = defaultApi && videoStudyRoot ? createVideoFileReader(videoStudyRoot, pythonPort, runtimeHeaders) : null
const tcgImageRoot = process.env.CODEYUN_WEB_TCG_IMAGE_ROOT
const tcgImages = defaultApi && tcgImageRoot ? createTcgImageReader(tcgImageRoot, pythonPort, runtimeHeaders) : null
const notesDatabase = process.env.CODEYUN_WEB_NOTES_SQLITE
const calendarMemoReader = defaultApi && gateway && notesDatabase ? createCalendarMemoReader(notesDatabase, pythonPort) : null
const accessContext = '/api/access/context'
const accessEvents = '/api/access/context/events'
const accessRoutes = new Set([accessContext, `${accessContext}/revision`, accessEvents])
const policy: { origins?: string[]; originRegex?: string } = JSON.parse(process.env.CODEYUN_WEB_CORS || '{}')
const allowedOrigins = new Set(policy.origins || [])
const originPattern = policy.originRegex ? new RegExp(`^(?:${policy.originRegex})$`) : null
const corsMethods = ['DELETE', 'GET', 'HEAD', 'OPTIONS', 'PATCH', 'POST', 'PUT']
const mystiaConfig: { path: string; version: number; assets?: MystiaAssetSource } | null =
  JSON.parse(process.env.CODEYUN_WEB_MYSTIA || 'null')
const mystia = mystiaConfig && createMystiaCatalogHandler(mystiaConfig)
const mystiaAssets = mystiaConfig?.assets && createMystiaAssetHandler(mystiaConfig.assets, runtimeHeaders)
const exchange = process.env.CODEYUN_WEB_EXCHANGE
  ? createExchangeRatesHandler(JSON.parse(process.env.CODEYUN_WEB_EXCHANGE))
  : null
const musicInstruments = process.env.CODEYUN_WEB_MUSIC_INSTRUMENTS
  ? createMusicInstrumentRegistryHandler(JSON.parse(process.env.CODEYUN_WEB_MUSIC_INSTRUMENTS))
  : null
type CatalogConfig = { path: string; decisionPort: number; mediaRoot?: string }
type ProtectedCatalog = {
  authorize: ReturnType<typeof createFeatureAccessCheck>
  respond: (request: IncomingMessage, response: ServerResponse, path: string) => void | Promise<void>
}

function applyCors(request: IncomingMessage, response: ServerResponse) {
  const origin = request.headers.origin
  if (!origin) return false
  const valid = allowedOrigins.has(origin) || originPattern?.test(origin)
  response.setHeader('Access-Control-Allow-Credentials', 'true')
  if (valid) {
    response.setHeader('Access-Control-Allow-Origin', origin)
    response.setHeader('Vary', 'Origin')
  }
  const method = request.headers['access-control-request-method']
  if (request.method !== 'OPTIONS' || typeof method !== 'string') return false
  response.setHeader('Vary', 'Origin')
  response.setHeader('Access-Control-Allow-Methods', corsMethods.join(', '))
  response.setHeader('Access-Control-Max-Age', '600')
  const requestedHeaders = request.headers['access-control-request-headers']
  if (typeof requestedHeaders === 'string') response.setHeader('Access-Control-Allow-Headers', requestedHeaders)
  const failures = [!valid && 'origin', !corsMethods.includes(method) && 'method',
    request.headers['access-control-request-private-network'] !== undefined && 'private-network'].filter(Boolean)
  const text = failures.length ? `Disallowed CORS ${failures.join(', ')}` : 'OK'
  response.writeHead(failures.length ? 400 : 200, { ...runtimeHeaders, 'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': Buffer.byteLength(text) })
  response.end(text)
  return true
}

function sendJson(response: ServerResponse, status: number, body: unknown, headers: OutgoingHttpHeaders = {}) {
  const json = JSON.stringify(body)
  response.writeHead(status, { ...runtimeHeaders, 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(json), ...headers })
  response.end(json)
}

async function sendProtectedCatalog(request: IncomingMessage, response: ServerResponse, path: string, service: ProtectedCatalog) {
  response.setHeader('Vary', ['Authorization', response.getHeader('Vary')].filter(Boolean).join(', '))
  try {
    const decision = await service.authorize(request)
    if (response.destroyed) return
    if (!decision.allowed) {
      const headers: OutgoingHttpHeaders = { 'Cache-Control': 'private, no-store' }
      if (decision.challenge) headers['WWW-Authenticate'] = decision.challenge
      return sendJson(response, decision.status, decision.body, headers)
    }
    await service.respond(request, response, path)
  } catch {
    if (!response.destroyed && !response.headersSent) {
      sendJson(response, 503, { detail: 'Catalog unavailable' }, { 'Cache-Control': 'private, no-store' })
    }
  }
}

function createTheaterRoute(config: CatalogConfig): ProtectedCatalog {
  const read = createTheaterCatalogReader(config.path)
  return {
    authorize: createFeatureAccessCheck(`${theaterPath}/access`, config.decisionPort),
    respond: (_request, response) => sendJson(response, 200, read(), {
      'Cache-Control': 'private, no-cache', 'X-CodeYun-Volcano-Catalog': 'typescript',
    }),
  }
}

function createAudioRoute(config: CatalogConfig): ProtectedCatalog {
  const handle = createVolcanoAudioHandler(config.path)
  return {
    authorize: createFeatureAccessCheck('/api/volcano-princess/access/audio', config.decisionPort),
    respond: (request, response, path) => { handle(request, response, path, sendJson) },
  }
}

const theaterConfig: CatalogConfig | null = JSON.parse(process.env.CODEYUN_WEB_THEATER || 'null')
const audioConfig: CatalogConfig | null = JSON.parse(process.env.CODEYUN_WEB_AUDIO || 'null')
const theater = theaterConfig && createTheaterRoute(theaterConfig)
const theaterImages = theaterConfig?.mediaRoot && theater ? {
  authorize: theater.authorize,
  respond: createTheaterImageHandler(theaterConfig.path, theaterConfig.mediaRoot, runtimeHeaders, sendJson),
} : null
const audio = audioConfig && createAudioRoute(audioConfig)
const nativePaths = new Set(publicCatalogs.keys())
if (mystia) {
  nativePaths.add(mystiaCatalogPath)
  for (const kind of mystiaKinds) nativePaths.add(`${mystiaCatalogPath}/${kind}`)
}
if (exchange) nativePaths.add(exchangeRatesPath)
if (musicInstruments) nativePaths.add(musicInstrumentRegistryPath)

function protectedRoute(path: string) {
  if (path === theaterPath) return theater
  if (theaterImages && isTheaterImagePath(path)) return theaterImages
  return audio && isVolcanoAudioPath(path) ? audio : null
}

function isDefaultApiPath(path: string, selected = protectedRoute(path)) {
  // Match the original Nginx location /api prefix, apart from pre-existing Node routes.
  return defaultApi && path.startsWith('/api') && !nativePaths.has(path) && !selected
    && !(mystiaAssets && path.startsWith(mystiaAssetPrefix)) && !(furnaces && isFurnacePath(path))
    && !(openScoreDetail && isOpenScoreDetail(path))
}

const server = createServer((request, response) => {
  const target = request.url ?? ''
  const rawPath = target.split('?', 1)[0]
  const path = decodePath(rawPath)
  const musicRead = isMusicJobMediaRead(path, request.method)
  const pdfRead = isHostedPdfRead(path, request.method)
  const ebookResourceRead = isEbookResourceRead(path, request.method)
  const videoFileRead = isVideoFileRead(path, request.method)
  const paperRead = isPaperFileRead(path, request.method)
  const tcgImageRead = request.method === 'GET' && path.startsWith(tcgImagePrefix)
  const paperItemsRead = paperReadingItemsRoute(path, request.method)
  if (musicRead && request.headers.accept === musicJobMediaType) delete request.headers.accept
  if (pdfRead && request.headers.accept === hostedPdfMediaType) delete request.headers.accept
  if (ebookResourceRead && request.headers.accept === ebookResourceMediaType) delete request.headers.accept
  if (videoFileRead && request.headers.accept === videoFileMediaType) delete request.headers.accept
  if (paperRead && request.headers.accept === paperFileMediaType) delete request.headers.accept
  if (tcgImageRead && request.headers.accept === tcgImageMediaType) delete request.headers.accept
  if (paperItemsRead && request.headers.accept === paperItemsRead.mediaType) delete request.headers.accept
  if (gateway && accessRoutes.has(path)) return gateway.relayHttp(request, response)
  if (path === commonSiteLogoMetadataPath) {
    if (!applyCors(request, response)) sendJson(response, 404, { detail: 'Not Found' })
    return
  }
  if (gateway && commonSiteLogo && path === commonSiteLogoPath && request.method === 'GET') {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void commonSiteLogo(request, response).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (path === codexWeeklyQuotaPath && request.headers.accept === codexWeeklyQuotaAccessType) delete request.headers.accept
  if (gateway && codexWeeklyQuota && path === codexWeeklyQuotaPath && request.method === 'GET') {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void codexWeeklyQuota(request, response, sendJson).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && paperDiscovery && path === paperDiscoveryPath && request.method === 'GET') {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void paperDiscovery(request, response, sendJson).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && adminDownloads && isAdminDownloadRead(path, request.method)) {
    applyCors(request, response)
    void adminDownloads(request, response, path, sendJson).catch(() => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    })
    return
  }
  if (gateway && authorResume && isAuthorResumeRead(path, request.method)) {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void authorResume(request, response, path, sendJson).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && musicJobMedia && musicRead) {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void musicJobMedia(request, response, path).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && hostedPdf && pdfRead) {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void hostedPdf(request, response).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && paperFiles && paperRead) {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void paperFiles(request, response).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  const resourceReader = tcgImageRead ? tcgImages : ebookResourceRead ? ebookResources : videoFileRead ? videoFiles : null
  if (gateway && resourceReader) {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void resourceReader(request, response).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && paperItems && paperItemsRead) {
    applyCors(request, response)
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    }
    void paperItems(request, response, paperItemsRead, sendJson).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  const protectedCatalog = protectedRoute(path)
  if (gateway && calendarMemoReader && path === calendarMemosPath && request.method === 'GET') {
    const fallback = () => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true, calendarMemosProjection)
    }
    void calendarMemoReader(request, response, sendJson).then(handled => { if (!handled) fallback() }).catch(fallback)
    return
  }
  if (gateway && isDefaultApiPath(path, protectedCatalog)) {
    let projection: JsonProjection | undefined
    if (request.method === 'GET') {
      if (paperReferencesPath.test(path)) projection = paperReferencesProjection
      else if (paperAnalysisPath.test(path)) projection = paperAnalysisProjection
      else if (paperArticlePath.test(path)) projection = paperArticleProjection
      else if (paperCatalogPath.test(path)) projection = paperCatalogProjection
      else if (ebookDetailPath.test(path)) projection = ebookDetailProjection
      else if (preparationEvidencePath.test(path)) projection = preparationEvidenceProjection
      else if (pdfSearchPath.test(path)) projection = pdfSearchProjection
      else if (musicScoreListPath.test(path)) projection = musicScoreListProjection
      else if (musicScoreDetailPath.test(path)) projection = musicScoreDetailProjection
      else if (videoVttPath.test(path)) projection = videoVttProjection
      else if (videoGroupPath.test(path)) projection = videoGroupProjection
      else if (personalSubtitlesPath.test(path)) projection = personalSubtitlesProjection
      else projection = gatewayProjections.get(path)
    } else if (request.method === 'POST') projection = gatewayPostProjections.get(path)
    return gateway.relayHttp(request, response, true, projection)
  }
  if (applyCors(request, response)) return
  // The furnace reads are public in FastAPI. Their fallback preserves data failures
  // and parser edge cases, and disabling the default gateway restores the Python routes.
  if (gateway && furnaces && isFurnacePath(path)) {
    if (!furnaces(request, response, path, sendJson)) return gateway.relayHttp(request, response, true)
    return
  }
  if (gateway && openScoreDetail && isOpenScoreDetail(path)) {
    void openScoreDetail(request, response, path, sendJson).then(handled => {
      if (!handled && !response.destroyed) gateway.relayHttp(request, response, true)
    }).catch(() => {
      if (!response.destroyed && !response.headersSent) gateway.relayHttp(request, response, true)
    })
    return
  }
  if (mystiaAssets?.(request, response, path, sendJson)) return
  if (mystia?.(request, response, path, sendJson)) return
  if (exchange?.(request, response, path, sendJson)) return
  if (musicInstruments?.(request, response, path, sendJson)) return

  if (path === `${guidePath}/`) {
    response.writeHead(307, { ...runtimeHeaders, Location: `${guidePath}${target.slice(rawPath.length)}` })
    response.end()
    return
  }
  if (!publicCatalogs.has(path) && path !== '/health' && !protectedCatalog) {
    return sendJson(response, 404, { detail: 'Not Found' })
  }
  if (request.method !== 'GET') {
    return sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
  }
  if (path === '/health') {
    return sendJson(response, 200, { service: 'codeyun-web', status: 'ok' })
  }
  if (protectedCatalog) {
    void sendProtectedCatalog(request, response, path, protectedCatalog)
    return
  }
  return sendJson(response, 200, publicCatalogs.get(path))
})

if (defaultApi) server.requestTimeout = 0 // The public ingress retains upload and response timeouts.

if (gateway) server.on('upgrade', (request, socket, head) => {
  const path = decodePath((request.url ?? '').split('?', 1)[0])
  const useDefault = !accessRoutes.has(path) && isDefaultApiPath(path)
  if ((path === accessEvents || useDefault)
      && request.method === 'GET' && request.headers.upgrade?.toLowerCase() === 'websocket') {
    gateway.relayWebSocket(request, socket, head, useDefault)
  } else socket.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
})

server.listen(port, '127.0.0.1', () => {
  const address = server.address()
  if (address && typeof address === 'object') console.log(JSON.stringify({ port: address.port }))
})

function shutdown() {
  server.close()
  gateway?.closeWebSockets()
}

if (process.argv[3] === '--owned') {
  process.stdin.once('end', shutdown)
  process.stdin.resume()
}

process.on('SIGINT', shutdown)
process.on('SIGTERM', shutdown)
