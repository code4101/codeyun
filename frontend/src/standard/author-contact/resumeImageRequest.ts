import api from '@/api'

/** An authenticated image batch owns its requests and every object URL it creates. */
export function createResumeImageRequest() {
  const controller = new AbortController()
  const urls = new Set<string>()
  const { signal } = controller

  async function read(path: string, decode = false) {
    const { data } = await api.get<Blob>(path, { responseType: 'blob', signal })
    if (signal.aborted) return ''
    const url = URL.createObjectURL(data)
    urls.add(url)
    if (decode) {
      const image = new Image()
      image.src = url
      try { await image.decode() }
      catch (error) {
        if (urls.delete(url)) URL.revokeObjectURL(url)
        throw error
      }
    }
    return signal.aborted ? '' : url
  }

  function dispose() {
    controller.abort()
    for (const url of urls) URL.revokeObjectURL(url)
    urls.clear()
  }

  return { read, signal, dispose }
}
