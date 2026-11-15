import assert from 'node:assert/strict'
import { test } from 'node:test'
import { WindowStream, type StreamTransport } from './windowStream.ts'

const settle=async()=>{for(let i=0;i<20;i++) await Promise.resolve()}
function fixture(t:any) {
  t.mock.timers.enable({apis:['setTimeout']})
  let video:any, peer:any, answerDone:()=>void=()=>{}
  const answer=new Promise<{data:object}>(resolve=>{answerDone=()=>resolve({data:{}})})
  const posts:any[]=[],gets:any[]=[],deleted:string[]=[],messages:string[]=[],failures:string[]=[]
  const metadata={window_id:'window',width:640,height:480,input_token:'token',layouts:[{frame_width:640,frame_height:480,x:0,y:0,width:640,height:480}]}
  const transport={
    async post(url:string,data:any){posts.push({url,data});if(url.endsWith('/stream')) return {data:{session_id:'peer',offer:{type:'offer',sdp:'test'},ice_servers:[],metadata}};if(data.action==='answer')return answer;return {data:{}}},
    async get(url:string,config:any){gets.push({url,config});return {data:{candidates:[]}}},
    async delete(url:string){deleted.push(url)},
  } as unknown as StreamTransport
  const originalDocument=globalThis.document, originalPeer=globalThis.RTCPeerConnection
  let frame:(()=>void)|undefined,draws=0
  ;(globalThis as any).document={createElement(){video={readyState:0,videoWidth:640,videoHeight:480,play:async()=>{},pause(){},requestVideoFrameCallback(callback:()=>void){frame=callback;return 1},cancelVideoFrameCallback(){frame=undefined}};return video}}
  ;(globalThis as any).RTCPeerConnection=class {
    connectionState='new';localDescription:any
    onicecandidate:any;ontrack:any;onconnectionstatechange:any
    constructor(){peer=this}
    async setRemoteDescription(){this.ontrack?.({track:{}})}
    async createAnswer(){return {type:'answer',sdp:'test'}}
    async setLocalDescription(data:any){this.localDescription={toJSON:()=>data};this.onicecandidate?.({candidate:{toJSON:()=>({candidate:'local'})}})}
    async addIceCandidate(){}
    close(){this.connectionState='closed'}
    async getStats(){return new Map()}
  }
  const originalMedia=globalThis.MediaStream
  ;(globalThis as any).MediaStream=class {}
  const canvas={width:640,height:480,getContext:()=>({drawImage(){draws++}})} as unknown as HTMLCanvasElement
  const stream=new WindowStream(canvas,()=>{},text=>messages.push(text),text=>failures.push(text),transport)
  t.after(()=>{stream.stop();globalThis.document=originalDocument;globalThis.RTCPeerConnection=originalPeer;globalThis.MediaStream=originalMedia})
  return {stream,posts,gets,deleted,messages,failures,answerDone,frame:()=>{video.readyState=2;frame?.()},draws:()=>draws,peer:()=>peer}
}

test('ICE polling overlaps answer request and local candidates wait for accepted answer',async t=>{
  const f=fixture(t),starting=f.stream.start('window')
  await settle()
  assert.equal(f.gets.length,1)
  assert.deepEqual(f.gets[0].config.params,{wait_ms:750,include_metadata:false})
  assert.equal(f.posts.filter(x=>x.data.action==='candidate').length,0)
  t.mock.timers.tick(75);await settle()
  assert.equal(f.gets.length,2)
  f.answerDone();await starting;await settle()
  assert.equal(f.posts.filter(x=>x.data.action==='candidate').length,1)
})

test('the first displayed frame ends connecting before statistics polling',async t=>{
  const f=fixture(t),starting=f.stream.start('window');await settle();f.answerDone();await starting
  f.frame()
  assert.equal(f.draws(),1)
  assert.equal(f.messages[f.messages.length-1],'实时视频 · 已连接')
  t.mock.timers.tick(18000);await settle()
  assert.equal(f.failures.length,0)
})

test('startup timeout covers a pending create and closes a late session',async t=>{
  const f=fixture(t)
  // A stalled answer must be fenced even if its HTTP Promise never settles.
  const starting=f.stream.start('window');await settle()
  t.mock.timers.tick(18000);await settle()
  assert.equal(f.failures.length,1)
  assert.equal(f.peer().connectionState,'closed')
  assert.equal(f.deleted.length,1)
  f.answerDone();await starting;await settle()
  assert.equal(f.posts.filter(x=>x.data.action==='candidate').length,0)
})
