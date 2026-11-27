import React, { Fragment, useEffect, useId, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { useControlledSortable } from '@/utils/useControlledSortable'
import { DsPrivacyPanel } from './DsPrivacyPanel'
import type { ProviderSettingsController, ProviderSettingsView as ProviderView } from './providerSettingsController'
import './providerSettings.css'

interface Props {
  view: ProviderView
  controller: ProviderSettingsController
}

function Action({ className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" className={`provider-action ${className}`} {...props} />
}

function AddButton({ title, disabled, onClick }: { title: string; disabled?: boolean; onClick: () => void }) {
  return <Action className="provider-text section-add-button" title={title} aria-label={title}
    disabled={disabled} onClick={onClick}>+</Action>
}

function RemoveButton({ title, disabled, onClick }: { title: string; disabled?: boolean; onClick: () => void }) {
  return <Action className="provider-text row-remove-button" title={title} aria-label={title}
    disabled={disabled} onClick={event => { event.stopPropagation(); onClick() }}>−</Action>
}

function RevealButton({ visible, pending, toggle }: { visible: boolean; pending: boolean; toggle: () => void }) {
  const title = visible ? '隐藏明文' : '查看明文'
  return <Action className="provider-text saved-key-eye-button" title={title} aria-label={title}
    disabled={pending} onClick={event => { event.stopPropagation(); toggle() }}>
    <span className={`provider-eye${visible ? '' : ' is-hidden'}`} aria-hidden="true" />
  </Action>
}

function Section({ label, add, check, children }: { label: string; add?: ReactNode; check?: ReactNode; children: ReactNode }) {
  return <div className="provider-field">
    <div className="form-section-label">
      <span className="form-section-label-main">{label}{add}</span>{check}
    </div>
    <div className="provider-field-content">{children}</div>
  </div>
}

export function ProviderSettingsView({ view, controller }: Props) {
  const { isAuthenticated, currentProvider, currentProviderCanManage, currentProviderDisabled,
    currentProviderDisabledReason, currentProviderSharingLabel, canToggleCurrentProviderDisabled, savingProviderConfig } = view
  const canDelete = isAuthenticated && currentProvider?.is_custom && currentProviderCanManage
  const hasHeader = savingProviderConfig || currentProviderSharingLabel || currentProviderDisabled || canToggleCurrentProviderDisabled || canDelete
  useEffect(() => {
    if (!view.notification) return
    const timer = window.setTimeout(controller.clearNotification, 3000)
    return () => window.clearTimeout(timer)
  }, [controller, view.notification])
  return <div className="ai-provider-settings">
    <div className="workspace-grid">
      <ProviderList view={view} controller={controller} />
      <section className="editor-panel">
        <section className="panel-card">
          {hasHeader && <div className="panel-header editor-header">
            <div className="panel-header-actions">
              {savingProviderConfig && <span className="provider-tag">保存中</span>}
              {currentProviderDisabled && <span className="provider-tag danger">{currentProviderDisabledReason}</span>}
              {canToggleCurrentProviderDisabled && <Action className={`provider-text ${currentProviderDisabled ? 'provider-warning' : 'provider-neutral'}`}
                onClick={controller.toggleCurrentProviderDisabled}>{currentProviderDisabled ? '启用' : '停用'}</Action>}
              {currentProviderSharingLabel && <span className="provider-tag">{currentProviderSharingLabel}</span>}
              {canDelete && <Action className="provider-text provider-danger" onClick={controller.deleteCurrentCustomProvider}>
                删除当前来源
              </Action>}
            </div>
          </div>}
          <div className="settings-form" key={view.selectedProviderId}>
            <ConnectionSettings view={view} controller={controller} />
            {view.currentProviderHasKeySection && <KeysSection view={view} controller={controller} />}
            <ModelSettings view={view} controller={controller} />
          </div>
          {view.selectedProviderId === 'ds' && view.isAdmin && <DsPrivacyPanel signal={controller.signal} />}
          {view.status.error && <div className="status-alert" role="alert">{view.status.error}</div>}
        </section>
      </section>
    </div>
    <SettingsDialogs view={view} controller={controller} />
    {!view.dialog && !view.hiddenProvidersDialogVisible && !view.customProviderDialogVisible && <Toast notice={view.notification} />}
  </div>
}

function ProviderList({ view, controller }: Props) {
  const list = useRef<HTMLDivElement>(null)
  useControlledSortable(list, view.isAuthenticated && view.visibleProviders.length > 1, '.provider-card',
    controller.reorderProviderCard, 'model-list-ghost', '.provider-card')
  return <aside className="provider-panel">
    <section className="panel-card">
      <div ref={list} className="provider-list">
        {view.visibleProviders.map(provider => <div key={provider.id} className="provider-card">
          <button type="button" className={`provider-item${view.selectedProviderId === provider.id ? ' active' : ''}`}
            aria-pressed={view.selectedProviderId === provider.id} onClick={() => controller.handleProviderAssetChange(provider.id)}>
            <span className="provider-item-main">
              <span className="provider-item-label">{provider.label}</span>
              <span className="provider-item-model">{controller.getProviderSummaryModel(provider.id)}</span>
            </span>
            <span className="provider-item-meta"><span className={`provider-item-state ${controller.getProviderStateClass(provider.id)}`}>
              {controller.getProviderStateLabel(provider.id)}
            </span></span>
          </button>
          {view.isAuthenticated && <Action className="hover-delete-button provider-delete-button" title="删除"
            aria-label={`删除 ${provider.label}`} onClick={event => { event.stopPropagation(); void controller.deleteProviderCard(provider.id) }}>×</Action>}
        </div>)}
      </div>
      {view.isAuthenticated && <div className="provider-footer">
        <Action className="asset-add-button" onClick={controller.openCustomProviderDialog}>新增</Action>
        {!!view.hiddenProviders.length && <Action className="provider-text hidden-providers-button"
          onClick={() => controller.setDialogVisible('hiddenProvidersDialogVisible', true)}>
          已隐藏 {view.hiddenProviders.length} 个
        </Action>}
      </div>}
    </section>
  </aside>
}

function ChoiceRow({ active, disabled, name, label, choose, children }: {
  active: boolean
  disabled?: boolean
  name: string
  label: string
  choose: () => void
  children: ReactNode
}) {
  const select = () => { if (!active && !disabled) choose() }
  return <div className={`saved-key-item saved-choice-item${active ? ' active' : ''}`}
    onClick={select}>
    <input className="saved-choice-radio" type="radio" name={name} aria-label={label} checked={active}
      disabled={disabled} onClick={event => event.stopPropagation()} onChange={select} />
    {children}
  </div>
}

function DraftInput({ value, change, label, className = '', password = false, placeholder, disabled, focus, finish, cancel }: {
  value: string
  change: (value: string) => void
  label: string
  className?: string
  password?: boolean
  placeholder?: string
  disabled?: boolean
  focus?: boolean
  finish?: () => void
  cancel?: () => void
}) {
  const [shown, setShown] = useState(false)
  const escaped = useRef(false)
  return <div className={`provider-input-wrap ${className}`} onClick={event => event.stopPropagation()}
    onDoubleClick={event => event.stopPropagation()}>
    <input className="provider-input" type={password && !shown ? 'password' : 'text'} aria-label={label} value={value}
      disabled={disabled} placeholder={placeholder} autoComplete="off" autoFocus={focus} spellCheck={!password}
      onChange={event => change(event.currentTarget.value)} onBlur={() => { if (!escaped.current) finish?.() }}
      onKeyDown={event => {
        if (event.key === 'Enter' && finish && !event.nativeEvent.isComposing) {
          event.preventDefault(); event.stopPropagation(); finish()
        }
        if (event.key === 'Escape' && cancel) {
          event.preventDefault(); event.stopPropagation(); escaped.current = true; cancel()
        }
      }} />
    {(password || value) && <div className="provider-input-actions">
      {!!value && <Action className="provider-text provider-clear" title="清空" tabIndex={-1} disabled={disabled}
        onMouseDown={event => event.preventDefault()} onClick={() => change('')}>×</Action>}
      {password && <Action className="provider-text" aria-label={shown ? '隐藏输入' : '显示输入'} title={shown ? '隐藏输入' : '显示输入'}
        onMouseDown={event => event.preventDefault()} disabled={disabled} onClick={() => setShown(value => !value)}>
        <span className={`provider-eye${shown ? '' : ' is-hidden'}`} aria-hidden="true" />
      </Action>}
    </div>}
  </div>
}

function ClearSavedConfig({ view, controller }: Props) {
  return <div className="account-config-row">
    <Action className="provider-text provider-small" disabled={view.removingProviderConfig}
      onClick={controller.removeCurrentProviderConfig}>清除账号保存</Action>
  </div>
}

function ConnectionSettings({ view, controller }: Props) {
  const { isAuthenticated, currentProviderConnectionReadonly: readOnly, currentProviderConnectionFieldLabel: label } = view
  return <>
    <Section label={label}
      add={isAuthenticated && !readOnly && <AddButton title={`新增${label}`} disabled={view.savingProviderConfig}
        onClick={controller.openAddCurrentProviderBaseUrlDialog} />}
      check={<Action className="provider-text section-check-button" disabled={view.statusLoading} onClick={() => { void controller.refreshStatus() }}>
        <span aria-hidden="true">⟳</span> 检查连接
      </Action>}>
      {isAuthenticated && !readOnly ? <div className="base-url-editor">
        {!!view.currentProviderSavedBaseUrls.length && <div className="saved-key-section saved-base-url-section">
          <div className="saved-key-list" role="radiogroup" aria-label={label}>
            {view.currentProviderSavedBaseUrls.map(saved => {
              const busy = saved.id === view.savingProviderBaseUrlId || saved.id === view.deletingProviderBaseUrlId
              return <ChoiceRow key={saved.id} name={`provider-base-url-${view.selectedProviderId}`} label={saved.value}
                active={saved.is_active} disabled={busy || saved.id === view.activatingProviderBaseUrlId}
                choose={() => { void controller.activateCurrentProviderBaseUrl(saved.id) }}>
                <div className="saved-key-meta saved-base-url-meta">
                  {controller.isEditingCurrentProviderBaseUrl(saved.id)
                    ? <DraftInput className="saved-inline-edit" label={`修改${label}`} value={view.providerBaseUrlEditDraft}
                      change={value => controller.setDraft('providerBaseUrlEditDraft', value)} focus disabled={busy}
                      finish={() => { void controller.finishEditCurrentProviderBaseUrl(saved.id) }}
                      cancel={() => controller.cancelEditCurrentProviderBaseUrl(saved.id)} />
                    : <span className="saved-base-url-value editable-list-value" onDoubleClick={event => {
                      event.stopPropagation(); controller.startEditCurrentProviderBaseUrl(saved)
                    }}>{saved.value}</span>}
                </div>
                <div className="saved-key-actions"><RemoveButton title="删除地址" disabled={busy}
                  onClick={() => { void controller.deleteCurrentProviderBaseUrl(saved.id) }} /></div>
              </ChoiceRow>
            })}
          </div>
        </div>}
      </div> : <DraftInput label={label} value={view.currentBaseUrl} change={value => controller.setDraft('currentBaseUrl', value)}
        disabled={readOnly} placeholder={view.currentProviderConnectionPlaceholder} finish={controller.handleProviderBaseUrlChange} />}
    </Section>
    {isAuthenticated && view.currentProviderHasSavedConfig && !view.currentProviderRequiresApiKey
      && !view.currentProviderUsesSystemAccessKeys && <ClearSavedConfig view={view} controller={controller} />}
  </>
}

function KeyHelp({ view }: { view: ProviderView }) {
  const popup = useRef<HTMLDivElement>(null)
  const id = useId()
  return <>
    <Action className="provider-text section-help-button" title="访问 Key 说明" aria-label="访问 Key 说明"
      aria-controls={id} onClick={event => {
        const box = event.currentTarget.getBoundingClientRect()
        const element = popup.current
        if (!element) return
        element.style.left = `${Math.min(box.right + 6, Math.max(12, innerWidth - 372))}px`
        element.style.top = `${Math.min(box.top, Math.max(12, innerHeight - 160))}px`
        element.togglePopover()
      }}>ⓘ</Action>
    <div ref={popup} id={id} popover="auto" className="key-help-content">
      <div className="key-help-title">{view.currentProviderKeyHelpTitle}</div>
      <p>{view.currentProviderNativeKeyHelpText}</p><p>{view.currentProviderAccessPolicyHelpText}</p>
    </div>
  </>
}

function KeysSection({ view, controller }: Props) {
  const label = view.currentProviderKeyFieldLabel
  return <Section label={label} add={<Fragment>
    {view.currentProviderKeyHelpVisible && <KeyHelp view={view} />}
    <AddButton title={`新增${label}`} disabled={view.savingProviderConfig || view.generatingOllamaAccessKey || view.generatingCodexAccessKey}
      onClick={controller.handleAddCurrentProviderKey} />
  </Fragment>}>
    {!view.currentProviderUsesSystemAccessKeys && view.isAuthenticated && view.currentProviderHasSavedConfig
      && !view.currentProviderSavedKeys.length && <ClearSavedConfig view={view} controller={controller} />}
    {view.currentProviderUsesSystemAccessKeys ? <SystemKeys view={view} controller={controller} />
      : view.isAuthenticated && !!view.currentProviderSavedKeys.length && <AccountKeys view={view} controller={controller} />}
    {!view.isAuthenticated && <div className="api-key-input-row">
      <DraftInput className="api-key-secret-input" label={label} password value={view.currentApiKeyInput}
        change={value => controller.setDraft('currentApiKeyInput', value)} placeholder={view.currentProviderKeyInputPlaceholder} />
      <Action className="provider-primary api-key-save-button" disabled={!view.currentApiKeyInput.trim() || view.savingProviderConfig}
        onClick={controller.saveCurrentProviderApiKey}>保存</Action>
    </div>}
  </Section>
}

function SystemKeys({ view, controller }: Props) {
  return <div className="saved-key-section">
    {view.currentProviderSystemAccessKeys.length ? <div className="saved-key-list" role="radiogroup"
      aria-label={view.currentProviderKeyFieldLabel}>
      {view.currentProviderSystemAccessKeys.map(key => {
        const deleting = controller.isCurrentSystemAccessKeyDeleting(key.id)
        return <ChoiceRow key={key.id} name={`provider-key-${view.selectedProviderId}`} label={key.masked_value}
          active={controller.isCurrentSystemAccessKeyActive(key)} disabled={key.id === view.activatingProviderKeyId || deleting}
          choose={() => { void controller.activateCurrentSystemAccessKeyForCurrentProvider(key) }}>
          <div className="saved-key-meta">
            <span className="saved-key-mask">{controller.getCurrentSystemAccessKeyDisplayValue(key.id, key.masked_value)}</span>
            <RevealButton visible={controller.isCurrentSystemAccessKeyPlaintextVisible(key.id)}
              pending={controller.isCurrentSystemAccessKeyRevealing(key.id)}
              toggle={() => { void controller.toggleCurrentSystemAccessKeyPlaintext(key.id) }} />
          </div>
          <div className="saved-key-actions"><RemoveButton title={`删除${view.currentProviderKeyFieldLabel}`}
            disabled={deleting} onClick={() => { void controller.deleteCurrentSystemAccessKey(key) }} /></div>
        </ChoiceRow>
      })}
    </div> : view.currentProviderSystemAccessKeysLoading && <div className="model-list-empty" role="status">加载中</div>}
  </div>
}

function AccountKeys({ view, controller }: Props) {
  return <div className="saved-key-section">
    <div className="saved-key-list" role="radiogroup" aria-label={view.currentProviderKeyFieldLabel}>
      {view.currentProviderSavedKeys.map(key => {
        const saving = key.id === view.savingProviderKeyId
        const deleting = key.id === view.deletingProviderKeyId
        return <ChoiceRow key={key.id} name={`provider-key-${view.selectedProviderId}`} active={key.is_active}
          label={key.label || key.masked_value} disabled={key.id === view.activatingProviderKeyId || deleting || saving}
          choose={() => { void controller.activateCurrentProviderKey(key.id) }}>
          <div className="saved-key-meta">
            {controller.isEditingCurrentProviderKey(key.id)
              ? <DraftInput className="saved-inline-edit saved-key-edit-input" label="修改 API Key" password focus disabled={saving}
                value={view.providerKeyEditDraft} change={value => controller.setDraft('providerKeyEditDraft', value)}
                finish={() => { void controller.finishEditCurrentProviderKey(key.id) }} cancel={() => controller.cancelEditCurrentProviderKey(key.id)} />
              : <>
                {view.currentProviderHasKeyModels && key.label && <span className="saved-key-label">{key.label}</span>}
                <span className="saved-key-mask editable-list-value" onDoubleClick={event => {
                  event.stopPropagation(); void controller.startEditCurrentProviderKey(key)
                }}>{controller.getCurrentProviderKeyDisplayValue(key.id, key.masked_value)}</span>
                <RevealButton visible={controller.isCurrentProviderKeyPlaintextVisible(key.id)}
                  pending={view.revealingProviderKeyId === key.id}
                  toggle={() => { void controller.toggleCurrentProviderKeyPlaintext(key.id) }} />
              </>}
            {(view.currentProviderHasKeyModels || view.currentProviderSavedKeys.length > 1) && <div className="saved-key-models"
              onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}>
              {key.models?.map((model, index) => <span key={`${index}:${model}`} className="saved-key-model-chip">
                <span className="editable-list-value" title="双击修改" onDoubleClick={() => { void controller.editCurrentProviderKeyModel(key, index) }}>
                  {model}
                </span>
                <button className="saved-key-model-remove" title="删除模型" aria-label="删除模型" type="button" disabled={saving}
                  onClick={() => { void controller.removeCurrentProviderKeyModel(key, index) }}>×</button>
              </span>)}
              {!key.models?.length && <span className="saved-key-models-empty">全部模型</span>}
              <Action className="provider-text saved-key-model-add" title="为该 Key 新增模型" aria-label="为该 Key 新增模型"
                disabled={saving} onClick={() => { void controller.addCurrentProviderKeyModel(key) }}>＋</Action>
            </div>}
          </div>
          <div className="saved-key-actions"><RemoveButton title="删除 API Key" disabled={saving || deleting}
            onClick={() => { void controller.deleteCurrentProviderKey(key.id) }} /></div>
        </ChoiceRow>
      })}
    </div>
  </div>
}

function ModelSettings({ view, controller }: Props) {
  const list = useRef<HTMLDivElement>(null)
  const count = view.currentPreferredModels.length
  useControlledSortable(list, count > 1 && !view.currentProviderHasKeyModels, '.model-list-row',
    controller.reorderPreferredModel, 'model-list-ghost')
  return <Section label="预设模型" add={<AddButton title="新增模型" disabled={view.savingProviderConfig} onClick={controller.openAddPreferredModelDialog} />}>
    <div className="model-list-editor">
      {count ? <div ref={list} className="model-list">
        {view.currentPreferredModels.map((model, index) => <div key={`${view.selectedProviderId}:${index}:${model}`} className="model-list-row">
          {!view.currentProviderHasKeyModels && <button type="button" className="sortable-order-handle"
            aria-label={`拖拽调整顺序，当前第 ${index + 1} 项`} title={`拖拽调整顺序（当前第 ${index + 1} 项）`}>
            {String(index + 1).padStart(count >= 10 ? String(count).length : 1, '0')}
          </button>}
          {controller.isEditingPreferredModel(index)
            ? <DraftInput className="model-inline-edit" label="模型名" placeholder="输入模型名" value={view.preferredModelEditDraft} focus
              change={value => controller.setDraft('preferredModelEditDraft', value)} disabled={view.savingPreferredModelIndex === index}
              finish={() => { void controller.finishEditPreferredModel(index) }} cancel={() => controller.cancelEditPreferredModel(index)} />
            : <span className="model-name-text editable-list-value" onDoubleClick={() => controller.startEditPreferredModel(index, model)}>
              {model}
            </span>}
          <div className="model-list-actions"><RemoveButton title="删除模型" onClick={() => { void controller.removePreferredModel(index) }} /></div>
        </div>)}
      </div> : <div className="model-list-empty">暂无预设模型</div>}
      {view.currentProviderHasKeyModels && <div className="model-list-empty">由各 Key 的模型清单合并而成；调用时自动选用包含该模型的 Key</div>}
    </div>
  </Section>
}

function Modal({ title, className = '', close, children }: {
  title: string
  className?: string
  close: () => void
  children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    element.querySelector<HTMLElement>('[data-initial-focus]')?.focus()
    return () => { element.close() }
  }, [])
  return <dialog ref={dialog} className={`provider-modal ${className}`} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); close() }}
    onClick={event => { if (event.target === event.currentTarget) close() }}>
    <div className="provider-modal-body">
      <header>
        <h3 id={titleId}>{title}</h3>
        <Action className="provider-text modal-close" onClick={close} aria-label="关闭">×</Action>
      </header>
      {children}
    </div>
  </dialog>
}

