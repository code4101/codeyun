import assert from 'node:assert/strict'
import { test } from 'node:test'
import { transcriptParagraphs } from '../src/standard/tools/video-study/transcriptParagraphs.ts'
test('paragraph ranges preserve every sentence and timestamp exactly once', () => {
 const s = Array.from({length:80}, (_,i)=>({start:i*2,end:i*2+1.8,text:i%12===0?'接下来我们换一个话题来讲':'这是一条需要保留映射的字幕内容'}))
 const p=transcriptParagraphs(s)
 assert.ok(p.length < s.length/3)
 assert.deepEqual(p.flatMap(x=>s.slice(x.first,x.last+1)),s)
 for(const x of p){assert.equal(x.start,s[x.first]!.start);assert.equal(x.end,s[x.last]!.end)}
 assert.deepEqual(transcriptParagraphs([]),[])
})
test('strong transitions beat arbitrary length boundaries', () => {
 const s=Array.from({length:20},(_,i)=>({start:i*2,end:i*2+1.9,text:i===9?'另一方面这里开始讨论新的主题':'这一句话包含了相关的说明内容'}))
 assert.equal(transcriptParagraphs(s)[0]!.last,8)
})
