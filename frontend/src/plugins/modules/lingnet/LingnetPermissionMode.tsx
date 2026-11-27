import React from 'react'
import { LingnetToolbarSelect } from './LingnetToolbarSelect'

export default function LingnetPermissionMode({ value, options, danger, onChange }: {
  value: string; options: readonly (readonly [string, string])[]; danger: boolean; onChange(value: string): void
}) {
  return <LingnetToolbarSelect value={value} options={options} ariaLabel="审批模式"
    className={`mode lingnet-permission-mode${danger ? ' danger' : ''}`} onChange={onChange} />
}
