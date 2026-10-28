import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
// '@/api' is never reached: every test passes its own poster.
const compiled = await build({
  entryPoints: [path.join(frontend, 'src/components/rich-text/plateImageUpload.ts')],
  bundle: true, write: false, format: 'esm', platform: 'node',
  plugins: [{ name: 'api-mock', setup(builder) {
    builder.onResolve({ filter: /^@\/api$/ }, () => ({ namespace: 'mock', path: 'api' }))
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, () => ({ contents: 'export default { post: () => { throw new Error("real api used") } }', loader: 'js' }))
  } }],
})
const { uploadDataImage, imageUploadFailureMessage } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 1, 2, 3])
const DATA_URL = 'data:image/png;base64,' + PNG.toString('base64')

test('a data image is uploaded as a file and replaced by the returned URL', async () => {
  const sent = []
  const url = await uploadDataImage(DATA_URL, async form => { sent.push(form.get('file')); return { errno: 0, data: { url: '/static/attachments/a.png' } } })
  assert.equal(url, '/static/attachments/a.png')
  assert.equal(sent.length, 1)
  assert.equal(sent[0].name, 'image.png')
  assert.equal(sent[0].type, 'image/png')
  assert.deepEqual(Buffer.from(await sent[0].arrayBuffer()), PNG)
})

test('jpeg uploads keep a .jpg name and list responses use the first URL', async () => {
  let name = ''
  const url = await uploadDataImage('data:image/jpeg;base64,' + PNG.toString('base64'),
    async form => { name = form.get('file').name; return { errno: 0, data: [{ url: '/static/attachments/b.jpg' }] } })
  assert.equal(name, 'image.jpg')
  assert.equal(url, '/static/attachments/b.jpg')
})

test('a failed upload throws a visible error and never yields a URL (the value keeps no image)', async () => {
  await assert.rejects(uploadDataImage(DATA_URL, async () => ({ errno: 1, message: '文件超过 10MB' })), /文件超过 10MB/)
  await assert.rejects(uploadDataImage(DATA_URL, async () => ({ errno: 0, data: {} })), /图片上传失败/)
  await assert.rejects(uploadDataImage(DATA_URL, async () => { throw new Error('网络断开') }), /网络断开/)
})

test('non-image data is refused before any upload', async () => {
  let called = false
  await assert.rejects(uploadDataImage('data:text/plain;base64,eA==', async () => { called = true; return {} }), /不是可上传的图片/)
  assert.equal(called, false)
})

test('the host toast names the failure reason', () => {
  assert.equal(imageUploadFailureMessage('文件超过 10MB'), '图片上传失败：文件超过 10MB')
  assert.equal(imageUploadFailureMessage(undefined), '图片上传失败：未知原因')
})
