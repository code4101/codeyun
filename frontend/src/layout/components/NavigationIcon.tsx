import React from 'react'
import { directoryIcons } from './directoryIcons'

export function NavigationIcon({ icon }: { icon?: keyof typeof directoryIcons }) {
  if (!icon) return null
  return <svg className="directory-icon" viewBox="0 0 1024 1024" aria-hidden="true">
    {directoryIcons[icon].map((shape, index) => <path key={index} d={shape} fill="currentColor" />)}
  </svg>
}
