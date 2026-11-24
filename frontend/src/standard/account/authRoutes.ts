import { createElement } from 'react'
import type { RootReactRouteServices } from '@/router/reactRoute'
import AuthScreen from './AuthScreen'

export function LoginPage({ navigate, authenticate }: RootReactRouteServices) {
  return createElement(AuthScreen, {
    mode: 'login', navigate, authenticate: values => authenticate('login', values),
  })
}

export function RegisterPage({ navigate, authenticate }: RootReactRouteServices) {
  return createElement(AuthScreen, {
    mode: 'register', navigate, authenticate: values => authenticate('register', values),
  })
}
