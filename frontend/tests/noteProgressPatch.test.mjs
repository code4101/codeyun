import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { build } from 'esbuild';
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const out = await build({ entryPoints: [path.join(frontend,'src/features/notes/noteAutoSave.ts')], bundle:true, write:false, format:'esm', platform:'node' });
const { buildEditableNotePatch, buildEditableNoteExpectedFields } = await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString('base64')}`);
const baseline = { id:'1', title:'test', content:'', weight:1, start_at:0, note_categories:[], primary_category:null,
  note_form:'note', lifecycle_stage:'done', color:null, private_level:0, custom_fields:[['__completion_progress_expr','string','41/83']] };

test('clearing progress explicitly requests deletion and keeps the original concurrency guard',()=>{
  const patch=buildEditableNotePatch({...baseline,custom_fields:[]},baseline);
  assert.deepEqual(patch,{custom_fields:[],completion_progress_expr:null});
  assert.deepEqual(buildEditableNoteExpectedFields(patch,baseline),{custom_fields:baseline.custom_fields});
});
test('changing progress sends the expression while unrelated metadata preserves it',()=>{
  const changed=buildEditableNotePatch({...baseline,custom_fields:[['__completion_progress_expr','string','1/2']]},baseline);
  assert.equal(changed.completion_progress_expr,'1/2');
  const unrelated=buildEditableNotePatch({...baseline,custom_fields:[...baseline.custom_fields,['url','string','example']]},baseline);
  assert.equal('completion_progress_expr' in unrelated,false);
});