function Prompt({ dialog, controller }: {
  dialog: NonNullable<ProviderView['dialog']>
  controller: ProviderSettingsController
}) {
  const { options, title, message, kind, error } = dialog
  const [value, setValue] = useState(options.inputValue ?? '')
  const textInput = useRef<HTMLInputElement>(null)
  const invalid = !!error
  return <Modal title={title} className="provider-prompt" close={() => controller.settleDialog(false)}>
    <form autoComplete="off" onSubmit={event => {
      event.preventDefault()
      if (controller.settleDialog(true, value) !== true) textInput.current?.focus()
    }}>
      {!!message && !options.customClass?.includes('ai-config-compact-prompt') && <p>{message}</p>}
      {kind === 'prompt' && <div className="prompt-field">
        <input ref={textInput} data-initial-focus className="provider-input" type={options.inputType ?? 'text'}
          aria-label={title} aria-invalid={invalid} value={value} autoComplete={options.inputType === 'password' ? 'new-password' : 'off'}
          placeholder={options.inputPlaceholder} onChange={event => setValue(event.target.value)} />
        {invalid && <div className="prompt-error" role="alert">{error}</div>}
      </div>}
      <footer>
        <Action onClick={() => controller.settleDialog(false)}>{options.cancelButtonText ?? '取消'}</Action>
        <button data-initial-focus={kind === 'confirm' ? true : undefined} className="provider-action provider-primary" type="submit">
          {options.confirmButtonText ?? '确定'}
        </button>
      </footer>
    </form>
  </Modal>
}

