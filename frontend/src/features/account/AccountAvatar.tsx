import React, { useState } from 'react'
import type { AccountUser } from './accountSession'
import './accountAvatar.css'

type AvatarUser = Pick<AccountUser, 'id' | 'username' | 'nickname' | 'avatar_url'>
const colors = ['#4279ca', '#6d63c2', '#26877e', '#b36b43', '#ad5881', '#527caa']

export function AccountAvatar({ user, size = 28 }: { user: AvatarUser | null; size?: number }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const initial = Array.from((user?.nickname || user?.username || '?').trim())[0]?.toLocaleUpperCase() || '?'
  const url = user?.avatar_url
  return <span className="react-account-avatar" aria-hidden="true"
    style={{ width: size, height: size, fontSize: Math.round(size * .44), background: colors[(user?.id ?? 0) % colors.length] }}>
    {url && url !== failedUrl ? <img src={url} alt="" onError={() => setFailedUrl(url)} /> : initial}
  </span>
}
