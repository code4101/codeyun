/** Copy image pixels to the system clipboard as PNG; Word accepts this bitmap format directly. */

function canvasPng(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => canvas.toBlob(blob => {
    if (blob) resolve(blob)
    else reject(new Error('无法转换图片'))
  }, 'image/png'))
}

async function asPng(blob: Blob): Promise<Blob> {
  if (blob.type === 'image/png') return blob
  let bitmap: ImageBitmap | undefined
  try {
    bitmap = await createImageBitmap(blob)
  } catch {
    // SVG and a few legacy formats decode through an HTMLImageElement instead.
  }
  if (bitmap) {
    try {
      const canvas = document.createElement('canvas')
      canvas.width = bitmap.width
      canvas.height = bitmap.height
      const context = canvas.getContext('2d')
      if (!context) throw new Error('无法转换图片')
      context.drawImage(bitmap, 0, 0)
      return await canvasPng(canvas)
    } finally {
      bitmap.close()
    }
  }
  const objectUrl = URL.createObjectURL(blob)
  try {
    const image = new Image()
    image.decoding = 'async'
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve()
      image.onerror = () => reject(new Error('图片解码失败'))
      image.src = objectUrl
    })
    if (!image.naturalWidth || !image.naturalHeight) throw new Error('图片尺寸无效')
    const canvas = document.createElement('canvas')
    canvas.width = image.naturalWidth
    canvas.height = image.naturalHeight
    const context = canvas.getContext('2d')
    if (!context) throw new Error('无法转换图片')
    context.drawImage(image, 0, 0)
    return await canvasPng(canvas)
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

/** A blob URL only exists in the current page; register the bitmap itself so Word can paste it. */
export async function copyImageToClipboard(source: string | Blob): Promise<void> {
  if (!navigator.clipboard?.write || typeof ClipboardItem === 'undefined') {
    throw new Error('当前浏览器无法复制图片，请使用 HTTPS 或下载图片')
  }
  const bytes = typeof source === 'string'
    ? fetch(source).then(response => {
        if (!response.ok) throw new Error(`读取图片失败（${response.status}）`)
        return response.blob()
      })
    : Promise.resolve(source)
  const png = bytes.then(asPng)
  void png.catch(() => undefined)
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })])
}
