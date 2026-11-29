import assert from 'node:assert/strict'
import { readFile, stat } from 'node:fs/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import path from 'node:path'
import test from 'node:test'

// Run after `npm run build`: verify the emitted graph, including dependencies
// pulled into shared chunks by build plugins, rather than source import syntax.
const dist = process.env.CODEYUN_FRONTEND_DIST
  ? pathToFileURL(path.resolve(process.env.CODEYUN_FRONTEND_DIST) + path.sep)
  : new URL('../dist/', import.meta.url)
const manifest = JSON.parse(await readFile(new URL('.vite/manifest.json', dist), 'utf8'))
const mainApp = 'src/startReactNavigation.ts'
const feedbackMount = 'src/standard/attendance/feedback/mount.tsx'
const questionnaireData = 'src/standard/attendance/questionnaire/data/route.tsx'
const accountMount = 'src/standard/account/mount.tsx'
const forbiddenMount = 'src/standard/account/forbidden/mount.tsx'
const standaloneMounts = [feedbackMount, accountMount, forbiddenMount]

test('lazy/shared chunks do not import the application boot entry for code or CSS', () => {
  const backwards = Object.entries(manifest).filter(([key, chunk]) => key !== 'index.html'
    && chunk.imports?.some(dependency => dependency === 'index.html' || dependency === mainApp))
  assert.deepEqual(backwards.map(([key]) => key), [], 'boot entry imports invalidate unrelated pages')
})

function staticFiles(entries, { includeDynamic = false } = {}) {
  const visited = new Set()
  const files = new Set()
  function visit(key) {
    if (visited.has(key)) return
    visited.add(key)
    const chunk = manifest[key]
    assert.ok(chunk, `Missing manifest entry: ${key}`)
    files.add(chunk.file)
    for (const css of chunk.css ?? []) files.add(css)
    for (const dependency of chunk.imports ?? []) visit(dependency)
    if (includeDynamic) for (const dependency of chunk.dynamicImports ?? []) visit(dependency)
  }
  entries.forEach(visit)
  return files
}

test('React startup supplies its own theme without Element Plus base styles', async () => {
  const css = await Promise.all([...staticFiles([mainApp])].filter(file => file.endsWith('.css'))
    .map(file => readFile(new URL(file, dist), 'utf8')))
  const stylesheet = css.join('\n')
  assert.match(stylesheet, /--el-color-primary:\s*#409eff/i)
  assert.match(stylesheet, /--el-border-color:\s*#dcdfe6/i)
  assert.doesNotMatch(stylesheet, /\.el-fade-in-linear-enter-active|\.el-zoom-in-center-enter-active/)
})

const graphWorkspace = 'src/plugins/modules/project-graph/GraphWorkspace.tsx'
const projectGraph = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(graphWorkspace)) ?? 'src/plugins/modules/project-graph/route.tsx'
const lingnetPanels = Object.keys(manifest).find(key => manifest[key].isDynamicEntry && manifest[key].name === 'mountLingnetPanels')
  ?? 'src/plugins/modules/lingnet/mountLingnetPanels.ts'
const lingnetSessions = 'src/plugins/modules/lingnet/mountSessionsWorkspace.tsx'
const lingnet = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(lingnetPanels)) ?? 'src/plugins/modules/lingnet/route.tsx'
const home = 'src/standard/home/route.ts'
const auth = 'src/standard/account/authRoutes.ts'
const myAccount = 'src/standard/admin/my-account/route.tsx'
const notesTrash = 'src/standard/notes/trash/route.tsx'
const latexArchive = 'src/standard/author-contact/latexArchiveRoute.tsx'
const resumeEditor = 'src/components/rich-text/PlateMarkdownEditor.tsx'
const resumeEntries = Object.keys(manifest).filter(key => manifest[key].isDynamicEntry && manifest[key].dynamicImports?.includes(resumeEditor))
const resumePage = resumeEntries[0] ?? 'src/standard/author-contact/resumeRoute.tsx'
const mobileSms = 'src/standard/messaging/mobile-sms/route.tsx'
const lights = 'src/standard/magic-craft/xor-matrix/route.tsx'
const zaohuaGrades = 'src/standard/zaohua/grades/route.tsx'
const notesPreparation = 'src/standard/notes/preparation/route.tsx'
const researchAuthors = 'src/standard/research/authors/route.tsx'
const lingnetMarkdown = 'src/components/rich-text/LingnetMarkdownContent.tsx'
const lingnetDraftPreview = Object.keys(manifest).find(key => manifest[key].name === 'LingnetDraftImagePreview')
const paperReading = 'src/standard/research/papers/mountPaperReading.ts'
const paperSessionPicker = 'src/standard/research/papers/PaperSessionPicker.tsx'
const paperReadingWorkspace = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].name === 'PaperReadingWorkspace') ?? 'src/standard/research/papers/PaperReadingWorkspace.tsx'
const researchPapers = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(paperReadingWorkspace)) ?? 'src/standard/research/papers/route.tsx'
const musicAnalysis = 'src/standard/music/music-tools/MusicAnalysisWorkspace.tsx'
const musicTools = 'src/standard/music/music-tools/route.tsx'
const recharge = 'src/standard/fanxiu/recharge/route.tsx'
const fanxiuResource = 'src/standard/fanxiu/resource-view/route.tsx'
const treeSize = 'src/standard/cluster/storage/route.tsx'
const wechatStorage = 'src/standard/messaging/wechat/storage/route.tsx'
const storageDuplicates = 'src/features/storage/StorageDuplicateAnalysis.tsx'
const chatArchiveBook = 'src/standard/messaging/wechat/ArchiveBook.tsx'
const chatArchive = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(chatArchiveBook)) ?? 'src/standard/messaging/wechat/route.tsx'
const attendanceConfigs = 'src/standard/attendance/configs/route.tsx'
const chanCourse = 'src/standard/cluster/view-chan-course/route.tsx'
const paperPdf = 'src/features/research/paper/PaperPdf.tsx'
const githubProjects = 'src/standard/development/github-projects/route.tsx'
const digitalFootprint = 'src/standard/personal-data/digital-footprint/route.tsx'
const zaohuaFurnaces = 'src/standard/zaohua/furnaces/route.tsx'
const zaohuaHerbs = 'src/standard/zaohua/herbs/route.tsx'
const zaohuaAlchemy = 'src/standard/zaohua/alchemy/route.tsx'
const zaohuaPasture = 'src/standard/zaohua/pasture/route.tsx'
const volcanoAudio = 'src/standard/volcano-princess/audio/route.tsx'
const volcanoTheater = 'src/standard/volcano-princess/theater/route.tsx'
const mystiaWiki = 'src/standard/mystia/wiki/route.tsx'
const guigubahuangGuide = 'src/standard/guigubahuang/guide/route.tsx'
const readerWorkspace = 'src/standard/library/workspace/route.tsx'
const privateLibrary = 'src/standard/library/library/route.tsx'
const readerContent = 'src/standard/library/library/BookshelfPage.tsx'
const diaryCalendar = 'src/standard/notes/center/calendarController.ts'
const diaryCalendarView = 'src/standard/notes/center/DiaryCalendarView.tsx'
const diaryReactViews = ['DiaryCalendarView', 'DiaryGraphView', 'DiaryListView', 'DiaryTimelineView']
  .map(name => `src/standard/notes/center/${name}.tsx`)
