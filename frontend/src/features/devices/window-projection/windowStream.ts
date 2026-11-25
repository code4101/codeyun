import { matchStreamLayout, type StreamLayout } from './windowStreamLayout.ts'
export interface StreamTransport {
  get<T=any>(url:string,config?:any):Promise<{data:T}>
  post<T=any>(url:string,data?:any,config?:any):Promise<{data:T}>
  delete(url:string):Promise<unknown>
}
export interface StreamMetadata { window_id:string; width:number; height:number; input_token:string; layouts:StreamLayout[] }
interface Session { session_id:string; offer:RTCSessionDescriptionInit; ice_servers:RTCIceServer[]; metadata:StreamMetadata }

/** Video stays on WebRTC/TURN; only bounded owner-authenticated signalling uses HTTP. */
export class WindowStream {
  private pc?:RTCPeerConnection
  private video=document.createElement('video')
  private session=''
  private stopped=false
  private pollTimer?:ReturnType<typeof setTimeout>
  private frameHandle=0
  private metadata?:StreamMetadata
  private presentedMetadata?:StreamMetadata
  private firstFrame=false
  private seenCandidates=new Set<string>()
  private previous?:{at:number; bytes:number; frames:number}
  private opened=performance.now()
  private mismatchSince=0
  private connectTimer?:ReturnType<typeof setTimeout>
  private answerAccepted=false
  private localCandidates:RTCIceCandidateInit[]=[]

  private canvas:HTMLCanvasElement
  private onMetadata:(data:StreamMetadata)=>void
  private onStats:(text:string)=>void
  private onFailure:(message:string)=>void
  private api:StreamTransport

  constructor(canvas:HTMLCanvasElement, onMetadata:(data:StreamMetadata)=>void,
    onStats:(text:string)=>void, onFailure:(message:string)=>void, api:StreamTransport) {
    this.canvas=canvas;this.onMetadata=onMetadata;this.onStats=onStats;this.onFailure=onFailure;this.api=api
  }

  async start(windowId:string) {
    this.connectTimer=setTimeout(()=>this.fail('实时画面连接超时'),18000)
    try {
      const {data}=await this.api.post<Session>('/desktop-windows/stream',{window_id:windowId},{timeout:20000})
      this.session=data.session_id
      if(this.stopped) { void this.api.delete(`/desktop-windows/stream/${this.session}`).catch(()=>{}); return }
      this.metadata=data.metadata
      const pc=this.pc=new RTCPeerConnection({iceServers:data.ice_servers,iceTransportPolicy:'relay'})
      this.video.muted=true; this.video.autoplay=true; this.video.playsInline=true
      pc.ontrack=event=>{
        this.video.srcObject=new MediaStream([event.track])
        void this.video.play().catch(()=>this.fail('浏览器无法播放实时画面'))
      }
      pc.onicecandidate=event=>{
        if(event.candidate && !this.stopped) {
          const candidate=event.candidate.toJSON()
          if(this.answerAccepted) this.sendCandidate(candidate)
          else this.localCandidates.push(candidate)
        }
      }
      pc.onconnectionstatechange=()=>{
        if(pc.connectionState==='failed') this.fail('实时连接失败')
        else if(pc.connectionState==='connected' && !this.firstFrame) this.onStats('已连接，正在接收首帧…')
      }
      await pc.setRemoteDescription(data.offer)
      if(this.stopped) return
      // Remote-description application is sufficient to accept remote ICE.
      // Gather both ends concurrently with the answer POST, rather than serially.
      this.onStats('正在建立公网连接…')
      this.draw()
      void this.poll()
      await pc.setLocalDescription(await pc.createAnswer())
      if(this.stopped) return
      await this.api.post(`/desktop-windows/stream/${this.session}`,{action:'answer',data:pc.localDescription?.toJSON()})
      if(this.stopped) return
      this.answerAccepted=true
      for(const candidate of this.localCandidates.splice(0)) this.sendCandidate(candidate)
    } catch { if(!this.stopped) this.fail('实时画面未能连接') }
  }

  private sendCandidate(candidate:RTCIceCandidateInit) {
    if(!this.stopped) void this.api.post(`/desktop-windows/stream/${this.session}`,
      {action:'candidate',data:candidate}).catch(()=>this.fail('实时连接中断'))
  }

