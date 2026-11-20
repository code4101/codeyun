import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { matchStreamLayout } from './windowStreamLayout.ts'

describe('native stream coordinate mapping',()=>{
  it('removes title bar and retained stride padding before normalizing input',()=>{
    const row={frame_width:976,frame_height:674,x:4,y:30,width:960,height:640}
    assert.deepEqual(matchStreamLayout([row],976,674),row)
    assert.equal(matchStreamLayout([row],960,640),undefined)
  })
  it('refuses equal-size captures with different client origins',()=>{
    const row={frame_width:976,frame_height:674,x:4,y:30,width:960,height:640}
    assert.equal(matchStreamLayout([row,{...row,x:8}],976,674),undefined)
  })
  it('keeps native input coordinates when congestion reduces video resolution',()=>{
    const row={frame_width:976,frame_height:674,x:4,y:30,width:960,height:640}
    const crop=matchStreamLayout([row],488,337)!
    assert.deepEqual([crop.x,crop.y,crop.source_width,crop.source_height],[2,15,480,320])
    assert.deepEqual([crop.width,crop.height],[960,640])
    assert.equal(matchStreamLayout([row],480,320),undefined)
  })
})