const diary = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(diaryCalendarView)) ?? 'src/standard/notes/center/route.tsx'
const codexWorkbench = 'src/standard/cluster/codex/workbenchRoute.tsx'
const windowProjection = 'src/features/devices/window-projection/WindowProjectionWorkspace.tsx'
const runtimeOperations = 'src/standard/cluster/tasks/mountRuntimeOperations.tsx'
const clusterRuntime = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(runtimeOperations)) ?? 'src/standard/cluster/tasks/route.tsx'
const hardwareTemperatures = 'src/standard/cluster/tasks/HardwareTemperatures.tsx'
const annotationWorkspace = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].name === 'mountAnnotationWorkspace') ?? 'src/standard/fanxiu/data-annotation/mountAnnotationWorkspace.ts'
const dataAnnotation = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(annotationWorkspace)) ?? 'src/standard/fanxiu/data-annotation/route.tsx'
const wikiCatalog = 'src/standard/fanxiu/wiki/WikiCatalogWorkspace.tsx'
const fanxiuWiki = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(wikiCatalog)) ?? 'src/standard/fanxiu/wiki/route.tsx'
const labelmeEditor = 'src/features/annotation/mountLabelmeEditor.tsx'
// Rollup can merge the shared Labelme view into the cluster route's facade.
const clusterLabelme = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(labelmeEditor)) ?? 'src/standard/cluster/labelme/route.tsx'
const fanxiuLabelme = 'src/standard/fanxiu/labelme/route.tsx'
const codexHistoryWorkload = 'src/standard/cluster/codex/HistoryWorkload.tsx'
const codexHistoryDetail = 'src/standard/cluster/codex/HistoryMessageDetail.tsx'
const codexHistory = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(codexHistoryWorkload)) ?? 'src/standard/cluster/codex/historyRoute.tsx'
const rimeCorpus = 'src/standard/cluster/rime-context/CorpusWorkspace.tsx'
const rimeContext = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(rimeCorpus)) ?? 'src/standard/cluster/rime-context/route.tsx'
const refundExecution = 'src/standard/attendance/orders/OrderExecution.tsx'
const attendanceOrders = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(refundExecution)) ?? 'src/standard/attendance/orders/route.tsx'
const fileMedia = 'src/standard/cluster/files/DeviceBrowserView.tsx'
const gallerySortEditor = 'src/features/media/components/GallerySortProgramBar.tsx'
const fileBrowser = 'src/standard/cluster/files/route.tsx'
const deviceFileViewer = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].name === 'GenericFileViewer')
const chatWorkspace = 'src/standard/ai/ai-chat/ChatWorkspaceView.tsx'
const aiChat = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(chatWorkspace)) ?? 'src/standard/ai/ai-chat/route.tsx'
const configSettings = 'src/standard/ai/ai-config/mountConfigSettings.tsx'
const aiAppSettings = 'src/standard/ai/ai-config/AiAppSettings.tsx'
const aiConfig = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(configSettings)) ?? 'src/standard/ai/ai-config/route.tsx'
const workbookManager = 'src/standard/notes/sheets-manager/route.tsx'
const sheetEditor = 'src/standard/notes/sheet-editor/route.tsx'
const sheetResource = 'src/standard/notes/resource-view/SheetResourceRoute.tsx'
const workbookResource = 'src/standard/notes/resource-view/WorkbookResourceRoute.tsx'
const sheetGrid = 'src/standard/notes/components/mountNoteSheetGrid.ts'
const sheetWorkspaceDialogs = 'src/standard/notes/components/mountSheetWorkspaceDialogs.tsx'
const handsontableMount = 'src/components/data-grid/mountHandsontable.ts'
const sheetLookupPanel = 'src/standard/notes/components/SheetLookupPanel.tsx'
const wardrobe = 'src/standard/fanxiu/wardrobe-hall/route.tsx'
const treasureHall = 'src/standard/fanxiu/magic-treasure-hall/route.tsx'
const soulCalculator = 'src/standard/fanxiu/calculator/route.tsx'
const qijiZhumo = 'src/standard/fanxiu/qiji-zhumo/route.tsx'
const treasureFormations = 'src/standard/fanxiu/magic-treasure-formations/route.tsx'
const spiritArtifactHall = 'src/standard/fanxiu/spirit-artifact-hall/route.tsx'
const xianzhouRace = 'src/standard/fanxiu/xianzhou-race/route.tsx'
const workbookRedirect = 'src/standard/notes/workbook-view/route.tsx'
const imageBrowser = 'src/standard/tools/image-browser/route.tsx'
const chatCalendar = 'src/standard/messaging/chat-data/ChatCalendarView.tsx'
const chatData = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(chatCalendar)) ?? 'src/standard/messaging/chat-data/route.tsx'
const videoStudyResources = 'src/standard/video/video-study/VideoResourcesTool.tsx'
const videoStudy = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(videoStudyResources)) ?? 'src/standard/video/video-study/route.tsx'
const gongfaAtlas = 'src/standard/fanxiu/gongfa-atlas/route.tsx'
const sharedGame = 'src/standard/fanxiu/shared-game/route.tsx'
const lingzhuang = 'src/standard/fanxiu/lingzhuang-huadao/RankingDetails.tsx'
const yaochi = 'src/standard/fanxiu/yaochi-flower-festival/RankingDetails.tsx'
const schedule = Object.keys(manifest).find(key => manifest[key].isDynamicEntry
  && manifest[key].dynamicImports?.includes(lingzhuang)) ?? 'src/standard/fanxiu/schedule/route.tsx'
const drawCalculator = 'src/standard/fanxiu/draw-calc/route.tsx'
const lotteryModel = 'src/standard/fanxiu/lottery-model/route.tsx'
const cuijianTrial = 'src/standard/fanxiu/cuijian-trial/route.tsx'
const bodyMap = 'src/standard/tools/body-map/route.tsx'
const bodyModel = 'src/standard/tools/body-map/HumanModel.tsx'
const legacyBodyMap = 'src/standard/tools/body-map/LegacyBodyMap.tsx'
const globeSurface = 'src/standard/tools/globe/GlobeSurface.tsx'
const equalEarthMap = 'src/standard/tools/globe/EqualEarthMap.tsx'
const openScoreStudy = 'src/standard/music/open-score-study/route.tsx'
const pokemonCatalog = 'src/standard/pokemon-tcg/route.tsx'
const dspCalculator = 'src/standard/dsp/calculator/route.tsx'
const aiPortal = 'src/standard/ai/ai-portal/route.tsx'
const aiReduction = 'src/standard/ai/ai-reduction/route.tsx'
const clusterServices = 'src/standard/cluster/services/route.tsx'
const storageAnalysis = 'src/standard/admin/images/StorageAnalysis.tsx'
const storageMaintenance = 'src/standard/admin/images/StorageMaintenance.tsx'
const accountsView = 'src/standard/admin/accounts/AccountsView.tsx'
const permissionsView = 'src/standard/admin/accounts/PermissionsView.tsx'
const codexQuotaChart = 'src/standard/ai/reset-codex/QuotaLineChart.tsx'
const codexQuotaComparison = 'src/standard/ai/reset-codex/LegacyQuotaView.tsx'
const wechatBots = 'src/standard/messaging/wechat-bots/route.tsx'
const eastmoneyHistory = 'src/standard/stock/eastmoney/history/route.tsx'
const eastmoneyCalculator = 'src/standard/stock/eastmoney/calculator/route.tsx'
const eastmoneyChart = 'src/standard/stock/eastmoney/trade/MarketChart.tsx'
const eastmoneyTrade = Object.keys(manifest).find(key => manifest[key].isDynamicEntry && manifest[key].dynamicImports?.includes(eastmoneyChart))
  ?? 'src/standard/stock/eastmoney/trade/route.tsx'
const eastmoneyRedirect = 'src/standard/stock/eastmoney/redirect.tsx'
const codexQuotas = Object.keys(manifest).find(key => {
  const entry = manifest[key]
  return entry.isDynamicEntry && entry.dynamicImports?.includes(codexQuotaComparison)
}) ?? 'src/standard/ai/reset-codex/route.tsx'
const accountsRoute = Object.keys(manifest).find(key => {
  const entry = manifest[key]
  return entry.isDynamicEntry && entry.dynamicImports?.includes(accountsView) && entry.dynamicImports.includes(permissionsView)
}) ?? 'src/standard/admin/accounts/route.tsx'
// Rollup may place the shared table and dialog helpers in the route chunk.
const storageManager = Object.keys(manifest).find(key => {
  const entry = manifest[key]
  return entry.isDynamicEntry && entry.dynamicImports?.includes(storageAnalysis) && entry.dynamicImports.includes(storageMaintenance)
}) ?? 'src/standard/admin/images/route.tsx'
const colorAnalysis = 'src/features/color-tools/colorDistribution.ts'
const colorTools = Object.keys(manifest).find(key => manifest[key].isDynamicEntry && manifest[key].dynamicImports?.includes(colorAnalysis))
  ?? 'src/standard/tools/color-tools/route.tsx'
// The route can lack a source-named facade when Rollup shares its geographic imports.
const globeEntries = Object.keys(manifest).filter(key => {
  const entry = manifest[key]
  return entry.isDynamicEntry && entry.dynamicImports?.includes(globeSurface) && entry.dynamicImports.includes(equalEarthMap)
})
const globePage = globeEntries[0] ?? 'src/standard/tools/globe/route.tsx'
// Rollup can emit the shared 403 screen as an unnamed chunk when both the
// in-app view and the standalone entry use it. Follow the emitted graph.
const forbiddenFiles = [...staticFiles([forbiddenMount])]
  .filter(file => !/react-runtime|bundle-helpers/.test(file))
