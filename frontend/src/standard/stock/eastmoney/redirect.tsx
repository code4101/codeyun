import React, { useEffect } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

export default function EastmoneyRedirect({ route, navigation }: ReactRouteServices) {
  useEffect(() => {
    const url = new URL(route.fullPath, window.location.origin)
    navigation.replace('/notes/eastmoney/trade' + url.search + url.hash)
  }, [navigation, route.fullPath])
  return <p role="status">正在打开股票操作建议</p>
}
