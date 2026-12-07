import React, { type ComponentPropsWithoutRef } from 'react'
import type { RouteNavigation } from './reactRoute'

/** Keep normal anchor behavior for opening route links in a new tab. */
export function RouteLink({ navigation, to, target = '_blank', ...props }: Omit<ComponentPropsWithoutRef<'a'>, 'href' | 'onClick'> & {
  to: string
  navigation: Pick<RouteNavigation, 'resolve' | 'push'>
}) {
  return <a {...props} href={navigation.resolve(to)} target={target} onClick={event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey
        || (target && target !== '_self') || props.download !== undefined) return
    event.preventDefault()
    navigation.push(to)
  }} />
}
