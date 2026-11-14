import api from '@/api'
import { matchStreamLayout, type StreamLayout } from './windowStreamLayout'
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

  constructor(private canvas:HTMLCanvasElement, private onMetadata:(data:StreamMetadata)=>void,
    private onStats:(text:string)=>void, private onFailure:(message:string)=>void) {}

  async start(windowId:string) {
    try {
      const {data}=await api.post<Session>('/desktop-windows/stream',{window_id:windowId},{timeout:20000})
      this.session=data.session_id
      if(this.stopped) { void api.delete(`/desktop-windows/stream/${this.session}`).catch(()=>{}); return }
      this.metadata=data.metadata
      const pc=this.pc=new RTCPeerConnection({iceServers:data.ice_servers,iceTransportPolicy:'relay'})
      this.video.muted=true; this.video.autoplay=true; this.video.playsInline=true
      pc.ontrack=event=>{
        this.video.srcObject=new MediaStream([event.track])
        void this.video.play().catch(()=>this.fail('浏览器无法播放实时画面'))
      }
      pc.onicecandidate=event=>{
        if(event.candidate && !this.stopped) void api.post(`/desktop-windows/stream/${this.session}`,
          {action:'candidate',data:event.candidate.toJSON()}).catch(()=>this.fail('实时连接中断'))
      }
      pc.onconnectionstatechange=()=>{if(pc.connectionState==='failed') this.fail('实时连接失败')}
      await pc.setRemoteDescription(data.offer)
      if(this.stopped) return
      await pc.setLocalDescription(await pc.createAnswer())
      if(this.stopped) return
      await api.post(`/desktop-windows/stream/${this.session}`,{action:'answer',data:pc.localDescription?.toJSON()})
      if(this.stopped) return
      this.draw()
      void this.poll()
    } catch { if(!this.stopped) this.fail('实时画面未能连接') }
  }

  async refreshMetadata():Promise<boolean> {
    if(!this.session || this.stopped) return false
    const {data}=await api.get<{metadata:StreamMetadata;candidates:RTCIceCandidateInit[]}>(`/desktop-windows/stream/${this.session}`)
    if(this.stopped) return false
    for(const candidate of data.candidates) {
      const key=JSON.stringify(candidate)
      if(!this.seenCandidates.has(key)) { await this.pc?.addIceCandidate(candidate); this.seenCandidates.add(key) }
    }
    this.metadata=data.metadata
    const crop=matchStreamLayout(data.metadata.layouts,this.video.videoWidth,this.video.videoHeight)
    if(this.firstFrame && crop && this.canvas.width===crop.width && this.canvas.height===crop.height) {
      this.presentedMetadata=data.metadata;this.onMetadata(data.metadata);return true
    }
    return false
  }

  private async poll() {
    try {
      await this.refreshMetadata()
      if(this.stopped) return
      if(!this.firstFrame && performance.now()-this.opened>18000) {this.fail('实时画面连接超时'); return}
      if(this.pc && this.firstFrame) {
        const stats=await this.pc.getStats()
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
    if(!this.stopped) this.pollTimer=setTimeout(()=>void this.poll(),1000)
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
        this.firstFrame=true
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
    this.video.cancelVideoFrameCallback(this.frameHandle)
    this.pc?.close();this.video.pause();this.video.srcObject=null
    if(this.session) void api.delete(`/desktop-windows/stream/${this.session}`).catch(()=>{})
  }
}
