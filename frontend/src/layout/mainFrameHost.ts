import type { ReactElement } from 'react'
import type { InjectionKey } from 'vue'

/** The route adapter publishes the current shell into the single React root. */
export type MainFramePublisher = (owner: symbol, frame: ReactElement | null) => void
export const mainFrameHostKey: InjectionKey<MainFramePublisher> = Symbol('main-frame')
