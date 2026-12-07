import React, { useEffect, useState } from 'react'
import type { ComboResource } from '@lingnet/combosApi'
import { publicKey, sealKey } from '@lingnet/keywire'
import { groupModels } from '@lingnet/combosPresentation'
import type { ComboViewProps } from './LingnetComboMatrix'
import { LingnetComboDialog } from './LingnetComboDialog'
import { ComboScroll } from './ComboScroll'

const protocols: Record<string, string> = {
  openai_compatible: 'OpenAI 兼容', anthropic: 'Anthropic', gemini: 'Gemini', ollama: 'Ollama',
}

export function LingnetChannelEditor({ view, api, save, pending, resource, sibling, close, addKey }: ComboViewProps & {
  resource?: ComboResource; sibling?: ComboResource; close: () => void; addKey: (id: string) => void
}) {
  const [label, setLabel] = useState(resource?.label ?? '')
  const [url, setUrl] = useState(resource?.base_url ?? sibling?.base_url ?? '')
  const [kind, setKind] = useState(resource?.kind ?? sibling?.kind ?? 'openai_compatible')
  const [key, setKey] = useState('')
  const [visible, showKey] = useState(false)
  const [defaultModel, setDefaultModel] = useState(resource?.default_model ?? '')
  const [modelText, setModelText] = useState(resource?.models.join('\n') ?? '')
  const [query, setQuery] = useState('')
  const raw = [...new Set([...(resource?.model_catalog?.available ?? []), ...resource?.models ?? []])]
  const selections = new Set(modelText.split(/[\s,，]+/).filter(Boolean))
  const groups = groupModels(raw.filter(model => model.toLowerCase().includes(query.trim().toLowerCase())), view.family_models, '', true)
  const editable = view.editable && !pending
  const stale = resource && !resource.disabled && resource.kind !== 'account'
    && Date.now() / 1000 - (resource.model_catalog?.updated_at ?? 0) >= 86400
  const initial = stale ? resource.id : undefined

  async function sync(id: string) {
    const snapshot = await save(async () => {
      const result = await api.syncChannelModels(id)
      return result.warning || (result.saved ? `模型清单已更新：${result.before} → ${result.after} 个` : `没有变化，共 ${result.after ?? result.before} 个`)
    })
    const fresh = snapshot?.resources.find(item => item.id === id)
    if (fresh) setModelText(fresh.models.join('\n'))
  }

  useEffect(() => {
    if (initial && view.editable) void sync(initial)
    // Opening a stale catalog refreshes it once. An explicit refresh is available in the form.
  }, [])

  async function submit() {
    if (!editable) return
    const result = await save(async current => {
      if (!current.editable) return
      const key_box = key ? await sealKey(await api.openKeywire(await publicKey()), key) : undefined
      const models = [...selections]
      const fields = { label: label.trim(), models, key_box }
      await api.saveChannel(resource?.id ?? '', sibling ? { ...fields, sibling: sibling.id } : {
        ...fields, base_url: url.trim(), kind,
        default_model: models.includes(defaultModel.trim()) ? defaultModel.trim() : models[0] ?? '',
      })
      return '已保存到资源宿主'
    })
    if (result) close()
  }

  async function remove(id: string) {
    if (!window.confirm(`删除供应 ${label}？各设备都会失去它。`)) return
    const result = await save(async current => { if (current.editable) await api.deleteChannel(id) })
    if (result) close()
  }

  return <LingnetComboDialog title={resource?.supplier_label ?? resource?.label ?? (sibling ? `${sibling.supplier_group_label ?? sibling.provider_label} 新 Key` : '新供应')} close={close}>
    <form className="combo-channel-form" onSubmit={event => { event.preventDefault(); void submit() }}>
      <fieldset disabled={!editable}>
        <label>{sibling ? 'Key 名' : '名称'}<input value={label} required onChange={event => setLabel(event.currentTarget.value)} /></label>
        {!sibling && <>
          <label>地址<input value={url} placeholder="https://…/v1" onChange={event => setUrl(event.currentTarget.value)} /></label>
          <label>协议<select value={kind} onChange={event => setKind(event.currentTarget.value)}>
            {!protocols[kind] && <option value={kind}>{kind}</option>}
            {Object.entries(protocols).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select></label>
        </>}
        <div className="combo-form-key"><label>Key<input value={key} type={visible ? 'text' : 'password'} autoComplete="new-password"
          placeholder={resource ? '不填即不改' : 'sk-…'} onChange={event => setKey(event.currentTarget.value)} /></label>
          <button type="button" aria-pressed={visible} onClick={() => showKey(!visible)}>{visible ? '隐藏 Key' : '显示 Key'}</button></div>
        <div className="combo-option"><span>模型</span>{resource && !resource.disabled && <button type="button" onClick={() => void sync(resource.id)}>刷新</button>}</div>
        {raw.length ? <>
          <p className="combo-label">已选 {selections.size} / {raw.length}</p>
          <input type="search" aria-label="搜索模型" value={query} onChange={event => setQuery(event.currentTarget.value)} />
          <ComboScroll className="combo-channel-models">{groups.map(group => <section key={group.family}>
            <strong>{group.family}</strong><div className="combo-catalog">{group.items.map(model => <label key={model} title={model}>
              <input type="checkbox" checked={selections.has(model)} onChange={event => {
                if (event.currentTarget.checked) selections.add(model)
                else selections.delete(model)
                setModelText([...selections].join('\n'))
              }} />{model}</label>)}</div>
          </section>)}</ComboScroll>
        </> : <textarea aria-label="模型" rows={3} value={modelText} placeholder="一行一个；留空保存后自动发现型号"
          onChange={event => setModelText(event.currentTarget.value)} />}
        {!sibling && <label>默认模型<input value={defaultModel} onChange={event => setDefaultModel(event.currentTarget.value)} /></label>}
      </fieldset>
      <footer>
        {resource && <button type="button" className="combo-remove" disabled={!editable} onClick={() => void remove(resource.id)}>删除</button>}
        {resource && !resource.disabled && <button type="button" disabled={!editable} onClick={() => addKey(resource.id)}>加一把 Key</button>}
        <button type="button" onClick={close}>取消</button>
        <button type="submit" disabled={!editable}>{pending ? '处理中…' : '保存'}</button>
      </footer>
    </form>
  </LingnetComboDialog>
}
