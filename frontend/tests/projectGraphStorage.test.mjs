import assert from 'node:assert/strict'
import test from 'node:test'
import { build } from 'esbuild'
import { fileURLToPath } from 'node:url'

const user = { user: { id: 1, username: 'one' }, token: '' }
const token = (sub, scope = 'user-session') => `header.${Buffer.from(JSON.stringify({sub, scope})).toString('base64url')}.sig`
user.token = token('1')
let generation = 0
const account = { getSnapshot: () => user, getGeneration: () => generation, refreshAccessToken: async () => false }
const compiled = await build({ entryPoints:[fileURLToPath(new URL('../src/plugins/modules/project-graph/storage.ts', import.meta.url))],
  bundle:true,write:false,format:'esm',platform:'node' })
const {createGraphLibrary: createLibrary} = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const createGraphLibrary = options => createLibrary(account, options)

test('save sends the editor baseline and adopts canonical merged archive bytes', async()=>{
  const library=createGraphLibrary()
  let payload
  globalThis.fetch=async(_url,options)=>{
    payload=JSON.parse(options.body)
    return {ok:true,status:200,json:async()=>({id:7,title:'merged',revision:5,merged:true,content:'CQgH'})}
  }
  const result=await library.storage.write('7','merged',new Uint8Array([4,5,6]),3,new Uint8Array([1,2,3]))
  assert.equal(payload.baseContent,'AQID')
  assert.equal(payload.expectedRevision,3)
  assert.equal(result.merged,true)
  assert.deepEqual(result.bytes,new Uint8Array([9,8,7]))
})

test('server adapter preserves numeric IDs and isolates pending requests across account switches', async()=>{
  const library = createGraphLibrary()
  let calls=0, lastBody
  globalThis.fetch=async(url,options)=>{
    calls++;lastBody=JSON.parse(options.body??'null')
    return {ok:true,status:200,json:async()=>({id:108500,title:'test',revision:2,parentId:0,updatedAt:1})}
  }
  const bytes=new Uint8Array([1,2,255])
  const result=await library.storage.write('108500','test',bytes,1)
  assert.equal(result.id,'108500')
  assert.deepEqual(result.bytes,bytes)
  assert.equal(lastBody.expectedRevision,1)
  assert.equal(lastBody.content,'AQL/')
  user.user.username='renamed'
  await library.storage.write('108500','test',bytes,2)
  assert.equal(calls,2, 'username changes must preserve library access')
  for (const invalid of [token('one'), token('1', 'device'), token(1), 'invalid', '']) {
    user.token=invalid
    await assert.rejects(library.create('bad'),/用户已切换/)
  }
  user.token=token('2') // login installs token before loading the new profile
  await assert.rejects(library.create('bad'),/用户已切换/)
  assert.equal(calls,2)
  user.token=token('1')
  let finish
  globalThis.fetch=()=>new Promise(resolve=>{finish=resolve})
  const pending=library.list()
  user.user={id:2,username:'two'};user.token=token('2')
  finish({ok:true,status:200,json:async()=>({entries:[]})})
  await assert.rejects(pending,/用户已切换/)
})

test('ending the account session invalidates its graph library even if the same user signs back in', async()=>{
  user.user={id:1,username:'one'};user.token=token('1')
  const library=createGraphLibrary()
  let finish
  globalThis.fetch=async()=>({ok:true,status:200,headers:new Headers(),arrayBuffer:()=>new Promise(resolve=>{finish=resolve})})
  const download=library.portable('7')
  await Promise.resolve()
  await Promise.resolve()
  generation++
  finish(new Uint8Array([1,2]).buffer)
  await assert.rejects(download,/用户已切换/)
  await assert.rejects(library.create('expired session'),/用户已切换/)
})

test('transient gateway reads recover, while writes are never replayed', async()=>{
  user.user={id:1,username:'one'};user.token=token('1')
  const library=createGraphLibrary()
  let calls=0
  globalThis.fetch=async()=> ++calls===1
    ? {ok:false,status:502,json:async()=>{throw new SyntaxError('HTML gateway response')}}
    : {ok:true,status:200,json:async()=>({id:108500,title:'recovered',revision:2,content:''})}
  assert.equal((await library.storage.read('108500')).title,'recovered')
  assert.equal(calls,2)
  calls=0
  globalThis.fetch=async()=>{calls++;return {ok:false,status:502,json:async()=>{throw new SyntaxError('HTML gateway response')}}}
  await assert.rejects(library.storage.write('108500','test',new Uint8Array([1]),2),/502/)
  assert.equal(calls,1)
})

test('network drops and stalls on reads are bounded and recoverable; writes never replay', async()=>{
  user.user={id:1,username:'one'};user.token=token('1')
  const ok={ok:true,status:200,json:async()=>({id:7,title:'again',revision:3,content:''})}
  let calls=0
  globalThis.fetch=async()=>{ if(++calls===1) throw new TypeError('Failed to fetch'); return ok }
  assert.equal((await createGraphLibrary().storage.read('7')).title,'again')
  assert.equal(calls,2)
  // Persistent disconnect: bounded attempts, then an actionable error.
  calls=0
  globalThis.fetch=async()=>{calls++;throw new TypeError('Failed to fetch')}
  await assert.rejects(createGraphLibrary().storage.read('7'),/网络连接失败/)
  assert.equal(calls,4)
  // A stalled connection is aborted per attempt instead of hanging forever.
  calls=0
  globalThis.fetch=(_url,{signal})=>{calls++;return new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(new DOMException('aborted','AbortError'))))}
  await assert.rejects(createGraphLibrary({readTimeoutMs:20}).storage.read('7'),/读取超时/)
  assert.equal(calls,4)
  // A body that stalls after headers is also covered by the attempt deadline.
  calls=0
  globalThis.fetch=(_url,{signal})=>{calls++;return Promise.resolve({ok:true,status:200,json:()=>new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(new SyntaxError('cut'))))})}
  await assert.rejects(createGraphLibrary({readTimeoutMs:20}).storage.read('7'),/读取超时/)
  // Writes are neither timed out nor replayed; the outcome is reported as unknown.
  calls=0
  let writeSignal='unset'
  globalThis.fetch=async(_url,{signal})=>{calls++;writeSignal=signal;throw new TypeError('Failed to fetch')}
  await assert.rejects(createGraphLibrary().storage.write('7','t',new Uint8Array([1]),3),/结果未知/)
  assert.equal(calls,1);assert.equal(writeSignal,undefined)
  // An account switch during backoff stops the retry rather than loading for the new user.
  const library=createGraphLibrary();calls=0
  globalThis.fetch=async()=>{calls++;user.user={id:2,username:'two'};user.token=token('2');throw new TypeError('Failed to fetch')}
  await assert.rejects(library.storage.read('7'),/用户已切换/)
  assert.equal(calls,1)
  user.user={id:1,username:'one'};user.token=token('1')
})

test('an early read (started before the file list) is consumed once by the editor read', async()=>{
  let calls=0
  globalThis.fetch=async()=>{calls++;return {ok:true,status:200,json:async()=>({id:7,title:'early',revision:3,content:'AQID'})}}
  const library=createGraphLibrary()
  library.prefetch('7'); library.prefetch('7')
  assert.equal(calls,1)
  assert.equal((await library.storage.read('7')).title,'early')
  assert.equal(calls,1,'the editor reuses the early read')
  await library.storage.read('7')
  assert.equal(calls,2,'later reads go to the server again')
  // Without IndexedDB (node) the cache simply misses; the server read stays authoritative.
  assert.equal(await library.storage.cached('7'),undefined)
})
