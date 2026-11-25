import api from '@/api'
import { canvasPng, imageDataUrl, copyPng, downloadImage } from './imageTransfer'
import { presentFrame } from './framePresentation'
import { WindowStream, type StreamMetadata } from './windowStream'

export interface NativeWindow {
  id: string
  title: string
  application: string
  width: number
  height: number
  read_only?: boolean
  icon?: string
}

type Zoom = 'fit' | number
type RateUnit = 'seconds' | 'fps'
type Elements = {
  workspace: HTMLElement
  stage: HTMLElement
  canvas: HTMLCanvasElement
  typingInput: HTMLTextAreaElement
}

export function initialProjectionView() {
  return {
    windows: [] as NativeWindow[], openWindows: [] as NativeWindow[], failedIcons: new Set<string>(),
    selected: '', listing: false, token: '', error: '', status: '等待画面',
    streamAvailable: false, streamEnabled: true, streamActive: false,
    displayScale: 1, viewportSize: { width: 0, height: 0 }, displaySize: { width: 0, height: 0 },
    autoUpdate: false, pageHidden: document.hidden, rateValue: 2.5 as number | string, rateUnit: 'seconds' as RateUnit,
    busy: false, zoom: 'fit' as Zoom, syncStats: '',
  }
}

export type ProjectionView = ReturnType<typeof initialProjectionView>

function waitForRetry(milliseconds: number, signal: AbortSignal) {
  return new Promise<void>(resolve => {
    if (signal.aborted) { resolve(); return }
    const timer = setTimeout(done, milliseconds)
    signal.addEventListener('abort', done, { once: true })
    function done() {
      clearTimeout(timer)
      signal.removeEventListener('abort', done)
      resolve()
    }
  })
}

