import React from 'react'
import { LingnetToolbarSelect } from './LingnetToolbarSelect'

export default function LingnetPermissionMode({ value, options, danger, disabled, onChange }: {
  value: string; options: readonly (readonly [string, string])[]; danger: boolean; disabled?: boolean; onChange(value: string): void
}) {
  return <LingnetToolbarSelect value={value} options={options} ariaLabel="审批模式"
    className={`mode lingnet-permission-mode${danger ? ' danger' : ''}`} disabled={disabled} onChange={onChange} />
}
