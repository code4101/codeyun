import Handsontable from 'handsontable/base'
import { registerCodeyunHandsontableModules } from './handsontableSetup'
import 'handsontable/styles/handsontable.css'
import 'handsontable/styles/ht-theme-main.css'

/** Mounts the shared table engine on a DOM node owned by the caller. */
export function mountHandsontable(host: HTMLElement, settings: Handsontable.GridSettings): Handsontable {
  registerCodeyunHandsontableModules()
  const table = new Handsontable.Core(host, settings)
  try {
    table.init()
    return table
  } catch (error) {
    table.destroy()
    throw error
  }
}
