import assert from 'node:assert/strict'
import { test } from 'node:test'
import { activeSeekFragment, seekFragments } from '../src/standard/tools/video-study/seekFragments.ts'
test('keeps full text and search marks while exposing independent real seek times', () => {
 const s={text:'量变就会变成质变',start:4,end:9,fragments:[{from:0,to:4,start:4.1,end:5},{from:4,to:8,start:6.2,end:8}]}
 const parts=seekFragments(s,s,[{text:s.text,match:true}])
 assert.deepEqual(parts.map(p=>p.start),[4.1,6.2])
 assert.equal(parts.flatMap(p=>p.chunks).map(c=>c.text).join(''),s.text)
 assert.equal(seekFragments({...s,text:'修订过的文字'},s,[{text:'修订过的文字',match:false}]).length,1)
})

test('highlights only the timed fragment, including gaps and exact boundaries', () => {
 const segment={text:'量变就会变成质变',start:4,end:9,fragments:[{from:0,to:4,start:4.1,end:5},{from:4,to:8,start:6.2,end:8}]}
 assert.equal(activeSeekFragment(segment,4.5),0)
 assert.equal(activeSeekFragment(segment,5),-1)
 assert.equal(activeSeekFragment(segment,6.2),4)
 assert.equal(activeSeekFragment(segment,8),-1)
 assert.equal(activeSeekFragment({text:'无细分',start:0,end:2},1),0)
})

test('overlapping alignment boundaries prefer the fragment that started later', () => {
 const s={text:'片段甲片段乙',start:0,end:3,fragments:[{from:0,to:3,start:.12,end:1.5},{from:3,to:6,start:1.44,end:3}]}
 assert.equal(activeSeekFragment(s,1.47),3)
})
