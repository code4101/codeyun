import React, { useState, type CSSProperties } from 'react';
import { FormationOrderHandle, useFormationOrder, type Reorder } from './FormationOrder';
import {
  normalizeRequirement, normalizeRequirementEffectText, normalizeRequirementEffectDetail,
  type FormationRequirement, type RequirementState,
} from './formationRules';

type EditRequirement = (id: string, update: (requirement: FormationRequirement) => FormationRequirement) => void;

function RequirementEditor({ state, index, length, reorder, edit, remove }: {
  state: RequirementState;
  index: number;
  length: number;
  reorder: Reorder;
  edit: EditRequirement;
  remove: (id: string) => void;
}) {
  const { requirement, triggered, invalid, pending, progressText } = state;
  const [editingDetail, setEditingDetail] = useState(false);
  return <div className={`formation-requirement-row ${triggered ? 'is-triggered' : ''} ${invalid ? 'is-invalid' : ''}`}>
    <FormationOrderHandle index={index} length={length} reorder={reorder} />
    <input className="formation-condition-input" aria-label={`触发条件 ${index + 1}`} value={requirement.text}
      placeholder="例如：入阵1个仙品白玉棋石" aria-invalid={invalid}
      onChange={event => {
        const text = event.target.value;
        edit(requirement.id, previous => ({ ...normalizeRequirement({ ...previous, text }), text }));
      }}
      onBlur={() => edit(requirement.id, normalizeRequirement)} />
    <input className="formation-effect-input" aria-label={`词条效果 ${index + 1}`} value={requirement.effectText}
      placeholder="词条效果"
      onChange={event => {
        const effectText = event.target.value;
        edit(requirement.id, previous => ({ ...previous, effectText }));
      }}
      onBlur={() => edit(requirement.id, previous => ({ ...previous, effectText: normalizeRequirementEffectText(previous.effectText) }))} />
    <span className={`formation-progress ${pending ? 'is-pending' : ''}`}>{progressText}</span>
    <button className="formation-requirement-remove" type="button" title="删除条件" aria-label="删除条件"
      onClick={() => remove(requirement.id)}>−</button>
    <button className="formation-requirement-edit" type="button" title="编辑词条说明" aria-label="编辑词条说明"
      onClick={() => setEditingDetail(true)}>✎</button>
    {editingDetail ? <textarea className="formation-effect-details" aria-label={`词条说明 ${index + 1}`}
      autoFocus placeholder="词条说明，支持换行" rows={Math.max(1, requirement.effectDetail.split('\n').length)}
      value={requirement.effectDetail}
      onChange={event => {
        const effectDetail = event.target.value;
        edit(requirement.id, previous => ({ ...previous, effectDetail }));
      }}
      onBlur={() => {
        edit(requirement.id, previous => ({ ...previous, effectDetail: normalizeRequirementEffectDetail(previous.effectDetail) }));
        setEditingDetail(false);
      }}
      onKeyDown={event => { if (event.key === 'Escape') event.currentTarget.blur(); }} />
      : requirement.effectDetail && <p className="formation-effect-details">{requirement.effectDetail}</p>}
  </div>;
}

export function FormationRequirements({ states, edit, remove, reorder }: {
  states: RequirementState[];
  edit: EditRequirement;
  remove: (id: string) => void;
  reorder: Reorder;
}) {
  const list = useFormationOrder(states.length > 1, reorder);
  if (!states.length) return <p className="formation-rule-empty">这张卡片还没有触发条件，点「添加条件」开始配。</p>;
  const width = (values: string[], minimum: number, maximum: number, inset: number) => {
    const estimate = (text: string) => Array.from(text).reduce((total, character) => total + (/^[\x00-\x7f]$/.test(character) ? 7 : 14), inset);
    return `${Math.min(maximum, Math.max(minimum, ...values.map(estimate)))}px`;
  };
  const columns = {
    '--condition-width': width(states.map(state => state.requirement.text), 156, 380, 38),
    '--effect-width': width(states.map(state => state.requirement.effectText), 120, 252, 27),
    '--progress-width': width(states.map(state => state.progressText), 56, 148, 14),
  } as CSSProperties;
  return <div className="formation-requirement-list" ref={list} style={columns}>
    {states.map((state, index) => <RequirementEditor key={state.requirement.id}
      state={state} index={index} length={states.length} reorder={reorder} edit={edit} remove={remove} />)}
  </div>;
}
