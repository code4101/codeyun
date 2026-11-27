export function imageDataToDataUrl(image: ImageData): string {
  const canvas = document.createElement('canvas')
  canvas.width = image.width
  canvas.height = image.height
  const context = canvas.getContext('2d')
  if (!context) return ''
  context.putImageData(image, 0, 0)
  return canvas.toDataURL('image/png')
}