function Segmented({ title, value, options, change }: {
  title: string
  value: string
  options: readonly { value: string; label: string }[]
  change: (value: string) => void
}) {
  const id = useId()
  return <fieldset className="provider-modal-field">
    <legend>{title}</legend>
    <div className="provider-segmented">
      {options.map(option => <label key={option.value}>
        <input type="radio" name={id} value={option.value} checked={option.value === value}
          onChange={() => change(option.value)} />
        <span>{option.label}</span>
      </label>)}
    </div>
  </fieldset>
}

function CustomProviderDialog({ view, controller }: Props) {
  const draft = view.customProviderDraft
  const close = () => controller.setDialogVisible('customProviderDialogVisible', false)
  return <Modal title="新增来源" className="provider-create-dialog" close={close}>
    <form onSubmit={event => { event.preventDefault(); void controller.createCustomProvider() }}>
      <Segmented title="类型" value={draft.kind} options={view.customProviderKindOptions}
        change={value => controller.setCustomProviderDraft({ kind: value === 'codex_cli' ? value : 'openai_compatible' })} />
      <label className="provider-modal-field">
        名称
        <input className="provider-input" value={draft.label} placeholder={view.customProviderNamePlaceholder}
          onChange={event => controller.setCustomProviderDraft({ label: event.target.value })} />
      </label>
      <label className="provider-modal-field">
        {view.customProviderConnectionLabel}
        <input className="provider-input" value={draft.baseUrl} placeholder={view.customProviderConnectionPlaceholder}
          onChange={event => controller.setCustomProviderDraft({ baseUrl: event.target.value })} />
      </label>
      <label className="provider-modal-field">
        默认模型
        <input className="provider-input" value={draft.defaultModel} placeholder={view.customProviderDefaultModelPlaceholder}
          onChange={event => controller.setCustomProviderDraft({ defaultModel: event.target.value })} />
      </label>
      <Segmented title="权限" value={draft.visibility} options={view.customProviderVisibilityOptions}
        change={value => controller.setCustomProviderDraft({ visibility: value === 'public' ? value : 'private' })} />
      <Toast notice={view.notification} />
      <footer>
        <Action onClick={close}>取消</Action>
        <button className="provider-action provider-primary" type="submit" disabled={view.creatingCustomProvider}>创建</button>
      </footer>
    </form>
  </Modal>
}

function SettingsDialogs({ view, controller }: Props) {
  return <>
    {view.hiddenProvidersDialogVisible && <Modal title="已隐藏的来源" className="provider-hidden-dialog"
      close={() => controller.setDialogVisible('hiddenProvidersDialogVisible', false)}>
      <div className="hidden-provider-list">
        {view.hiddenProviders.map(provider => <div className="hidden-provider-row" key={provider.id}>
          <span>{provider.label}</span>
          <Action className="provider-small" onClick={() => { void controller.restoreHiddenProvider(provider.id) }}>恢复</Action>
        </div>)}
      </div>
      <Toast notice={view.notification} />
    </Modal>}
    {view.customProviderDialogVisible && <CustomProviderDialog view={view} controller={controller} />}
    {view.dialog && <Prompt key={view.dialog.title} dialog={view.dialog} controller={controller} />}
  </>
}

function Toast({ notice }: { notice: ProviderView['notification'] }) {
  return notice && <div className={`provider-toast ${notice.type}`} role={notice.type === 'error' ? 'alert' : 'status'}>
    {notice.message}
  </div>
}