for (const page of [home, auth]) {
  test(`${page} keeps feature bundles outside its startup graph`, async () => {
    const files = staticFiles(['index.html', mainApp, page])
    const independentRoutes = page === auth ? [home] : [auth]
    for (const feature of [
      ...independentRoutes,
      projectGraph,
      lingnet,
      readerWorkspace,
      privateLibrary,
      readerContent,
      wardrobe,
      treasureHall,
      soulCalculator,
      qijiZhumo,
      treasureFormations,
      spiritArtifactHall,
      xianzhouRace,
      workbookRedirect,
      imageBrowser,
      chatData,
      videoStudy,
      gongfaAtlas,
      sharedGame,
      schedule,
      lingzhuang,
      yaochi,
      drawCalculator,
      lotteryModel,
      cuijianTrial,
      'src/standard/tools/software-downloads/route.ts',
      'src/standard/tools/web-outline/route.ts',
      'src/standard/tools/units/route.ts',
      'src/standard/tools/password-generator/route.ts',
      'src/standard/admin/url-compatibility/route.ts',
      myAccount,
      notesTrash,
      latexArchive,
      resumePage,
      resumeEditor,
      mobileSms,
      lights,
      zaohuaGrades,
      notesPreparation,
      researchAuthors,
      researchPapers,
      musicTools,
      recharge,
      treeSize,
      wechatStorage,
      chatArchive,
      attendanceConfigs,
      chanCourse,
      githubProjects,
      digitalFootprint,
      zaohuaFurnaces,
      zaohuaHerbs,
      zaohuaAlchemy,
      zaohuaPasture,
      volcanoAudio,
      volcanoTheater,
      mystiaWiki,
      guigubahuangGuide,
      bodyMap,
      bodyModel,
      legacyBodyMap,
      globePage,
      globeSurface,
      equalEarthMap,
      openScoreStudy,
      pokemonCatalog,
      dspCalculator,
      aiPortal,
      aiReduction,
      clusterServices,
      storageManager,
      accountsRoute,
      codexQuotas,
      wechatBots,
      diary,
      codexWorkbench,
      windowProjection,
      hardwareTemperatures,
      clusterRuntime,
      dataAnnotation,
      fanxiuWiki,
      clusterLabelme,
      fanxiuLabelme,
      codexHistory,
      rimeContext,
      attendanceOrders,
      fileBrowser,
      aiChat,
      aiConfig,
      workbookManager,
      sheetEditor,
      sheetResource,
      workbookResource,
      sheetGrid,
      eastmoneyHistory,
      eastmoneyCalculator,
      eastmoneyTrade,
      eastmoneyRedirect,
      colorTools,
      colorAnalysis,
      ...standaloneMounts,
      questionnaireData,
    ]) {
      assert.ok(manifest[feature], `Missing lazy feature: ${feature}`)
      assert.ok(!files.has(manifest[feature].file), `Startup imports ${feature}`)
    }
    for (const file of forbiddenFiles) assert.ok(!files.has(file), `Startup imports 403 resource ${file}`)
    for (const file of files) {
      assert.doesNotMatch(file, /file-viewer|RTFJS|pdfjs|handsontable|editor-core|echarts|maplibre|elk-vendor/)
    }
    const bytes = (await Promise.all([...files].map(file => stat(fileURLToPath(new URL(file, dist))))))
      .reduce((sum, file) => sum + file.size, 0)
    assert.ok(bytes < 1_000_000, `Startup assets exceed 1 MB: ${bytes} bytes`)
  })
}

for (const mount of standaloneMounts) {
  test(`${mount} loads React without the Vue application or other standalone pages`, () => {
    const files = staticFiles(['index.html', mount])
    for (const entry of [mainApp, auth, ...standaloneMounts.filter(entry => entry !== mount)]) {
      assert.ok(!files.has(manifest[entry].file), entry)
    }
    assert.ok([...files].some(file => /react-runtime/.test(file)))
    for (const file of files) assert.doesNotMatch(file, /app-shared|react-navigation-shared|page-catalog|reactPage|(?:^|[/_-])vue(?:[-_.]|$)/i)
  })
}

test('React pages load independently of the Vue route renderer', () => {
  assert.ok(!Object.keys(manifest).some(entry => /digital-footprint\/.*(?:auditData|page\.vue)/.test(entry)))
  for (const entry of [
    home,
    'src/standard/tools/software-downloads/route.ts',
    'src/standard/tools/web-outline/route.ts',
    'src/standard/tools/units/route.ts',
    'src/standard/tools/password-generator/route.ts',
    'src/standard/admin/url-compatibility/route.ts',
    myAccount,
    notesTrash,
    latexArchive,
    resumePage,
    resumeEditor,
    mobileSms,
    lights,
    zaohuaGrades,
    notesPreparation,
    researchAuthors,
    researchPapers,
    musicTools,
    recharge,
    fanxiuResource,
    treeSize,
    wechatStorage,
    chatArchive,
    attendanceConfigs,
    chanCourse,
    githubProjects,
    digitalFootprint,
    zaohuaFurnaces,
    zaohuaHerbs,
    zaohuaAlchemy,
    zaohuaPasture,
    volcanoAudio,
    volcanoTheater,
    mystiaWiki,
    guigubahuangGuide,
    readerWorkspace,
    privateLibrary,
    wardrobe,
    treasureHall,
    soulCalculator,
    qijiZhumo,
    treasureFormations,
    spiritArtifactHall,
    xianzhouRace,
    workbookRedirect,
    imageBrowser,
    chatData,
    videoStudy,
    gongfaAtlas,
    sharedGame,
    schedule,
    drawCalculator,
    lotteryModel,
    cuijianTrial,
    bodyMap,
    bodyModel,
    legacyBodyMap,
    globePage,
    globeSurface,
    equalEarthMap,
    openScoreStudy,
    pokemonCatalog,
    dspCalculator,
    aiPortal,
    aiReduction,
    clusterServices,
    storageManager,
    storageAnalysis,
    storageMaintenance,
    accountsRoute,
    accountsView,
    permissionsView,
    codexQuotas,
    codexQuotaChart,
    wechatBots,
    diary,
    codexWorkbench,
    windowProjection,
    codexHistory,
    clusterRuntime,
    dataAnnotation,
    fanxiuWiki,
    clusterLabelme,
    fanxiuLabelme,
    rimeContext,
    attendanceOrders,
    fileBrowser,
    aiChat,
    aiConfig,
    workbookManager,
    sheetEditor,
    sheetResource,
    workbookResource,
    eastmoneyHistory,
    eastmoneyCalculator,
    eastmoneyTrade,
    eastmoneyRedirect,
    eastmoneyChart,
    colorTools,
    colorAnalysis,
    auth,
    'src/standard/attendance/feedback/route.ts',
    questionnaireData,
  ]) {
    for (const file of staticFiles([entry])) {
      assert.doesNotMatch(file, /app-shared|vue-route-registry|reactPage|(?:^|[/_-])vue(?:[-_.]|$)/i, entry)
    }
  }
})

test('reader chrome loads the React bookshelf on demand without Vue', () => {
  assert.ok(manifest[readerContent]?.isDynamicEntry)
  for (const file of staticFiles([readerContent])) {
    assert.doesNotMatch(file, /app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia/i)
  }
  for (const entry of [readerWorkspace, privateLibrary]) {
    const files = staticFiles([entry])
    assert.ok(!files.has(manifest[readerContent].file), entry)
    assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file)
      && chunk.dynamicImports?.includes(readerContent)), entry)
  }
})

for (const reader of ['src/standard/library/resource-view/PdfReader.tsx',
  'src/standard/library/library/SkillBookReader.tsx', 'src/standard/library/library/EbookReader.tsx']) {
  test(`${reader} loads from the native workspace without Vue`, () => {
    assert.ok(manifest[reader]?.isDynamicEntry)
    const files = staticFiles([reader])
    assert.ok(!staticFiles([readerContent]).has(manifest[reader].file))
    for (const entry of [readerWorkspace, privateLibrary]) {
      const shell = staticFiles([entry])
      assert.ok(Object.values(manifest).some(chunk => shell.has(chunk.file) && chunk.dynamicImports?.includes(reader)), entry)
      assert.ok(!shell.has(manifest[reader].file))
      for (const file of [...shell, ...files]) {
        assert.doesNotMatch(file, /mountReaderContent|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia/i)
      }
    }
    for (const tool of ['ReaderQaPanel', 'ReaderNotesPanel']) {
      const panel = manifest[`src/standard/library/library/${tool}.tsx`]
      assert.ok(panel?.isDynamicEntry, tool)
      assert.ok(!files.has(panel.file), tool)
      for (const entry of [readerWorkspace, privateLibrary, readerContent]) {
        assert.ok(!staticFiles([entry]).has(panel.file), entry)
      }
    }
  })
}

