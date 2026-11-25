import React from 'react'
import { LabelmeRoute } from '@/features/annotation/LabelmeRoute'
import type { ReactRouteServices } from '@/router/reactRoute'

export default function FanxiuLabelmeRoute(services: ReactRouteServices) {
  return <LabelmeRoute {...services} fixedDevice="codepc_mf" fixedRoot="C:\home\chenkunze\data\m2508凡修\mainwin" />
}