/** Native input and frame presentation share window identity and cancellation, independent of the UI renderer. */
export function createWindowProjection({ workspace, stage, canvas, typingInput }: Elements, publish: (view: ProjectionView) => void) {
  const state = initialProjectionView()
  const lifetime = new AbortController()
  let viewRevision = 0
  let inputToken = '', windowId = ''
  let totalBytes = 0
  let frameSamples: { at: number; bytes: number }[] = []
  const zooms: Record<string, Zoom> = {}
  const pendingActions = new Set<string>(), pendingViews = new Set<number>()
  let activationTail: Promise<unknown> = Promise.resolve()
  const frameTasks = new Map<number, Promise<boolean>>()
  const frameControllers = new Map<number, AbortController>()

  function notify() {
    if (disposed) return
    const samples = frameSamples
    let syncStats = ''
    if (samples.length >= 2) {
      const seconds = (samples[samples.length - 1]!.at - samples[0]!.at) / 1000
      if (seconds > 0) {
        const bytes = samples.slice(1).reduce((sum, sample) => sum + sample.bytes, 0)
        syncStats = `${((samples.length - 1) / seconds).toFixed(1)} fps · ≈ ${(bytes / seconds / 1024).toFixed(0)} KB/s`
      }
    }
    publish({ ...state, busy: busy(), zoom: zoom(), syncStats })
  }
  const current = () => state.windows.find(window => window.id === state.selected) ?? state.openWindows.find(window => window.id === state.selected)
  const zoom = () => zooms[state.selected] ?? 'fit'
  const busy = () => pendingActions.has(state.selected) || pendingViews.has(viewRevision)
  const updateOnOperation = () => !state.autoUpdate
  const requestedIntervalMs = () => state.rateUnit === 'seconds'
    ? Math.max(1 / 30, Math.min(3600, Number(state.rateValue) || 2.5)) * 1000
    : 1000 / Math.max(1 / 3600, Math.min(30, Number(state.rateValue) || .4))

  async function screenshot() {
    if(!state.token || busy()) return
    const revision=viewRevision
    // toBlob snapshots the complete native-resolution canvas, independent of zoom.
    const png=canvasPng(canvas)
    try {
      try {
        await copyPng(png)
        if(revision===viewRevision) state.status='截图已复制'
      } catch {
        const blob = await png
        if (disposed || revision !== viewRevision) return
        const url=URL.createObjectURL(blob)
        try { downloadImage(url) } finally { setTimeout(()=>URL.revokeObjectURL(url),1000) }
        if(revision===viewRevision) state.status='浏览器未允许复制，截图已下载'
      }
      if(!disposed && revision===viewRevision) typingInput.focus({preventScroll:true})
    } catch(e) { if(revision===viewRevision) state.error=failure(e) }
    finally { notify() }
  }
  async function loadWindows() {
    if (disposed || state.listing) return
    state.listing=true; notify()
    try {
      const {data} = await api.get<{windows:NativeWindow[]}>('/desktop-windows', { signal: lifetime.signal })
      if (disposed) return
      state.windows=data.windows
      state.failedIcons=new Set()
      state.openWindows=state.openWindows.map(tab=>data.windows.find(window=>window.id===tab.id) || tab)
      notify()
      if(!state.selected) {
        const preferred=data.windows.find(w=>/^(codex|chatgpt)\.exe$/i.test(w.application))
        if(preferred) await selectWindow(preferred.id)
      }
    } catch(e) { state.error=failure(e) } finally { state.listing=false; notify() }
  }
  function activateWindow(id: string, revision: number) {
    // Serialize foreground changes and skip any replaced view before its request starts.
    const activation = activationTail.then(async () => {
      if (disposed || revision !== viewRevision) return
      return api.post<{ notice?: string }>('/desktop-windows/activate', { window_id: id }, {
        timeout: 15000,
        signal: lifetime.signal,
      })
    })
    activationTail = activation.catch(() => undefined)
    return activation
  }
  async function selectWindow(id:string) {
    const window=state.windows.find(window=>window.id===id) || state.openWindows.find(window=>window.id===id)
    if(disposed || !window) return
    stopStream()
    if(!state.openWindows.some(tab=>tab.id===id)) state.openWindows = [...state.openWindows, window]
    clearGestures()
    const revision=++viewRevision
    for(const controller of frameControllers.values()) controller.abort()
    pendingViews.add(revision)
    state.selected=id; state.token=''; inputToken=''; windowId=''; resetFramePacing()
    state.error=''; state.status='正在读取应用画面…'
    clearTimeout(later)
    canvas.getContext('2d')?.clearRect(0,0,canvas.width,canvas.height)
    schedule()
    notify()
    try {
      // Activation is never replayed after a lost response; only the frame GET retries.
      let notice=''
      try {
        notice=(await activateWindow(id, revision))?.data.notice || ''
      } catch(e) { if(!temporaryConnectionFailure(e)) throw e }
      if(disposed || revision!==viewRevision) return
      await refresh()
      if(disposed || revision!==viewRevision) return
      startStream()
      if (!window.read_only) typingInput.focus({preventScroll:true})
      if(notice) state.error=notice
    } catch(e) { if(revision===viewRevision) state.error=failure(e) }
    finally { pendingViews.delete(revision); notify() }
  }
  async function closeWindowTab(id:string) {
    const index=state.openWindows.findIndex(tab=>tab.id===id)
    if(index<0) return
    state.openWindows = state.openWindows.filter(tab => tab.id !== id)
    if(state.selected!==id) { notify(); return }
    stopStream()
    const next=state.openWindows[Math.min(index,state.openWindows.length-1)]
    if(next) { await selectWindow(next.id); return }
    clearGestures(); clearTimeout(later)
    viewRevision++
    for(const controller of frameControllers.values()) controller.abort()
    state.selected=''; state.token=''; inputToken=''; windowId=''
    state.error=''; state.status='等待画面'
    canvas.getContext('2d')?.clearRect(0,0,canvas.width,canvas.height)
    schedule()
    notify()
  }
  function moveWindowTab(id:string, before:string) {
    if(id===before) return
    const index=state.openWindows.findIndex(tab=>tab.id===id)
    if(index<0 || !state.openWindows.some(tab=>tab.id===before)) return
    const tabs = [...state.openWindows]
    const [tab] = tabs.splice(index, 1)
    tabs.splice(tabs.findIndex(item => item.id === before), 0, tab!)
    state.openWindows = tabs
    notify()
  }
  let liveStream:WindowStream | undefined
  let streamRetry:ReturnType<typeof setTimeout> | undefined
  function stopStream() {clearTimeout(streamRetry);liveStream?.stop();liveStream=undefined;state.streamActive=false}
  function startStream(attempt=0) {
    if(disposed || !state.streamAvailable || !state.streamEnabled || current()?.read_only || !state.selected || document.hidden) return
    stopStream()
    if(!('requestVideoFrameCallback' in document.createElement('video'))) return
    const revision=viewRevision
    state.streamActive=true; clearTimeout(timer); clearTimeout(later); observationRevision++
    state.status='正在连接实时视频…'
    liveStream=new WindowStream(canvas,(data:StreamMetadata)=>{
      if(disposed || revision!==viewRevision) return
      windowId=data.window_id;inputToken=data.input_token;captureMode='window';fitCanvas()
    },text=>{if(!disposed && revision===viewRevision) { state.status=text; notify() }},message=>{
      if(disposed || revision!==viewRevision) return
      liveStream=undefined;state.streamActive=false;state.status=message
      if(attempt<1 && state.streamEnabled) streamRetry=setTimeout(()=>{if(!disposed && revision===viewRevision) startStream(attempt+1)},1500)
      else state.streamEnabled=false
      void refresh();schedule();notify()
    },api)
    void liveStream.start(state.selected)
    notify()
  }
  function setStreamEnabled(enabled: boolean) {
    if (state.streamEnabled === enabled) return
    state.streamEnabled = enabled
    stopStream()
    if (enabled) startStream()
    else { void refresh(); schedule() }
    notify()
  }
  let composing = false, compositionRevision = -1, typedText = '', typingTimer: ReturnType<typeof setTimeout> | undefined
  function flushTyping() {
    clearTimeout(typingTimer)
    if(!typedText) return
    const text=typedText; typedText=''; enqueue({action:'type',text})
  }
  function typeText(text:string) {
    if(!text || !inputToken || current()?.read_only) return
    flushClick()
    if(typedText.length+text.length>4096) flushTyping()
    typedText+=text; clearTimeout(typingTimer); typingTimer=setTimeout(flushTyping,40)
  }
  function typingChanged(event:Event) {
    if(composing || (event as InputEvent).isComposing) return
    typeText(typingInput.value)
    typingInput.value=''
  }
  function compositionStarted() { composing=true; compositionRevision=viewRevision }
  function compositionFinished() {
    composing=false
    if(compositionRevision===viewRevision) typeText(typingInput.value)
    typingInput.value=''
  }
  function typingBeforeInput(event:InputEvent) {
    if(composing || event.isComposing || !inputToken || current()?.read_only) return
    const keys:Record<string,string>={deleteContentBackward:'backspace',deleteContentForward:'delete',insertLineBreak:'enter',insertParagraph:'enter'}
    if(keys[event.inputType]) { event.preventDefault(); flushClick(); flushTyping(); enqueue({action:'key',key:keys[event.inputType]}) }
  }
  let stageFrame = 0
  function fitCanvas() {
    const width = stage.clientWidth, height = stage.clientHeight
    if (!canvas.width || !canvas.height) return
    const selectedZoom = zoom()
    const scale = selectedZoom === 'fit'
      ? Math.max(0, Math.min(4, (width - 24) / canvas.width, (height - 24) / canvas.height))
      : selectedZoom
    state.viewportSize = { width, height }
    state.displayScale = scale
    state.displaySize = { width: canvas.width * scale, height: canvas.height * scale }
  }
  type ZoomFocus = {point:Point; clientX:number; clientY:number}
  let pendingZoom: { value: Zoom; focus?: ZoomFocus } | undefined
  function zoomFocus(clientX?:number, clientY?:number): ZoomFocus | undefined {
    const viewport=stage.getBoundingClientRect(), image=canvas.getBoundingClientRect()
    if(!image.width || !image.height) return
    const x=clientX ?? viewport.left+stage.clientWidth/2, y=clientY ?? viewport.top+stage.clientHeight/2
    return {point:{x:(x-image.left)/image.width,y:(y-image.top)/image.height},clientX:x,clientY:y}
  }
  function changeZoom(value:Zoom, focus=zoomFocus()) {
    if(!state.selected) return
    zooms[state.selected]=value==='fit' ? value : Math.max(.1,Math.min(4,value))
    pendingZoom = { value, focus }
    fitCanvas()
    notify()
  }
  function applyZoomFocus() {
    if (!pendingZoom) return
    const { value, focus } = pendingZoom
    pendingZoom = undefined
    if(value==='fit') { stage.scrollTo(0,0); return }
    if(focus) {
      const rect=stage.getBoundingClientRect()
      stage.scrollLeft=canvas.offsetLeft+focus.point.x*state.displaySize.width-(focus.clientX-rect.left)
      stage.scrollTop=canvas.offsetTop+focus.point.y*state.displaySize.height-(focus.clientY-rect.top)
    }
  }
  function stepZoom(direction:number) { void changeZoom(state.displayScale*(direction>0?1.2:1/1.2)) }
  // Capture cost, static frames and transport budget can lower the requested ceiling.
  const imageBudget = 1024*1024
  let captureCostMs=0, idleIntervalMs=100, nextAutomaticAt=0, observationRevision=0
  function resetFramePacing() { captureCostMs=0; idleIntervalMs=requestedIntervalMs(); nextAutomaticAt=0; frameSamples=[] }
  function observationChanged() {
    resetFramePacing()
    if (state.autoUpdate) clearTimeout(later)
    schedule()
    notify()
  }
  function setAutoUpdate(enabled: boolean) {
    state.autoUpdate = enabled
    observationChanged()
  }
  function setRateValue(value: string) {
    const interval = requestedIntervalMs()
    state.rateValue = value
    if (interval === requestedIntervalMs()) notify()
    else observationChanged()
  }
  function setRateUnit(unit: RateUnit) {
    const interval=requestedIntervalMs()
    state.rateUnit=unit
    state.rateValue=state.rateUnit==='seconds'?interval/1000:1000/interval
    observationChanged()
  }
  function normalizeRate() {
    state.rateValue=state.rateUnit==='seconds'?requestedIntervalMs()/1000:1000/requestedIntervalMs()
    notify()
  }
  let captureMode: 'window'|'screen'|'adb' = 'window'
  let disposed = false, timer: ReturnType<typeof setTimeout> | undefined
  let later: ReturnType<typeof setTimeout> | undefined
  interface Frame { token: string; input_token: string; window_id: string; capture_mode: 'window' | 'screen' | 'adb'; width: number; height: number; image_bytes: number; patches: {x:number; y:number; image:string}[] }
  function temporaryConnectionFailure(e: unknown) {
    const error=e as {response?:{status?:number;data?:{detail?:string}}; code?:string}
    // Backend capture errors also use 503, but their detail requires user action.
    if(error.response?.data?.detail) return false
    return [502,503,504].includes(error.response?.status || 0) || ['ERR_NETWORK','ECONNABORTED','ETIMEDOUT'].includes(error.code || '')
  }
  function failure(e: unknown) {
    if(temporaryConnectionFailure(e)) return '画面连接暂时中断，服务可能正在更新。自动观察会继续重连，也可点击刷新。'
    return (e as {response?:{data?:{detail?:string}}}).response?.data?.detail || String(e)
  }
  async function readFrame(requestedWindow:string, revision:number, previousToken:string, signal:AbortSignal) {
    for(let attempt=0; ; attempt++) {
      try {
        return await api.get<Frame>('/desktop-windows/frame', {params:{window_id:requestedWindow,token:previousToken || undefined},timeout:15000,signal})
      } catch(e) {
        if(!temporaryConnectionFailure(e) || attempt>=2 || signal.aborted || disposed || revision!==viewRevision) throw e
        state.status='正在重新连接画面…'
        notify()
        await waitForRetry(750*(attempt+1), signal)
        if(signal.aborted || disposed || revision!==viewRevision) throw e
      }
    }
  }
  async function refresh(): Promise<boolean> {
    if (disposed || !state.selected) return false
    const revision=viewRevision
    const stream = liveStream
    if(stream) {
      try {return await stream.refreshMetadata()}
      catch {
        if(disposed || revision!==viewRevision || stream !== liveStream) return false
        stopStream();schedule();notify()
      }
    }
    const pending=frameTasks.get(revision)
    if(pending) return pending
    const controller=new AbortController()
    frameControllers.set(revision,controller)
    const task=capture(state.selected,revision,state.token,controller.signal)
    frameTasks.set(revision,task)
    try { return await task }
    finally { frameTasks.delete(revision); frameControllers.delete(revision) }
  }
  async function capture(requestedWindow:string, revision:number, previousToken:string, signal:AbortSignal): Promise<boolean> {
    const started=performance.now()
    try {
      const {data} = await readFrame(requestedWindow,revision,previousToken,signal)
      if (disposed || revision!==viewRevision || liveStream) return false
      const target = canvas
      if(!await presentFrame(target,data,()=>!disposed && revision===viewRevision && !signal.aborted && !liveStream)) return false
      fitCanvas()
      captureMode=data.capture_mode
      state.token=data.token; inputToken=data.input_token; windowId=data.window_id; totalBytes+=data.image_bytes
      const now=performance.now(), transportBytes=Math.ceil(data.image_bytes*4/3)+data.patches.length*128+512
      captureCostMs=captureCostMs ? captureCostMs*.7+(now-started)*.3 : now-started
      idleIntervalMs=data.patches.length?requestedIntervalMs():Math.min(Math.max(500,requestedIntervalMs()),idleIntervalMs*1.25)
      frameSamples=[...frameSamples.filter(sample=>now-sample.at<3000),{at:now,bytes:transportBytes}].slice(-64)
      if(state.autoUpdate) nextAutomaticAt=Math.max(started,nextAutomaticAt)+transportBytes/imageBudget*1000
      state.status=`${data.capture_mode==='adb'?'模拟器独立画面 · 只读':data.capture_mode==='screen'?'屏幕兼容采集':'窗口采集'} · ${data.patches.length ? '画面已更新' : '画面无变化'} · ${new Date().toLocaleTimeString()} · 累计图像 ${(totalBytes/1024).toFixed(0)} KB`
      state.error=''; return true
    } catch(e) { if(!disposed && revision===viewRevision) { state.error=failure(e); if(!temporaryConnectionFailure(e)) state.autoUpdate=false }; return false }
    finally { if (revision === viewRevision) notify() }
  }
  function schedule() {
    clearTimeout(timer)
    const revision=++observationRevision
    if(disposed || !state.selected || document.hidden || !state.autoUpdate || state.streamActive) return
    const tick=async()=>{
      if(disposed || revision!==observationRevision || document.hidden) return
      const started=performance.now()
      if(!busy() && !drainingWindows.has(state.selected) && !gesture) await refresh()
      if(disposed || revision!==observationRevision || !state.autoUpdate || document.hidden) return
      const delay=Math.max(25,Math.max(requestedIntervalMs(),idleIntervalMs,captureCostMs*1.1)-(performance.now()-started),nextAutomaticAt-performance.now())
      timer=setTimeout(tick,delay)
    }
    timer=setTimeout(tick,Math.max(requestedIntervalMs(),nextAutomaticAt-performance.now()))
  }
  function visibilityChanged() { state.pageHidden=document.hidden; if(document.hidden) stopStream();else startStream();schedule();notify() }
  function feedback(revision:number) {
    if(disposed || revision!==viewRevision || !updateOnOperation() || state.streamActive) return
    clearTimeout(later)
    later=setTimeout(async()=>{
      if(disposed || revision!==viewRevision || !updateOnOperation()) return
      await refresh()
      if(!disposed && revision===viewRevision && updateOnOperation()) later=setTimeout(()=>{ if(revision===viewRevision && updateOnOperation()) void refresh() },2500)
    },400)
  }
  function position(event: MouseEvent) { const rect=canvas.getBoundingClientRect(); return {x:Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),y:Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))} }
  interface ClipboardResult { image?: string; text?: string }
  async function operate(payload: object, complete?: (data: ClipboardResult)=>Promise<void>) {
    if (disposed || busy() || !inputToken || current()?.read_only) return false
    const requestedWindow=state.selected, revision=viewRevision
    pendingActions.add(requestedWindow); state.error=''; notify()
    try {
      const previousWindow=windowId, previousWidth=canvas.width, previousHeight=canvas.height
      if(captureMode==='screen') await activateWindow(requestedWindow, revision)
      if(disposed || revision!==viewRevision) return false
      // Live metadata already carries a signed identity/size token. The input API
      // validates it again before and after native focus; a second HTTP round trip
      // per gesture adds latency without strengthening that authoritative fence.
      if(!liveStream && !await refresh()) return false
      if(disposed || revision!==viewRevision) return false
      if(previousWindow !== windowId || previousWidth !== canvas.width || previousHeight !== canvas.height) { state.error='窗口已变化，画面已刷新，请重新选择操作位置'; return false }
      const {data}=await api.post<ClipboardResult>('/desktop-windows/input',{window_id:requestedWindow,token:inputToken,...payload},{timeout:15000, signal:lifetime.signal})
      if(!disposed && revision===viewRevision && complete) await complete(data)
      feedback(revision); return true
    }
    catch(e) { if(revision===viewRevision) { state.error=failure(e); state.autoUpdate=false }; return false }
    finally { pendingActions.delete(requestedWindow); notify() }
  }
  type Point = {x:number;y:number}
  type Button = 'left' | 'right' | 'middle'
  let gesture: {id:number; button:Button; start:Point; points:Point[]; started:number; moved:boolean} | undefined
  let pendingClick: {point:Point; button:Button; started:number; timer:ReturnType<typeof setTimeout>} | undefined
  let wheelTimer: ReturnType<typeof setTimeout> | undefined
  let queue: {window:string; revision:number; payload:object|Promise<object>; complete?: (data:ClipboardResult)=>Promise<void>}[] = []
  let queueTimer: ReturnType<typeof setTimeout> | undefined
  const drainingWindows = new Set<string>()
  const touchPoints = new Map<number,{clientX:number;clientY:number}>()
  let pinch: {distance:number;scale:number;focus:ZoomFocus} | undefined
  let multiTouch = false
  function beginPinch() {
    const [a,b]=Array.from(touchPoints.values())
    if(!a || !b) return
    const focus=zoomFocus((a.clientX+b.clientX)/2,(a.clientY+b.clientY)/2)
    if(!focus) return
    pinch={distance:Math.max(1,Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY)),scale:state.displayScale,focus}
    multiTouch=true; gesture=undefined
    if(pendingClick) clearTimeout(pendingClick.timer)
    pendingClick=undefined
  }
  function enqueue(payload:object|Promise<object>, complete?: (data:ClipboardResult)=>Promise<void>) {
    if(payload instanceof Promise) void payload.catch(()=>undefined)
    if (disposed || !state.selected || !inputToken || current()?.read_only) return
    const tail=queue[queue.length-1], textPayload=payload as {action?:string;text?:string}, previous=tail?.payload as {action?:string;text?:string}|undefined
    if(!(payload instanceof Promise) && textPayload.action==='type' && tail?.window===state.selected && tail.revision===viewRevision && previous?.action==='type' && (previous.text!.length+textPayload.text!.length)<=4096) {
      previous.text+=textPayload.text!; return
    }
    queue.push({window:state.selected,revision:viewRevision,payload,complete}); void drainQueue()
  }
  async function drainQueue() {
    const requestedWindow=state.selected
    const revision = viewRevision
    if(drainingWindows.has(requestedWindow) || disposed) return
    if(busy()) { clearTimeout(queueTimer); queueTimer=setTimeout(()=>void drainQueue(),100); return }
    drainingWindows.add(requestedWindow)
    try {
      while(queue.length && !disposed && revision === viewRevision) {
        const operation=queue.shift()!
        if(operation.window!==state.selected || operation.revision!==viewRevision) continue
        const payload=await operation.payload
        if(disposed || operation.window!==state.selected || operation.revision!==viewRevision) continue
        if(!await operate(payload,operation.complete)) { queue=queue.filter(item=>item.revision!==revision); break }
      }
    } catch(e) { if(revision===viewRevision) { state.error=failure(e); notify() }; queue=queue.filter(item=>item.revision!==revision)
    } finally { drainingWindows.delete(requestedWindow); if(queue.length && !disposed) void drainQueue() }
  }
  let wheelPending: {point:Point; delta:number; axis:'vertical'|'horizontal'} | undefined
  function clearGestures() {
    clearTimeout(typingTimer); typedText=''; composing=false; compositionRevision=-1
    typingInput.value=''
    if(pendingClick) clearTimeout(pendingClick.timer)
    pendingClick=undefined; gesture=undefined; wheelPending=undefined; queue=[]; clearTimeout(queueTimer); clearTimeout(wheelTimer)
    touchPoints.clear(); pinch=undefined; multiTouch=false; pendingZoom=undefined
  }
  function pointerDown(event:PointerEvent) {
    flushTyping()
    if(!current()?.read_only) {
      const rect=stage.getBoundingClientRect()
      typingInput.style.left=`${event.clientX-rect.left}px`; typingInput.style.top=`${event.clientY-rect.top}px`
      typingInput.focus({preventScroll:true})
    }
    if(event.pointerType==='touch') {
      touchPoints.set(event.pointerId,{clientX:event.clientX,clientY:event.clientY})
      canvas.setPointerCapture(event.pointerId)
      if(touchPoints.size>=2) { event.preventDefault(); beginPinch(); return }
      if(multiTouch) return
    }
    if(!inputToken || current()?.read_only || event.button>2) return
    event.preventDefault()
    const button:Button=event.button===2?'right':event.button===1?'middle':'left'
    const point=position(event)
    gesture={id:event.pointerId,button,start:point,points:[point],started:performance.now(),moved:false}
    canvas.setPointerCapture(event.pointerId)
  }
  function pointerMove(event:PointerEvent) {
    if(touchPoints.has(event.pointerId)) {
      touchPoints.set(event.pointerId,{clientX:event.clientX,clientY:event.clientY})
      if(multiTouch) {
        const [a,b]=Array.from(touchPoints.values())
        if(pinch && a && b) {
          event.preventDefault()
          void changeZoom(pinch.scale*Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY)/pinch.distance,
            {...pinch.focus,clientX:(a.clientX+b.clientX)/2,clientY:(a.clientY+b.clientY)/2})
        }
        return
      }
    }
    if(!gesture || gesture.id!==event.pointerId) return
    const point=position(event), rect=canvas.getBoundingClientRect()
    if(Math.hypot((point.x-gesture.start.x)*rect.width,(point.y-gesture.start.y)*rect.height)>=4) gesture.moved=true
    if(gesture.points.length<95) gesture.points.push(point)
    else gesture.points[94]=point
  }
  function pointerUp(event:PointerEvent) {
    if(touchPoints.has(event.pointerId)) {
      touchPoints.delete(event.pointerId)
      if(multiTouch) {
        if(touchPoints.size<2) pinch=undefined
        if(!touchPoints.size) multiTouch=false
        if(canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId)
        return
      }
    }
    if(!gesture || gesture.id!==event.pointerId) return
    const currentGesture=gesture; pointerMove(event); gesture=undefined
    if(canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId)
    const point=position(event)
    if(currentGesture.moved) {
      if(pendingClick) { clearTimeout(pendingClick.timer); pendingClick=undefined }
      enqueue({action:'drag',button:currentGesture.button,path:[...currentGesture.points,point],duration_ms:Math.min(2000,Math.round(performance.now()-currentGesture.started))})
      return
    }
    if(currentGesture.button!=='left') {
      enqueue({action:'click',button:currentGesture.button,...point}); return
    }
    const rect=canvas.getBoundingClientRect()
    if(pendingClick && performance.now()-pendingClick.started<500 && Math.hypot((point.x-pendingClick.point.x)*rect.width,(point.y-pendingClick.point.y)*rect.height)<6) {
      clearTimeout(pendingClick.timer); pendingClick=undefined
      enqueue({action:'double_click',button:'left',...point}); return
    }
    if(pendingClick) { clearTimeout(pendingClick.timer); const prior=pendingClick; pendingClick=undefined; enqueue({action:'click',button:prior.button,...prior.point}) }
    pendingClick={point,button:'left',started:performance.now(),timer:setTimeout(()=>{
      const click=pendingClick; pendingClick=undefined
      if(click) enqueue({action:'click',button:click.button,...click.point})
    },500)}
  }
  function cancelPointer(event:PointerEvent) {
    gesture=undefined; touchPoints.delete(event.pointerId)
    if(touchPoints.size<2) pinch=undefined
    if(!touchPoints.size) multiTouch=false
  }
  function scroll(event:WheelEvent) {
    event.preventDefault()
    if(event.ctrlKey || event.metaKey) {
      const delta=event.deltaY*(event.deltaMode===1?40:event.deltaMode===2?360:1)
      void changeZoom(state.displayScale*Math.exp(-delta*.002),zoomFocus(event.clientX,event.clientY))
      return
    }
    if(current()?.read_only) return
    const horizontal=Math.abs(event.deltaX)>Math.abs(event.deltaY)
    const axis=horizontal?'horizontal':'vertical'
    const factor=event.deltaMode===1?40:event.deltaMode===2?360:1
    const delta=Math.round((horizontal?event.deltaX:-event.deltaY)*factor)
    if(!delta) return
    wheelPending={point:position(event),axis,delta:Math.max(-1200,Math.min(1200,(wheelPending?.axis===axis?wheelPending.delta:0)+delta))}
    clearTimeout(wheelTimer)
    wheelTimer=setTimeout(flushWheel,100)
  }
  function flushWheel() {
    if(disposed || !wheelPending) return
    if(busy()) { wheelTimer=setTimeout(flushWheel,100); return }
    const wheel=wheelPending; wheelPending=undefined
    enqueue({action:'scroll',...wheel.point,delta:wheel.delta,axis:wheel.axis})
  }
  function flushClick() {
    if(!pendingClick) return
    clearTimeout(pendingClick.timer)
    const click=pendingClick; pendingClick=undefined
    enqueue({action:'click',button:click.button,...click.point})
  }
  function pasteClipboard(event: ClipboardEvent) {
    if(!inputToken || current()?.read_only) return
    event.preventDefault()
    flushClick()
    flushTyping()
    const file=Array.from(event.clipboardData?.files || []).find(file=>file.type.startsWith('image/'))
    if(file) enqueue(imageDataUrl(file).then(image=>({action:'paste',image})))
    else {
      const text=event.clipboardData?.getData('text/plain') || ''
      if(text) enqueue({action:'paste',text})
      else { state.error='剪贴板中没有可粘贴的文字或图片'; notify() }
    }
  }
  function keyboard(event:KeyboardEvent) {
    if(!inputToken || current()?.read_only) return
    if(event.isComposing || composing || event.keyCode===229) return
    const modifier=event.ctrlKey || event.metaKey, key=event.key.toLowerCase()
    // Leave Ctrl+V to the browser: its paste event includes the LOCAL clipboard.
    if(modifier && key==='v') return
    if(modifier && key==='c') {
      event.preventDefault(); flushClick(); flushTyping()
      const revision = viewRevision
      enqueue({action:'copy'},async data=>{
        if(data.image) await copyPng(fetch(data.image, { signal: lifetime.signal }).then(response => {
          if (disposed || revision !== viewRevision) throw new DOMException('Window changed', 'AbortError')
          return response.blob()
        }))
        else if(data.text!==undefined) await navigator.clipboard.writeText(data.text)
        if (!disposed && revision === viewRevision) state.status='已复制'
      })
      return
    }
    const keys:Record<string,string>={enter:modifier?'ctrl_enter':'enter',tab:'tab',escape:'escape',backspace:'backspace',delete:'delete',arrowleft:'left',arrowright:'right',arrowup:'up',arrowdown:'down'}
    const remoteKey=modifier && key==='a'?'select_all':keys[key]
    if(remoteKey || (modifier && key==='z')) {
      event.preventDefault(); flushClick(); flushTyping()
      enqueue(modifier && key==='z'?{action:'undo'}:{action:'key',key:remoteKey})
    } else if(!modifier && !event.altKey && Array.from(event.key).length===1 && event.target!==typingInput) {
      event.preventDefault(); typeText(event.key)
    }
  }
  function isRemoteClipboardTarget(event:Event) {
    const root=workspace, target=event.target
    if(event.defaultPrevented || !root.getClientRects().length || !state.selected || !(target instanceof Element)) return false
    // The browser dispatches paste to BODY after clicking non-editable stage
    // background. Local inputs/dialogs must keep their own clipboard behavior.
    if(target!==typingInput && target.closest('input,textarea,select,button,a,[contenteditable="true"],[role="dialog"],[role="menu"]')) return false
    return root.contains(target) || target===document.body || target===document.documentElement
  }
  function pagePaste(event:ClipboardEvent) {
    if(isRemoteClipboardTarget(event)) pasteClipboard(event)
  }
  function pageKeyboard(event:KeyboardEvent) {
    if(isRemoteClipboardTarget(event)) keyboard(event)
  }

  function iconFailed(id: string) {
    state.failedIcons = new Set([...state.failedIcons, id])
    notify()
  }

  const { signal } = lifetime
  document.addEventListener('paste', pagePaste, { signal })
  document.addEventListener('keydown', pageKeyboard, { signal })
  document.addEventListener('visibilitychange', visibilityChanged, { signal })
  typingInput.addEventListener('input', typingChanged, { signal })
  typingInput.addEventListener('beforeinput', typingBeforeInput, { signal })
  typingInput.addEventListener('compositionstart', compositionStarted, { signal })
  typingInput.addEventListener('compositionend', compositionFinished, { signal })
  canvas.addEventListener('pointerdown', pointerDown, { signal })
  canvas.addEventListener('pointermove', pointerMove, { signal })
  canvas.addEventListener('pointerup', pointerUp, { signal })
  canvas.addEventListener('pointercancel', cancelPointer, { signal })
  canvas.addEventListener('lostpointercapture', cancelPointer, { signal })
  canvas.addEventListener('contextmenu', event => event.preventDefault(), { signal })
  canvas.addEventListener('wheel', scroll, { passive: false, signal })
  const stageObserver = new ResizeObserver(() => {
    cancelAnimationFrame(stageFrame)
    stageFrame = requestAnimationFrame(() => { fitCanvas(); notify() })
  })
  stageObserver.observe(stage)

  async function initialize() {
    // Brief signaling interruptions should not hide live transport for this visit.
    for (let attempt = 0; attempt < 3 && !disposed; attempt++) {
      try {
        const { data } = await api.get<{ available: boolean }>('/desktop-windows/stream/status', { signal })
        state.streamAvailable = data.available
        break
      } catch {
        if (attempt < 2) await waitForRetry(750 * (attempt + 1), signal)
      }
    }
    if (disposed) return
    await loadWindows()
    if (!state.windows.length && state.error && !disposed) {
      await waitForRetry(1000, signal)
      await loadWindows()
    }
    schedule()
  }
  void initialize()

  return {
    loadWindows, selectWindow, closeWindowTab, moveWindowTab, iconFailed,
    refresh, screenshot, setStreamEnabled, setAutoUpdate, normalizeRate, setRateValue, setRateUnit,
    stepZoom, changeZoom, applyZoomFocus,
    dispose() {
      disposed = true
      viewRevision++
      observationRevision++
      lifetime.abort()
      stopStream()
      stageObserver.disconnect()
      cancelAnimationFrame(stageFrame)
      for (const controller of frameControllers.values()) controller.abort()
      clearGestures()
      clearTimeout(timer)
      clearTimeout(later)
    },
  }
}