test('schedule and its analysis details ship without Vue, preserving lazy charts', () => {
  assert.ok(!manifest['src/standard/fanxiu/schedule/mountRankingActivity.ts'])
  const routeFiles = staticFiles([schedule])
  for (const file of routeFiles) {
    assert.doesNotMatch(file, /echarts|zrender|app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
  }
  for (const detail of [lingzhuang, yaochi]) {
    assert.ok(manifest[detail]?.isDynamicEntry, detail)
    assert.ok(manifest[schedule]?.dynamicImports?.includes(detail), detail)
    assert.ok(!routeFiles.has(manifest[detail].file), detail)
    for (const file of staticFiles([detail])) {
      assert.doesNotMatch(file, /app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
    }
  }
})

test('AI business bindings load separately without the legacy runtime', () => {
  assert.ok(manifest[aiAppSettings]?.isDynamicEntry)
  assert.ok(manifest[aiConfig]?.dynamicImports?.includes(aiAppSettings))
  assert.ok(!staticFiles([aiConfig]).has(manifest[aiAppSettings].file))
  for (const file of staticFiles([aiAppSettings])) {
    assert.doesNotMatch(file, /mountConfigSettings|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
  }
})

test('AI provider settings load on demand and all AI configuration views stay Vue-free', () => {
  assert.ok(manifest[configSettings]?.isDynamicEntry)
  assert.ok(manifest[aiConfig]?.dynamicImports?.includes(configSettings))
  assert.ok(!staticFiles([aiConfig]).has(manifest[configSettings].file))
  for (const file of staticFiles([aiConfig], { includeDynamic: true })) {
    assert.doesNotMatch(file, /app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('both Labelme entries lazily load the React annotation editor without Vue', () => {
  const editor = manifest[labelmeEditor]
  assert.ok(editor?.isDynamicEntry)
  for (const entry of [clusterLabelme, fanxiuLabelme]) {
    const files = staticFiles([entry])
    assert.ok(!files.has(editor.file), entry)
    assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file) && chunk.dynamicImports?.includes(labelmeEditor)), entry)
    for (const file of files) assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus/i, entry)
  }
  for (const file of staticFiles([labelmeEditor])) {
    assert.doesNotMatch(file, /app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('runtime management loads its React operation controls without Vue', () => {
  const editor = manifest[runtimeOperations]
  const routeFiles = staticFiles([clusterRuntime])
  assert.ok(editor?.isDynamicEntry)
  assert.ok(!routeFiles.has(editor.file))
  assert.ok(Object.values(manifest).some(chunk => routeFiles.has(chunk.file) && chunk.dynamicImports?.includes(runtimeOperations)))
  for (const file of staticFiles([clusterRuntime], { includeDynamic: true })) {
    assert.doesNotMatch(file, /app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('React routes with legacy tools load their Vue components separately', () => {
  for (const [page, widget] of [
    [paperReadingWorkspace, paperReading],
    [diaryCalendarView, diaryCalendar], [chatCalendar, diaryCalendar],
    [dataAnnotation, annotationWorkspace],
    [lingnet, lingnetPanels],
    [workbookManager, sheetGrid], [sheetEditor, sheetGrid], [sheetResource, sheetGrid], [workbookResource, sheetGrid],
  ]) {
    assert.ok(manifest[widget]?.isDynamicEntry, widget)
    const files = staticFiles([page])
    assert.ok(!files.has(manifest[widget].file), page)
    assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file)
      && chunk.dynamicImports?.includes(widget)), page)
  }
})

test('annotation scene graph loads React Flow only when the panel opens', () => {
  const graph = 'src/standard/fanxiu/data-annotation/SceneRelationPanel.tsx'
  assert.ok(manifest[graph]?.isDynamicEntry)
  const immediate = staticFiles([dataAnnotation, annotationWorkspace])
  assert.ok(!immediate.has(manifest[graph].file))
  assert.ok(Object.values(manifest).some(chunk => immediate.has(chunk.file) && chunk.dynamicImports?.includes(graph)))
  for (const file of staticFiles([graph])) assert.doesNotMatch(file, /vue-runtime|element-plus/i)
  assert.ok(!Object.keys(manifest).some(key => /vue-flow|ElkEdge\.vue|VueSceneRelationGraphHost/i.test(key)))
})

test('the entire annotation route is Vue-free and the controller loads after access checks', () => {
  const shellAndRoute = staticFiles([dataAnnotation])
  for (const file of staticFiles([dataAnnotation], { includeDynamic: true })) {
    assert.doesNotMatch(file, /vue-runtime|element-plus|\/el-[^/]+\.js$/i)
  }
  assert.ok(!Object.keys(manifest).some(key => /(?:^|\/)AnnotationWorkspace\.vue(?:$|\?)/.test(key)))
  assert.ok(!shellAndRoute.has(manifest[annotationWorkspace].file))
})

test('annotation dialogs, viewports, inspector and trees load React on demand', () => {
  const immediate = staticFiles([dataAnnotation, annotationWorkspace])
  for (const file of immediate) assert.doesNotMatch(file, /element-plus|\/el-[^/]+\.js$/i)
  for (const name of ['AnnotationFeedbackView', 'BurstManagementPanel', 'GameMacroSettings', 'ImageCompareDialog', 'ShapeToleranceDialog', 'ShapeMaskDialog',
    'ShapeRecognitionDialogs', 'LiveAnnotationViewport', 'ScreenshotAnnotationViewport',
    'AnnotationWorkbenchDetails', 'AnnotationAssetToolbar', 'AnnotationAssetTree', 'AnnotationDetailTrees', 'AnnotationShapeInspector']) {
    const panel = `src/standard/fanxiu/data-annotation/${name}.tsx`
    assert.ok(manifest[panel]?.isDynamicEntry, panel)
    assert.ok(!immediate.has(manifest[panel].file), panel)
    assert.ok(Object.values(manifest).some(chunk => immediate.has(chunk.file) && chunk.dynamicImports?.includes(panel)), panel)
    for (const file of staticFiles([panel])) assert.doesNotMatch(file, /vue-runtime|element-plus/i)
  }
  assert.ok(!Object.keys(manifest).some(key => /StandardPagination\.vue|VuePaginationHost/.test(key)))
})

test('the Wiki activity note loads on demand through the React editor', () => {
  const detail = 'src/standard/fanxiu/wiki/WikiActivityDetail.tsx'
  const note = 'src/standard/fanxiu/wiki/ActivityNotePanel.tsx'
  const detailFiles = staticFiles([detail])
  assert.ok(manifest[detail]?.isDynamicEntry)
  assert.ok(manifest[note]?.isDynamicEntry)
  assert.ok(!detailFiles.has(manifest[note].file))
  assert.ok(Object.values(manifest).some(chunk => detailFiles.has(chunk.file) && chunk.dynamicImports?.includes(note)))
  assert.ok(!Object.keys(manifest).some(key => key.endsWith('/VueActivityNoteHost.ts')))
  assert.ok(!Object.keys(manifest).some(key => /\/(?:SharedNoteEditor|UniversalNoteEditor)\.vue/.test(key)))
})

test('the Wiki catalog and gongfa details load on demand without Vue', () => {
  const detail = 'src/standard/fanxiu/wiki/WikiGongfaDetail.tsx'
  assert.ok(manifest[detail]?.isDynamicEntry)
  assert.ok(!staticFiles([fanxiuWiki]).has(manifest[detail].file))
  assert.ok(manifest[wikiCatalog]?.dynamicImports?.includes(detail))
  assert.ok(!staticFiles([detail]).has(manifest[wikiCatalog].file))
  for (const file of staticFiles([fanxiuWiki, wikiCatalog, detail])) {
    assert.doesNotMatch(file, /app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
  }
  assert.ok(!Object.keys(manifest).some(key => key.endsWith('/wiki/mountWikiCatalog.ts')))
})

test('other Wiki panels load independently of the shared catalog workspace', () => {
  const shellFiles = staticFiles([fanxiuWiki])
  for (const name of ['XianyuanAtlas', 'GuideVideoCatalog', 'PlayerProfilePanel', 'AudioCatalog', 'DoupoRewardCatalog', 'DigitDoorEnhanceCatalog', 'DigitDoorLevelCatalog', 'DigitDoorCharacterCatalog', 'DoupoCharacterCatalog', 'ProtocolCatalog', 'StaticAssetCatalog', 'VisualAssetCatalog', 'LingjieCatalog', 'MailCatalog', 'StorageBagCatalog', 'ItemCatalog']) {
    const key = `src/standard/fanxiu/wiki/${name}.tsx`
    assert.ok(manifest[key]?.isDynamicEntry, key)
    assert.ok(manifest[fanxiuWiki]?.dynamicImports?.includes(key), key)
    assert.ok(!shellFiles.has(manifest[key].file), key)
    for (const file of staticFiles([key])) {
      assert.doesNotMatch(file, /mountWikiCatalog|app-shared|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
    }
  }
})

test('AI chat loads its React conversation workspace without Vue or Element Plus', () => {
  assert.ok(manifest[chatWorkspace]?.isDynamicEntry)
  assert.ok(manifest[aiChat]?.dynamicImports?.includes(chatWorkspace))
  assert.ok(!staticFiles([aiChat]).has(manifest[chatWorkspace].file))
  for (const file of staticFiles([aiChat], { includeDynamic: true })) {
    assert.doesNotMatch(file, /mountChatWorkspace|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('project graph lazy workspace has no Vue runtime, including its on-demand tools', () => {
  assert.ok(manifest[graphWorkspace]?.isDynamicEntry)
  assert.ok(!staticFiles([projectGraph]).has(manifest[graphWorkspace].file))
  assert.ok(manifest[projectGraph].dynamicImports.includes(graphWorkspace))
  for (const file of staticFiles([projectGraph], { includeDynamic: true })) {
    assert.doesNotMatch(file, /mountGraphWorkspace|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('attendance order execution loads Handsontable on demand without Vue', () => {
  assert.ok(manifest[refundExecution]?.isDynamicEntry)
  const initial = staticFiles([attendanceOrders])
  assert.ok(!initial.has(manifest[refundExecution].file))
  assert.ok(Object.values(manifest).some(chunk => initial.has(chunk.file) && chunk.dynamicImports?.includes(refundExecution)))
  for (const file of staticFiles([attendanceOrders], { includeDynamic: true })) {
    assert.doesNotMatch(file, /mountOrderExecution|handsontable-vue|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('music tools load the React analysis workspace lazily without Vue', () => {
  assert.ok(manifest[musicAnalysis]?.isDynamicEntry)
  const initialFiles = staticFiles([musicTools])
  assert.ok(!initialFiles.has(manifest[musicAnalysis].file))
  assert.ok(Object.values(manifest).some(chunk => initialFiles.has(chunk.file)
    && chunk.dynamicImports?.includes(musicAnalysis)))
  for (const file of staticFiles([musicTools], { includeDynamic: true })) {
    assert.doesNotMatch(file, /mountMusicAnalysis|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('Rime settings, prediction, and corpus stay free of Vue runtime dependencies', () => {
  assert.ok(manifest[rimeCorpus]?.isDynamicEntry)
  assert.ok(manifest[rimeContext]?.dynamicImports?.includes(rimeCorpus))
  assert.ok(!staticFiles([rimeContext]).has(manifest[rimeCorpus].file))
  for (const file of staticFiles([rimeContext], { includeDynamic: true })) {
    assert.doesNotMatch(file, /mountCorpus|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('the Codex desktop workbench and all its tools render without Vue', () => {
  for (const file of staticFiles([codexWorkbench], { includeDynamic: true })) {
    assert.doesNotMatch(file, /mountWorkbenchFrame|app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('device files and Chan course share a lazy Vue-free browser', () => {
  assert.ok(manifest[fileMedia]?.isDynamicEntry)
  for (const page of [fileBrowser, chanCourse]) {
    assert.ok(!staticFiles([page]).has(manifest[fileMedia].file), page)
    assert.ok(staticFiles([page], { includeDynamic: true }).has(manifest[fileMedia].file), page)
    for (const file of staticFiles([page], { includeDynamic: true })) {
      assert.doesNotMatch(file, /app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
    }
  }
})

test('device file previews load the React viewer independently of the gallery', () => {
  assert.ok(manifest[deviceFileViewer]?.isDynamicEntry)
  const routeFiles = staticFiles([fileBrowser])
  assert.ok(!routeFiles.has(manifest[deviceFileViewer].file))
  assert.ok(Object.values(manifest).some(chunk => routeFiles.has(chunk.file)
    && chunk.dynamicImports?.includes(deviceFileViewer)))
  for (const file of staticFiles([deviceFileViewer], { includeDynamic: true })) {
    assert.doesNotMatch(file, /DeviceBrowserView|VueGenericFileViewerHost|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
  }
})

test('device gallery loads the Vue-free React sort editor only on demand', () => {
  assert.ok(manifest[gallerySortEditor]?.isDynamicEntry)
  const file = manifest[gallerySortEditor].file
  assert.ok(!staticFiles([fileBrowser]).has(file))
  assert.ok(!staticFiles([fileMedia]).has(file))
  assert.ok(staticFiles([fileMedia], { includeDynamic: true }).has(file))
  for (const dependency of staticFiles([gallerySortEditor], { includeDynamic: true })) {
    assert.doesNotMatch(dependency, /(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus/i)
  }
})

test('Codex history independently loads two Vue-free React panels', () => {
  assert.ok(manifest[codexHistoryDetail]?.isDynamicEntry)
  assert.ok(manifest[codexHistoryWorkload]?.isDynamicEntry)
  assert.ok(manifest[codexHistory]?.dynamicImports?.includes(codexHistoryDetail))
  assert.ok(manifest[codexHistory]?.dynamicImports?.includes(codexHistoryWorkload))
  const detail = staticFiles([codexHistoryDetail], { includeDynamic: true })
  const workload = staticFiles([codexHistoryWorkload], { includeDynamic: true })
  assert.ok(!detail.has(manifest[codexHistory].file))
  assert.ok(!detail.has(manifest[codexHistoryWorkload].file))
  assert.ok(!workload.has(manifest[codexHistoryDetail].file))
  for (const file of [...workload, ...detail, ...staticFiles([codexHistory])]) {
    assert.doesNotMatch(file, /mountHistoryWorkload|vue-runtime|vue-router|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('the sheet grid loads its React settings and access dialogs only when opened', () => {
  const files = staticFiles([sheetGrid])
  assert.ok(manifest[sheetWorkspaceDialogs]?.isDynamicEntry)
  assert.ok(!files.has(manifest[sheetWorkspaceDialogs].file))
  assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file)
    && chunk.dynamicImports?.includes(sheetWorkspaceDialogs)))
})

test('React sheet mount entries do not load Element Plus messages or loading directives', () => {
  for (const entry of [sheetGrid, 'src/standard/stock/eastmoney/mountSyncSheet.ts']) {
    const files = staticFiles([entry])
    assert.deepEqual([...files].filter(file => /\/(?:el-message|el-message-box|el-loading)-[^/]+\.js$/.test(file)), [], entry)
  }
})

test('production entries and dependencies exclude Vue Router and Pinia', async () => {
  const lock = JSON.parse(await readFile(new URL('../package-lock.json', import.meta.url), 'utf8'))
  assert.ok(!Object.keys(lock.packages).some(key => /(?:^|\/)node_modules\/(?:vue-router|pinia)$/.test(key)))
  for (const [key, chunk] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /vue-router|vue-route-registry|pinia|^src\/router\/index\.ts$/i)
    assert.doesNotMatch(chunk.file, /vue-router|vue-route-registry|pinia/i)
  }
})

test('only the opt-in quota comparison loads Vue', () => {
  const tools = new Set([lingnetPanels, paperReading])
  for (const [key, chunk] of Object.entries(manifest)) {
    assert.doesNotMatch(`${key} ${chunk.file}`, /VuePlateEditor(?:Host|Harness)/)
  }
  const visited = new Set()
  function visit(key, dynamic, from) {
    if (key === codexQuotaComparison) {
      assert.ok(dynamic && from === codexQuotas && manifest[key]?.isDynamicEntry, from)
      return
    }
    if (tools.has(key)) {
      assert.ok(dynamic && manifest[key]?.isDynamicEntry, `${from} must load ${key} on demand`)
    }
    if (visited.has(key)) return
    visited.add(key)
    const chunk = manifest[key]
    assert.ok(chunk, `Missing manifest entry: ${key}`)
    assert.doesNotMatch(chunk.file, /\/vue-runtime-/, `${from} unexpectedly loads Vue`)
    for (const dependency of chunk.imports ?? []) visit(dependency, false, key)
    for (const dependency of chunk.dynamicImports ?? []) visit(dependency, true, key)
  }
  const entries = Object.keys(manifest).filter(key => manifest[key].isEntry)
  for (const key of [...entries, ...standaloneMounts]) visit(key, false, 'entry')
})

test('the Freebill route and its lazy workspace have no Vue runtime or Element Plus dependencies', () => {
  const route = 'src/standard/finance/freebill/route.tsx'
  const workspace = manifest[route]?.dynamicImports?.find(key => manifest[key]?.name === 'FreebillWorkspace')
  assert.ok(workspace && manifest[workspace]?.isDynamicEntry, 'Freebill route must load its React workspace')
  for (const file of staticFiles([route], { includeDynamic: true })) {
    assert.doesNotMatch(file, /(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i, route)
  }
})

test('video study and its lazy tool panels have no Vue runtime or Element Plus dependencies', () => {
  const transcript = 'src/standard/video/video-study/TranscriptTool.tsx'
  const initial = staticFiles([videoStudy])
  for (const panel of [transcript, videoStudyResources]) {
    assert.ok(manifest[videoStudy]?.dynamicImports?.includes(panel) && manifest[panel]?.isDynamicEntry)
    assert.ok(!initial.has(manifest[panel].file))
    assert.ok(!staticFiles([panel]).has(manifest[videoStudy].file))
  }
  for (const file of staticFiles([videoStudy], { includeDynamic: true })) {
    assert.doesNotMatch(file, /(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

for (const [name, legacyFile] of [['job-intel', 'page.vue'], ['media-sync', 'MnView.vue']]) {
  test(`the installed ${name} plugin loads a Vue-free React route`, async context => {
    const plugin = `src/plugins/modules/${name}`
    const route = `${plugin}/route.tsx`
    assert.ok(!manifest[`${plugin}/${legacyFile}`], 'the old Vue page must stay out of the build')
    if (!manifest[route]) {
      const installed = await stat(new URL(`../${plugin}/index.ts`, import.meta.url)).then(() => true, error => {
        if (error.code !== 'ENOENT') throw error
        return false
      })
      if (!installed) return context.skip('optional local plugin is absent')
    }
    assert.ok(manifest[route]?.isDynamicEntry, 'the installed plugin must register its React route')
    for (const file of staticFiles([route], { includeDynamic: true })) {
      assert.doesNotMatch(file, /(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
    }
  })
}

test('workbook, Eastmoney and Freebill sheet mounts have no Vue runtime dependencies', () => {
  for (const entry of [sheetGrid, 'src/standard/stock/eastmoney/mountSyncSheet.ts', 'src/standard/finance/freebill/FreebillSheetPanel.tsx']) {
    for (const file of staticFiles([entry], { includeDynamic: true })) {
      assert.doesNotMatch(file, /(?:^|[/_-])vue(?:[-_.]|$)|pinia/i, entry)
    }
  }
})

test('Freebill filter panels load directly in React without Vue or Element Plus', () => {
  const entry = 'src/standard/finance/freebill/FreebillProgramBar.tsx'
  assert.ok(manifest[entry]?.isDynamicEntry, entry)
  for (const file of staticFiles([entry], { includeDynamic: true })) {
    assert.doesNotMatch(file, /(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-(?:date-picker|select|input)/i, entry)
  }
})

test('the sheet grid loads Handsontable without its Vue wrapper', () => {
  const workspace = staticFiles([sheetGrid])
  assert.ok(manifest[handsontableMount]?.isDynamicEntry)
  assert.ok(!workspace.has(manifest[handsontableMount].file))
  const dependencies = Object.values(manifest).filter(chunk => workspace.has(chunk.file))
    .flatMap(chunk => [...(chunk.imports ?? []), ...(chunk.dynamicImports ?? [])])
  assert.ok(dependencies.includes(handsontableMount))
  assert.ok(!dependencies.some(key => key.includes('@handsontable/vue3')))
  for (const file of staticFiles([handsontableMount])) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|vue-handsontable|pinia/i)
  }
})

test('the lookup view loads React only when selected', () => {
  const files = staticFiles([sheetGrid])
  assert.ok(manifest[sheetLookupPanel]?.isDynamicEntry)
  assert.ok(!files.has(manifest[sheetLookupPanel].file))
  assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file) && chunk.dynamicImports?.includes(sheetLookupPanel)))
  for (const file of staticFiles([sheetLookupPanel])) assert.doesNotMatch(file, /vue-runtime|vue-router|pinia/i)
})

test('diary and chat calendar load their shared controller on demand, without Vue', () => {
  assert.ok(manifest[diary].dynamicImports?.includes(diaryCalendarView))
  assert.ok(manifest[chatData].dynamicImports?.includes(chatCalendar))
  for (const view of [diaryCalendarView, chatCalendar]) {
    const files = staticFiles([view])
    assert.ok(!files.has(manifest[diaryCalendar].file), view)
    assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file)
      && chunk.dynamicImports?.includes(diaryCalendar)), view)
  }
  for (const file of staticFiles([diary, ...diaryReactViews, chatData, chatCalendar, diaryCalendar])) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|\/el-(?:message|utils|base|components)[-.]/i)
  }
})

test('Lingnet native tabs and help do not need Vue or the legacy panel adapter', () => {
  const collection = 'src/plugins/modules/lingnet/LingnetCollection.tsx'
  const memory = 'src/plugins/modules/lingnet/LingnetMemory.tsx'
  const skills = 'src/plugins/modules/lingnet/LingnetSkills.tsx'
  const device = 'src/plugins/modules/lingnet/LingnetDeviceSettings.tsx'
  const help = 'src/plugins/modules/lingnet/LingnetHelpContent.tsx'
  const combos = 'src/plugins/modules/lingnet/LingnetCombos.tsx'
  for (const entry of [collection, memory, skills, device, help, combos]) {
    assert.ok(manifest[lingnet].dynamicImports?.includes(entry), entry)
  }
  for (const file of staticFiles([lingnet, collection, memory, skills, device, help, combos])) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|\/el-(?:message|utils|base|components)[-.]|mountLingnetPanels/i)
  }
})

test('production has one application router', () => {
  assert.ok(!Object.keys(manifest).some(key => /startMainApp|mountLegacyApp|LegacyRouteOutlet|src\/router\/index\.ts/.test(key)))
  const routerChunks = Object.values(manifest).filter(chunk =>
    /(?:^|\/)vue-(?:router|route-registry)[-.]/.test(chunk.file))
  assert.deepEqual(routerChunks, [])
})

test('Lingnet device messages load on demand without Vue dependencies', () => {
  const messages = 'src/plugins/modules/lingnet/LingnetDeviceMessages.tsx'
  assert.ok(manifest[messages]?.isDynamicEntry)
  assert.ok(staticFiles([lingnetPanels], { includeDynamic: true }).has(manifest[messages].file))
  for (const file of staticFiles([messages])) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|\/el-(?:message|utils|base|components)[-.]|mountLingnetPanels/i)
  }
})

test('Lingnet native session features load on demand without Vue dependencies', () => {
  const dialogs = ['LingnetFolderPermissions', 'LingnetFolderDirectory', 'LingnetSessionPlacement', 'LingnetSessionDocuments',
    'LingnetSidebarSettings', 'LingnetQueuedMessage', 'LingnetTranscriptNavigation', 'LingnetExecutionStep']
    .map(name => `src/plugins/modules/lingnet/${name}.tsx`)
  const tools = [...dialogs, lingnetMarkdown]
  for (const tool of tools) assert.ok(manifest[tool]?.isDynamicEntry, tool)
  assert.ok(lingnetDraftPreview, 'draft preview shared by the conversation and terminal composers')
  const preview = manifest[lingnetDraftPreview].file
  assert.ok(staticFiles([lingnetPanels], { includeDynamic: true }).has(preview))
  assert.ok(!staticFiles([lingnetPanels]).has(preview))
  for (const file of staticFiles([...tools, lingnetDraftPreview])) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|\/el-(?:message|utils|base|components)[-.]|mountLingnetPanels/i)
  }
})

test('Lingnet session panels load React and exclude their standalone Vue implementations', () => {
  const panels = ['SessionDocuments', 'Skills', 'Memory', 'SessionMemos', 'SessionExcerpts',
    'SessionInfo', 'SideQuestions', 'DeviceMessages']
  const deferred = staticFiles([lingnetPanels], { includeDynamic: true })
  const immediate = staticFiles([lingnetPanels])
  for (const name of panels) {
    const entry = Object.keys(manifest).find(key => manifest[key].name === `Lingnet${name}` && manifest[key].isDynamicEntry)
    assert.ok(entry, name)
    assert.ok(deferred.has(manifest[entry].file), name)
    assert.ok(!immediate.has(manifest[entry].file), name)
    for (const file of staticFiles([entry], { includeDynamic: true })) {
      assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-[^/]+\.js$/i, name)
    }
  }
  const archived = /\/(?:SessionDocumentsPanel|SkillsPanel|MemoryPanel|SessionMemosPanel|SessionExcerptsPanel|SessionContextPanel|SessionAgentsPanel|BtwPanel|MessagesPanel|DirectoryBrowser|MarkdownDoc|MarkdownOutline|DirTree)(?:-[^/]+)?\.(?:vue|js)$/
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\/session-panels\//)
    assert.doesNotMatch(key, archived)
    assert.doesNotMatch(asset.file, archived)
  }
})

test('CodeYun embeds React conversation feedback without shipping Element Plus', async () => {
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch([key, asset.name, asset.file].join(' '), /element-plus|(?:^|[\s/_])el-[^/\s]+\.js/i)
  }
  const { runtime_dependencies } = JSON.parse(await readFile(new URL('lingnet-version.json', dist), 'utf8'))
  assert.ok(!Object.hasOwn(runtime_dependencies, 'element-plus'))
  assert.ok(!Object.hasOwn(runtime_dependencies, 'vue'))
  for (const entry of [lingnetPanels, paperReading]) {
    const css = [...staticFiles([entry])].filter(file => file.endsWith('.css'))
    const styles = await Promise.all(css.map(file => readFile(new URL(file, dist), 'utf8')))
    assert.ok(styles.some(style => style.includes('.lingnet-feedback-notice')), entry)
  }
})

test('the runtime page mounts the React temperature panel on demand', () => {
  assert.ok(manifest[hardwareTemperatures]?.isDynamicEntry)
  assert.ok(!staticFiles([clusterRuntime]).has(manifest[hardwareTemperatures].file))
})

test('paper reference PDF is a lazy React view', () => {
  const pdf = manifest[paperPdf]
  assert.ok(pdf?.isDynamicEntry)
  const catalog = staticFiles([researchPapers])
  assert.ok(!catalog.has(pdf.file))
  assert.ok(Object.values(manifest).some(chunk => catalog.has(chunk.file)
    && chunk.dynamicImports?.includes(paperPdf)))
  for (const file of staticFiles([paperPdf])) {
    assert.doesNotMatch(file, /app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)/i)
  }
})

test('the PDF reading workbench stays Vue-free with the article and side tools on demand', () => {
  assert.ok(manifest[paperReadingWorkspace]?.isDynamicEntry)
  assert.ok(manifest[paperReadingWorkspace]?.dynamicImports?.includes(paperPdf))
  const catalog = staticFiles([researchPapers])
  const workspace = staticFiles([paperReadingWorkspace, paperPdf])
  assert.ok(!catalog.has(manifest[paperReadingWorkspace].file))
  assert.ok(!workspace.has(manifest[paperReading].file))
  assert.ok(!workspace.has(manifest[researchPapers].file))
  assert.ok(!staticFiles([paperReading]).has(manifest[paperReadingWorkspace].file))
  const knowledgePanels = ['PaperFaq', 'PaperTenQuestions'].map(name => {
    const entry = manifest[paperReadingWorkspace]?.dynamicImports?.find(key => manifest[key].name === name)
    assert.ok(entry && manifest[entry]?.isDynamicEntry, name)
    assert.ok(!workspace.has(manifest[entry].file), name)
    return entry
  })
  for (const file of [...workspace, ...staticFiles(knowledgePanels)]) {
    assert.doesNotMatch(file, /app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
})

test('the paper article and its reading tools load without the conversation workspace', () => {
  const workspace = manifest[paperReadingWorkspace]
  const entry = workspace.dynamicImports.find(key => manifest[key].name === 'PaperArticle')
  assert.ok(entry && manifest[entry]?.isDynamicEntry)
  assert.ok(!staticFiles([paperReadingWorkspace]).has(manifest[entry].file))
  assert.ok(!staticFiles([paperReading], { includeDynamic: true }).has(manifest[entry].file))
  for (const file of staticFiles([entry], { includeDynamic: true })) {
    assert.doesNotMatch(file, /app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i, file)
  }
})

test('paper chat shares the Lingnet React conversation without Vue dependencies', () => {
  assert.ok(manifest[paperReadingWorkspace]?.dynamicImports?.includes(paperReading))
  const chat = staticFiles([paperReading], { includeDynamic: true })
  const immediate = staticFiles([paperReading])
  // Queue controls also import this component, so Rollup may emit a shared dynamic chunk.
  const modelConfiguration = Object.keys(manifest).find(key => manifest[key].name === 'LingnetModelConfiguration'
    && manifest[key].isDynamicEntry)
  assert.ok(modelConfiguration)
  const components = ['LingnetTranscriptNavigation', 'LingnetExecutionStep', 'LingnetQueuedMessage',
    'LingnetTurnStyle', 'LingnetPermissionCard', 'LingnetConversationDirectory', 'LingnetContextMeter', 'LingnetPermissionMode',
    'LingnetComposerActions', 'LingnetComposerField', 'LingnetComposerDraft', 'LingnetSessionTriggers',
    'LingnetConversationStatus', 'LingnetSessionQueue', 'LingnetMessageMetrics', 'LingnetMessageFeedback', 'LingnetMessageMenu',
    'LingnetMessageImagePreview', 'LingnetMessageImageViewer', 'LingnetTranscriptChrome']
    .map(name => `src/plugins/modules/lingnet/${name}.tsx`)
  for (const component of [lingnetMarkdown, modelConfiguration, ...components]) {
    const entry = manifest[component]
    assert.ok(entry?.isDynamicEntry && chat.has(entry.file), component)
    assert.ok(!immediate.has(entry.file), component)
  }
  assert.ok(lingnetDraftPreview)
  assert.ok(chat.has(manifest[lingnetDraftPreview].file))
  assert.ok(!immediate.has(manifest[lingnetDraftPreview].file))
  for (const file of staticFiles(['src/plugins/modules/lingnet/LingnetPermissionCard.tsx',
    'src/plugins/modules/lingnet/LingnetConversationDirectory.tsx', 'src/plugins/modules/lingnet/LingnetContextMeter.tsx',
    'src/plugins/modules/lingnet/LingnetPermissionMode.tsx', 'src/plugins/modules/lingnet/LingnetComposerActions.tsx',
    'src/plugins/modules/lingnet/LingnetComposerField.tsx', 'src/plugins/modules/lingnet/LingnetComposerDraft.tsx',
    'src/plugins/modules/lingnet/LingnetSessionTriggers.tsx', 'src/plugins/modules/lingnet/LingnetConversationStatus.tsx',
    'src/plugins/modules/lingnet/LingnetSessionQueue.tsx'])) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-(?:message|utils|base|components)[-.]/i)
  }
  for (const file of staticFiles([modelConfiguration,
    'src/plugins/modules/lingnet/LingnetSessionQueue.tsx', 'src/plugins/modules/lingnet/LingnetMessageMetrics.tsx',
    'src/plugins/modules/lingnet/LingnetMessageFeedback.tsx', 'src/plugins/modules/lingnet/LingnetMessageMenu.tsx',
    lingnetDraftPreview, 'src/plugins/modules/lingnet/LingnetMessageImagePreview.tsx',
    'src/plugins/modules/lingnet/LingnetMessageImageViewer.tsx',
    'src/plugins/modules/lingnet/LingnetTranscriptChrome.tsx'], { includeDynamic: true })) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-(?:message|utils|base|components)[-.]/i)
  }
  assert.ok(![...chat].some(file => /(?:^|\/)PaperChat[-.]/.test(file)))
  for (const file of chat) assert.doesNotMatch(file,
    /(?:^|[/_-])(?:vue|pinia)(?:[-_.]|$)|userStore|element-plus|mountChatWorkspace|\/el-[^/]+\.js$/i)
  assert.ok(!Object.keys(manifest).some(key => /features\/research\/paper\/PaperChat\.vue$/.test(key)))
})

test('production limits Vue components to the quota comparison and excludes standalone Lingnet views', () => {
  const quotaComparison = staticFiles([codexQuotaComparison])
  const archived = /\/(?:SessionTriggers|TurnStyleControl|PermissionCard|DirectoryPicker|ContextMeter|ModelConfiguration|ChannelPicker|SupplierQuota|ToolGroup|ToolCard|ThinkingBlock|ToolIcon|DraftImagePreview|PromptRail|StickyPrompt)(?:-[^/]+)?\.(?:vue|js)$/
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\//)
    if (/\.vue(?:\?|$)/.test(key)) assert.ok(quotaComparison.has(asset.file), key)
    assert.doesNotMatch(key, /\/(?:mountChatWorkspace|chatSessionVue)[-.]/)
    assert.doesNotMatch(key, archived)
    assert.doesNotMatch(asset.file, archived)
  }
  for (const file of staticFiles([lingnetPanels, paperReading], { includeDynamic: true })) {
    assert.doesNotMatch(file, /\/el-(?:alert|loading)[-.]/)
  }
  assert.ok(staticFiles([lingnetPanels], { includeDynamic: true }).has(manifest[lingnetSessions]?.file))
  assert.ok([...staticFiles([lingnetSessions])].some(file => /\/reader-dock-[^/]+\.js$/.test(file)))
})

test('web and paper conversations load the React workspace and message card styles', async () => {
  for (const surface of [lingnetPanels, paperReading]) {
    const graph = staticFiles([surface], { includeDynamic: true })
    const styles = await Promise.all([...graph].filter(file => file.endsWith('.css'))
      .map(file => readFile(new URL(file, dist), 'utf8')))
    assert.ok(styles.some(style => style.includes('.lingnet-message-item')), surface)
    assert.ok(styles.some(style => style.includes('.lingnet-chat .composer-editor')), surface)
  }
})

test('conversation folding and terminal confirmation use the React transcript controls', async () => {
  for (const surface of [lingnetPanels, paperReading]) {
    const graph = staticFiles([surface], { includeDynamic: true })
    const styles = await Promise.all([...graph].filter(file => file.endsWith('.css'))
      .map(file => readFile(new URL(file, dist), 'utf8')))
    assert.ok(styles.some(style => style.includes('.lingnet-transcript-process')), surface)
  }
  const terminalApproval = 'src/plugins/modules/lingnet/LingnetTerminalApproval.tsx'
  const terminal = manifest[terminalApproval]
  assert.ok(terminal?.isDynamicEntry)
  assert.ok(staticFiles([lingnetPanels], { includeDynamic: true }).has(terminal.file))
  assert.ok(!staticFiles([lingnetPanels]).has(terminal.file))
  assert.ok(!staticFiles([paperReading], { includeDynamic: true }).has(terminal.file))
  for (const file of staticFiles([terminalApproval])) assert.doesNotMatch(file, /\/(?:vue-runtime|pinia|element-plus)-/)
})

test('Lingnet sidebar dialogs load React without the standalone Vue dialogs', () => {
  const routeFiles = staticFiles([lingnetPanels], { includeDynamic: true })
  for (const name of ['FolderDirectory', 'FolderPermissions', 'SessionPlacement', 'SidebarSettings']) {
    const component = `src/plugins/modules/lingnet/Lingnet${name}.tsx`
    const entry = manifest[component]
    assert.ok(entry?.isDynamicEntry, component)
    assert.ok(routeFiles.has(entry.file), component)
    for (const file of staticFiles([component], { includeDynamic: true })) {
      assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-[^/]+\.js$/i)
    }
  }
  for (const key of Object.keys(manifest)) {
    assert.doesNotMatch(key, /\/(?:FolderDirectoryDialog|FolderPermissionsDialog|PermissionMembers|SessionPlacementDialog|SidebarSettingsDialog)\.vue$/)
  }
})

test('Lingnet terminal composer loads React without the standalone Vue composer', () => {
  const composer = 'src/plugins/modules/lingnet/LingnetTerminalComposer.tsx'
  const entry = manifest[composer]
  assert.ok(entry?.isDynamicEntry)
  assert.ok(staticFiles([lingnetPanels], { includeDynamic: true }).has(entry.file))
  assert.ok(!staticFiles([lingnet]).has(entry.file))
  assert.ok(!staticFiles([paperReading], { includeDynamic: true }).has(entry.file))
  for (const file of staticFiles([composer], { includeDynamic: true })) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
  assert.ok(!Object.keys(manifest).some(key => /\/standalone\/conversation\/TerminalComposer\.vue$/.test(key)))
})

test('Lingnet sidebar menus load on demand without the standalone Vue menus', () => {
  const menu = 'src/plugins/modules/lingnet/LingnetSidebarMenu.tsx'
  const entry = manifest[menu]
  assert.ok(entry?.isDynamicEntry)
  assert.ok(staticFiles([lingnetPanels], { includeDynamic: true }).has(entry.file))
  assert.ok(!staticFiles([lingnet]).has(entry.file))
  for (const file of staticFiles([menu], { includeDynamic: true })) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
  assert.ok(!Object.keys(manifest).some(key => /\/(?:ContextSubmenu|SidebarMenu)\.vue$/.test(key)))
})

test('Lingnet and paper share a Vue-free new-session control', async () => {
  const pickerFiles = staticFiles([paperSessionPicker])
  const workspaceFiles = staticFiles([lingnetSessions])
  const sharedScripts = [...pickerFiles].filter(file => file.endsWith('.js') && workspaceFiles.has(file))
  const controls = await Promise.all(sharedScripts.map(async file => ({
    file, code: await readFile(new URL(file, dist), 'utf8'),
  })))
  const control = controls.find(({ code }) => code.includes('lingnet-new-session-popup'))
  assert.ok(control, 'both entry points load the same new-session control')
  assert.ok(!staticFiles([lingnet]).has(control.file))
  for (const file of workspaceFiles) {
    assert.doesNotMatch(file, /vue-runtime|vue-router|pinia|element-plus|\/el-[^/]+\.js$/i)
  }
  assert.ok(!Object.keys(manifest).some(key => /\/NewSessionButton\.vue$/.test(key)))
})

test('CodeYun excludes the standalone Lingnet message image views', () => {
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\/message-image\/|\/(?:MessageImagePreview|MessageImageViewer)\.vue$/)
    assert.doesNotMatch(asset.file, /\/(?:MessageImagePreview|MessageImageViewer)-[^/]+\.js$/)
  }
})

test('CodeYun excludes the standalone Lingnet queue views from every build entry', () => {
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\/queue\/|\/(?:SessionQueue|QueueControl|QueueModelEditor|QueuePlan|QueuePlanActions|QueueRowMenu|QueuedMessage|QueuedImage|QueuedText|QueuedComments)\.vue$/)
    assert.doesNotMatch(asset.file, /\/(?:SessionQueue|QueueControl|QueueModelEditor|QueuePlan|QueuePlanActions|QueueRowMenu|QueuedMessage|QueuedImage|QueuedText|QueuedComments)-[^/]+\.js$/)
  }
})

test('CodeYun bundles the React message metrics without their standalone Vue tooltips', () => {
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\/message-metrics\/|\/(?:PriceDetails|QuestionSize)\.vue$/)
    assert.doesNotMatch(asset.file, /\/(?:PriceDetails|QuestionSize)-[^/]+\.js$/)
  }
})

test('CodeYun excludes the standalone Lingnet feedback controls', () => {
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\/message-feedback\/|\/(?:FeedbackBar|FeedbackEditor|TagInput)\.vue$/)
    assert.doesNotMatch(asset.file, /\/(?:FeedbackBar|FeedbackEditor|TagInput)-[^/]+\.js$/)
  }
})

test('CodeYun excludes the standalone Lingnet message menu', () => {
  for (const [key, asset] of Object.entries(manifest)) {
    assert.doesNotMatch(key, /\/standalone\/message-menu\/|\/MessageMenu\.vue$/)
    assert.doesNotMatch(asset.file, /\/MessageMenu-[^/]+\.js$/)
  }
})

test('the shared conversation hosts omit the retired bubble and standalone Markdown runtimes', async () => {
  const conversationAssets = staticFiles([lingnetPanels, paperReading], { includeDynamic: true })
  const styles = await Promise.all([...conversationAssets].filter(file => file.endsWith('.css')).map(async file => {
    const css = await readFile(new URL(file, dist), 'utf8')
    assert.doesNotMatch(css, /\.elx-bubble\b/, file)
    return css
  }))
  assert.ok(styles.some(css => /\.user-bubble\b/.test(css)), 'Missing user message styles')
  const { runtime_dependencies } = JSON.parse(await readFile(new URL('lingnet-version.json', dist), 'utf8'))
  assert.ok(!Object.hasOwn(runtime_dependencies, 'vue-element-plus-x'))
  assert.ok(!Object.hasOwn(runtime_dependencies, 'x-sender'))
  assert.ok(!Object.hasOwn(runtime_dependencies, 'x-markdown-vue'))
  assert.ok(!Object.keys(manifest).some(key => /(?:StandaloneMarkdown|MermaidBlock)\.vue$/.test(key)))
})

test('the paper conversation picker loads separately from the shared React conversation', () => {
  assert.ok(manifest[paperSessionPicker]?.isDynamicEntry)
  assert.ok(manifest[paperReadingWorkspace]?.dynamicImports?.includes(paperSessionPicker))
  assert.ok(!staticFiles([paperReadingWorkspace]).has(manifest[paperSessionPicker].file))
  const selectorChunk = manifest[paperSessionPicker].file
  const sessionState = Object.keys(manifest).find(key => manifest[key].name === 'LingnetSessionState')
  assert.ok(manifest[sessionState]?.file)
  assert.ok(staticFiles([paperSessionPicker]).has(manifest[sessionState].file))
  const workspace = 'src/plugins/modules/lingnet/mountSessionsWorkspace.tsx'
  assert.ok(manifest[lingnetPanels].dynamicImports?.includes(workspace))
  assert.ok(staticFiles([workspace]).has(manifest[sessionState].file))
  assert.ok(!staticFiles([paperReading], { includeDynamic: true }).has(selectorChunk))
  for (const file of [...staticFiles([paperReadingWorkspace]), ...staticFiles([paperSessionPicker], { includeDynamic: true })]) {
    assert.doesNotMatch(file, /(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|\/el-[^/]+\.js$/i)
    assert.notEqual(file, manifest[paperReading].file)
  }
})

test('storage routes load duplicate analysis on demand without Vue', () => {
  const widget = manifest[storageDuplicates]
  assert.ok(widget?.isDynamicEntry)
  for (const page of [treeSize, wechatStorage]) {
    const files = staticFiles([page])
    assert.ok(!files.has(widget.file), page)
    assert.ok(Object.values(manifest).some(chunk => files.has(chunk.file)
      && chunk.dynamicImports?.includes(storageDuplicates)), page)
  }
  for (const file of staticFiles([storageDuplicates])) {
    assert.doesNotMatch(file, /app-shared|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)/i)
  }
})

test('the storage dashboard does not load the analysis or maintenance pane', () => {
  const dashboard = staticFiles([storageManager])
  for (const pane of [storageAnalysis, storageMaintenance]) {
    assert.ok(manifest[pane]?.isDynamicEntry, pane)
    assert.ok(!dashboard.has(manifest[pane].file), pane)
  }
})

test('the account editor and permission tree have separate lazy chunks', () => {
  const shell = staticFiles([accountsRoute])
  for (const page of [accountsView, permissionsView]) {
    assert.ok(manifest[page]?.isDynamicEntry, page)
    assert.ok(!shell.has(manifest[page].file), page)
  }
  assert.ok(!staticFiles([permissionsView]).has(manifest[accountsView].file))
})

test('the AI quota page keeps charts outside the entry chunk', () => {
  const shell = staticFiles([codexQuotas])
  const comparison = manifest[codexQuotaComparison]
  assert.ok(comparison?.isDynamicEntry)
  assert.ok(!shell.has(comparison.file))
  assert.ok(![...shell].some(file => /vue-runtime|element-plus/i.test(file)))
  assert.ok(manifest[codexQuotaChart]?.isDynamicEntry, codexQuotaChart)
  assert.ok(!shell.has(manifest[codexQuotaChart].file))
  assert.ok(![...shell].some(file => /echarts|zrender/.test(file)))
})

test('the stock workbench keeps the market chart outside the report entry', () => {
  const shell = staticFiles([eastmoneyTrade])
  assert.ok(manifest[eastmoneyChart]?.isDynamicEntry, eastmoneyChart)
  assert.ok(!shell.has(manifest[eastmoneyChart].file))
})

test('3D and 2D body tools load independently', () => {
  for (const entry of [bodyModel, legacyBodyMap]) {
    const files = staticFiles([bodyMap])
    assert.ok(manifest[entry].isDynamicEntry, entry)
    assert.ok(!files.has(manifest[entry].file), entry)
  }
  assert.ok(!staticFiles([legacyBodyMap]).has(manifest[bodyModel].file))
  assert.ok(!staticFiles([bodyModel]).has(manifest[legacyBodyMap].file))
})

test('world clock can load without either map renderer', () => {
  assert.equal(globeEntries.length, 1, 'Expected one lazy globe route importing both renderers')
  const files = staticFiles([globePage])
  for (const entry of [globeSurface, equalEarthMap]) {
    assert.ok(manifest[entry].isDynamicEntry, entry)
    assert.ok(!files.has(manifest[entry].file), entry)
  }
  for (const file of files) assert.doesNotMatch(file, /maplibre/)
})

test('native navigation starts without the legacy driver, Vue runtime, or Pinia', async () => {
  const files = staticFiles(['index.html', mainApp])
  for (const file of files) {
    assert.doesNotMatch(file, /app-shared|startMainApp|mountLegacyApp|pinia|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)/i)
    if (!file.endsWith('.js')) continue
    const code = await readFile(new URL(file, dist), 'utf8')
    assert.doesNotMatch(code, /__VUE_DEVTOOLS_GLOBAL_HOOK__|__VUE_INSTANCE_SETTERS__|__VUE_ROUTER_DEVTOOLS__/, file)
  }
})