  async refreshMetadata(startup=false):Promise<boolean> {
    if(!this.session || this.stopped) return false
    const {data}=await this.api.get<{metadata?:StreamMetadata;candidates:RTCIceCandidateInit[]}>(`/desktop-windows/stream/${this.session}`,
      startup?{params:{wait_ms:750,include_metadata:false}}:undefined)
    if(this.stopped) return false
    for(const candidate of data.candidates) {
      const key=JSON.stringify(candidate)
      if(!this.seenCandidates.has(key)) { await this.pc?.addIceCandidate(candidate); this.seenCandidates.add(key) }
    }
    if(!data.metadata) return this.firstFrame
    this.metadata=data.metadata
    const crop=matchStreamLayout(data.metadata.layouts,this.video.videoWidth,this.video.videoHeight)
    if(this.firstFrame && crop && this.canvas.width===crop.width && this.canvas.height===crop.height) {
      this.presentedMetadata=data.metadata;this.onMetadata(data.metadata);return true
    }
    return false
  }

  private async poll() {
    try {
      await this.refreshMetadata(!this.firstFrame)
      if(this.stopped) return
      if(!this.firstFrame && performance.now()-this.opened>18000) {this.fail('实时画面连接超时'); return}
      if(this.pc && this.firstFrame) {
        const stats=await this.pc.getStats()
        if(this.stopped) return
        let inbound:any, transport:any
        stats.forEach(row=>{if(row.type==='inbound-rtp' && row.kind==='video') inbound=row; if(row.type==='transport') transport=row})
        if(inbound) {
          const now=performance.now(), bytes=inbound.bytesReceived+(inbound.headerBytesReceived||0), frames=inbound.framesDecoded
          const pair=transport?.selectedCandidatePairId ? stats.get(transport.selectedCandidatePairId) : undefined
          if(this.previous) {
            const seconds=(now-this.previous.at)/1000
            this.onStats(`实时视频 · ${((frames-this.previous.frames)/seconds).toFixed(1)} fps · ${((bytes-this.previous.bytes)/seconds/1024).toFixed(0)} KB/s · 公网中继 ${Math.round((pair?.currentRoundTripTime||0)*1000)} ms`)
          }
          this.previous={at:now,bytes,frames}
        }
      }
    } catch { if(!this.stopped) {this.fail('实时画面已中断'); return} }
    if(!this.stopped) this.pollTimer=setTimeout(()=>void this.poll(),this.firstFrame?1000:75)
  }

  private draw=()=>{
    if(this.stopped) return
    const metadata=this.metadata, video=this.video
    if(video.readyState>=2 && metadata) {
      const crop=matchStreamLayout(metadata.layouts,video.videoWidth,video.videoHeight)
      if(crop) {
        this.mismatchSince=0
        if(this.canvas.width!==crop.width || this.canvas.height!==crop.height) {this.canvas.width=crop.width;this.canvas.height=crop.height}
        this.canvas.getContext('2d')?.drawImage(video,crop.x,crop.y,crop.source_width??crop.width,crop.source_height??crop.height,0,0,crop.width,crop.height)
        if(!this.firstFrame) {
          this.firstFrame=true
          clearTimeout(this.connectTimer)
          this.onStats('实时视频 · 已连接')
        }
        if(this.presentedMetadata!==metadata) {this.presentedMetadata=metadata;this.onMetadata(metadata)}
      } else {
        this.mismatchSince ||= performance.now()
        if(performance.now()-this.mismatchSince>2500) {this.fail('实时画面的窗口尺寸无法校验'); return}
      }
    }
    // Video callbacks avoid drawing identical frames or tying capture to page timers.
    this.frameHandle=video.requestVideoFrameCallback(this.draw)
  }

  private fail(message:string) {if(this.stopped) return;this.stop();this.onFailure(message+'，已切回截图模式')}

  stop() {
    if(this.stopped) return
    this.stopped=true
    clearTimeout(this.pollTimer)
    clearTimeout(this.connectTimer)
    this.localCandidates=[]
    this.video.cancelVideoFrameCallback(this.frameHandle)
    this.pc?.close();this.video.pause();this.video.srcObject=null
    if(this.session) void this.api.delete(`/desktop-windows/stream/${this.session}`).catch(()=>{})
  }
}
