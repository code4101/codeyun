import assert from 'node:assert/strict'
import { test } from 'node:test'
import { seekFragments } from '../src/standard/tools/video-study/seekFragments.ts'
test('keeps full text and search marks while exposing independent real seek times', () => {
 const s={text:'量变就会变成质变',start:4,end:9,fragments:[{from:0,to:4,start:4.1,end:5},{from:4,to:8,start:6.2,end:8}]}
 const parts=seekFragments(s,s,[{text:s.text,match:true}])
 assert.deepEqual(parts.map(p=>p.start),[4.1,6.2])
 assert.equal(parts.flatMap(p=>p.chunks).map(c=>c.text).join(''),s.text)
 assert.equal(seekFragments({...s,text:'修订过的文字'},s,[{text:'修订过的文字',match:false}]).length,1)
})
