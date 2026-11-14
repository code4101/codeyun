export interface StreamLayout { frame_width:number; frame_height:number; x:number; y:number; width:number; height:number }

/** A native stream includes borders and stride padding. Ambiguous layouts fail closed. */
export function matchStreamLayout(layouts:StreamLayout[], width:number, height:number):StreamLayout | undefined {
  const matches=layouts.filter(row=>row.frame_width===width && row.frame_height===height)
  if(!matches.length) return
  const first=matches[0]!
  if(matches.some(row=>row.x!==first.x || row.y!==first.y || row.width!==first.width || row.height!==first.height)) return
  return first
}
