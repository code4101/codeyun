export interface StreamLayout { frame_width:number; frame_height:number; x:number; y:number; width:number; height:number; source_width?:number; source_height?:number }

/** A native stream includes borders and stride padding. Ambiguous layouts fail closed. */
export function matchStreamLayout(layouts:StreamLayout[], width:number, height:number):StreamLayout | undefined {
  const matches=layouts.filter(row=>row.frame_width===width && row.frame_height===height)
  if(!matches.length) {
    // WebRTC may reduce resolution under congestion. Accept only an unambiguous
    // aspect-preserving scale (the encoder rounds dimensions to even pixels).
    const scaled=layouts.filter(row=>width<row.frame_width && height<row.frame_height
      && Math.abs(height-row.frame_height*width/row.frame_width)<=1)
    if(scaled.length!==1) return
    const row=scaled[0]!, sx=width/row.frame_width, sy=height/row.frame_height
    return {...row,frame_width:width,frame_height:height,x:row.x*sx,y:row.y*sy,
      source_width:row.width*sx,source_height:row.height*sy}
  }
  const first=matches[0]!
  if(matches.some(row=>row.x!==first.x || row.y!==first.y || row.width!==first.width || row.height!==first.height)) return
  return first
}
