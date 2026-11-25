import type { WeChatDbChat, WeChatDbDevice, WeChatDbMessage, WeChatDbResourceExport } from '@/api/wechatArchive'

const WECHAT_BUILTIN_EMOJI_MAP: Record<string, string> = {
  '[微笑]': '\u{1f642}',
  '[撇嘴]': '\u{1f615}',
  '[色]': '\u{1f60d}',
  '[发呆]': '\u{1f636}',
  '[得意]': '\u{1f60e}',
  '[流泪]': '\u{1f622}',
  '[害羞]': '\u{1f60a}',
  '[闭嘴]': '\u{1f910}',
  '[睡]': '\u{1f634}',
  '[大哭]': '\u{1f62d}',
  '[尴尬]': '\u{1f613}',
  '[发怒]': '\u{1f620}',
  '[调皮]': '\u{1f61c}',
  '[呲牙]': '\u{1f601}',
  '[惊讶]': '\u{1f632}',
  '[难过]': '\u{1f61e}',
  '[酷]': '\u{1f60e}',
  '[冷汗]': '\u{1f605}',
  '[抓狂]': '\u{1f616}',
  '[吐]': '\u{1f92e}',
  '[偷笑]': '\u{1f92d}',
  '[愉快]': '\u{1f60a}',
  '[白眼]': '\u{1f644}',
  '[傲慢]': '\u{1f928}',
  '[困]': '\u{1f62a}',
  '[惊恐]': '\u{1f628}',
  '[流汗]': '\u{1f613}',
  '[憨笑]': '\u{1f604}',
  '[悠闲]': '\u{1f60c}',
  '[奋斗]': '\u{1f4aa}',
  '[咒骂]': '\u{1f92c}',
  '[疑问]': '\u{1f914}',
  '[嘘]': '\u{1f92b}',
  '[晕]': '\u{1f635}',
  '[衰]': '\u{1f635}',
  '[骷髅]': '\u{1f480}',
  '[敲打]': '\u{1f528}',
  '[再见]': '\u{1f44b}',
  '[擦汗]': '\u{1f605}',
  '[抠鼻]': '\u{1f443}',
  '[鼓掌]': '\u{1f44f}',
  '[坏笑]': '\u{1f608}',
  '[左哼哼]': '\u{1f624}',
  '[右哼哼]': '\u{1f624}',
  '[哈欠]': '\u{1f971}',
  '[鄙视]': '\u{1f612}',
  '[委屈]': '\u{1f97a}',
  '[快哭了]': '\u{1f97a}',
  '[阴险]': '\u{1f60f}',
  '[亲亲]': '\u{1f618}',
  '[可怜]': '\u{1f97a}',
  '[拥抱]': '\u{1fac2}',
  '[强]': '\u{1f44d}',
  '[弱]': '\u{1f44e}',
  '[握手]': '\u{1f91d}',
  '[胜利]': '\u270c\ufe0f',
  '[抱拳]': '\u{1f64f}',
  '[勾引]': '\u261d\ufe0f',
  '[拳头]': '\u270a',
  '[OK]': '\u{1f44c}',
  '[合十]': '\u{1f64f}',
  '[玫瑰]': '\u{1f339}',
  '[凋谢]': '\u{1f940}',
  '[嘴唇]': '\u{1f48b}',
  '[爱心]': '\u2764\ufe0f',
  '[心碎]': '\u{1f494}',
  '[蛋糕]': '\u{1f382}',
  '[炸弹]': '\u{1f4a3}',
  '[便便]': '\u{1f4a9}',
  '[月亮]': '\u{1f319}',
  '[太阳]': '\u2600\ufe0f',
  '[礼物]': '\u{1f381}',
  '[红包]': '\u{1f9e7}',
  '[庆祝]': '\u{1f389}',
  '[發]': '\u{1f9e7}',
  '[福]': '\u{1f9e7}',
  '[奸笑]': '\u{1f60f}',
  '[机智]': '\u{1f609}',
  '[皱眉]': '\u{1f928}',
  '[耶]': '\u270c\ufe0f',
  '[吃瓜]': '\u{1f349}',
  '[加油]': '\u{1f4aa}',
  '[Facepalm]': '\u{1f926}',
  '[Onlooker]': '\u{1f440}',
  '[Lol]': '\u{1f606}',
  '[Terror]': '\u{1f631}',
  '[Concerned]': '\u{1f61f}',
  '[Hurt]': '\u{1f915}',
  '/::>': '\u{1f60a}',
  '/:dig': '\u{1f443}',
  '/:moon': '\u{1f319}',
}


export function formatNumber(value: number | null | undefined) {
  return Number(value || 0).toLocaleString()
}

function toDate(value: number | null | undefined) {
  if (!value) return null
  const date = new Date(value * 1000)
  return Number.isNaN(date.getTime()) ? null : date
}

export function formatChatTime(value: number | null | undefined) {
  const date = toDate(value)
  if (!date) return ''
  const now = new Date()
  const sameDay = date.toDateString() === now.toDateString()
  if (sameDay) {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  }
  if (date.getFullYear() === now.getFullYear()) {
    return date.toLocaleDateString([], { month: '2-digit', day: '2-digit' })
  }
  return date.toLocaleDateString()
}

export function formatMessageTime(value: number | null | undefined) {
  const date = toDate(value)
  if (!date) return ''
  const now = new Date()
  const options: Intl.DateTimeFormatOptions = {
    hour: '2-digit',
    minute: '2-digit',
  }
  if (date.toDateString() !== now.toDateString()) {
    options.month = '2-digit'
    options.day = '2-digit'
  }
  if (date.getFullYear() !== now.getFullYear()) {
    options.year = 'numeric'
  }
  return date.toLocaleString([], options)
}

export function typeLabel(value: number | string | null | undefined) {
  const key = Number(value)
  const map: Record<number, string> = {
    1: '文本',
    3: '图片',
    34: '语音',
    37: '好友验证',
    42: '名片',
    43: '视频',
    47: '表情',
    48: '位置',
    49: '链接/文件',
    50: '通话',
    51: '状态',
    10000: '系统',
    10002: '撤回',
  }
  return Number.isFinite(key) ? (map[key] || String(key)) : '-'
}

function deviceSourceText(value: string | null | undefined) {
  if (value === 'wechat_3') return '微信 3.x'
  if (value === 'wechat_4') return '微信 4.x'
  if (value === 'tim_legacy') return 'QQ/TIM'
  return '微信数据'
}


export function deviceOptionLabel(device: WeChatDbDevice) {
  const state = device.ready ? '' : ' · 未就绪'
  return `${device.label} · ${deviceSourceText(device.source_format)}${state}`
}


export function messageType(row: WeChatDbMessage) {
  return row.local_type_normalized ?? row.local_type
}

export function chatPreview(chat: WeChatDbChat) {
  return renderWechatEmojiText(chat.summary || chat.table_name || chat.username)
}

export function avatarText(value: string | null | undefined) {
  const text = (value || '').trim()
  if (!text) return '?'
  return Array.from(text).slice(0, 2).join('')
}

export function avatarUrl(value: string | null | undefined) {
  return value || ''
}


function extractXmlTag(text: string, tag: string) {
  const match = text.match(new RegExp(`<${tag}>([\\s\\S]*?)</${tag}>`, 'i'))
  return match?.[1]?.replace(/<!\[CDATA\[|\]\]>/g, '').trim() || ''
}

function resourceSuffix(row: WeChatDbMessage) {
  if (!row.resource?.resource_count) return ''
  return ` · ${row.resource.resource_count} 个资源 / ${formatNumber(row.resource.total_size)}B`
}

function renderWechatEmojiText(text: string) {
  return text.replace(/\[[^\]\r\n]{1,16}\]|\/::>|\/:dig|\/:moon/g, (token) => WECHAT_BUILTIN_EMOJI_MAP[token] || token)
}

function resourceExports(row: WeChatDbMessage) {
  return row.resource?.items?.map((item) => item.export).filter(Boolean) as WeChatDbResourceExport[] | undefined
}

function mediaResources(row: WeChatDbMessage, kind?: WeChatDbResourceExport['kind']) {
  const items = resourceExports(row) || []
  return kind ? items.filter((item) => item.kind === kind) : items
}

export function inlineMediaResources(row: WeChatDbMessage) {
  return mediaResources(row).filter((item) => item.kind === 'video' || (item.kind === 'image' && !isWechatImageDat(item)))
}

export function downloadableResources(row: WeChatDbMessage) {
  const primaryFile = appMessageFile(row)?.download_name
  return mediaResources(row).filter(
    (item) => item.download_name !== primaryFile && item.kind === 'file',
  )
}


export function resourceName(item: WeChatDbResourceExport) {
  if (item.kind === 'image') return isWechatImageDat(item) ? '微信图片缓存' : '图片'
  if (item.kind === 'video') return '视频'
  if (item.kind === 'file') return item.file_name
  return item.file_name
}

function isWechatImageDat(item: WeChatDbResourceExport) {
  return item.kind === 'image' && /\.dat$/i.test(item.file_name || item.download_name)
}

export function appMessageTitle(row: WeChatDbMessage) {
  return renderWechatEmojiText(row.appmsg?.title || '')
}

export function appMessageDescription(row: WeChatDbMessage) {
  const text = row.appmsg?.description || ''
  return renderWechatEmojiText(text)
}

export function appMessageUrl(row: WeChatDbMessage) {
  return row.appmsg?.url || ''
}

export function appMessageFile(row: WeChatDbMessage) {
  return mediaResources(row, 'file')[0]
}

export function appMessageKind(row: WeChatDbMessage) {
  const appType = row.appmsg?.app_type
  if (appType === 6 || appMessageFile(row)) return '文件'
  if (appType === 57) return '引用'
  if (appType === 4) return '视频链接'
  if (appType === 5) return '链接'
  if (appType === 36) return '小程序'
  if (appType === 51) return '特殊内容'
  return typeLabel(messageType(row))
}

function quoteContent(row: WeChatDbMessage) {
  const fallback = row.appmsg?.refer_content || ''
  const fallbackText = /<\/?[a-z][\s\S]*>/i.test(fallback) ? '' : fallback
  return renderWechatEmojiText(row.appmsg?.refer?.content || fallbackText)
}

function quoteAuthor(row: WeChatDbMessage) {
  return row.appmsg?.refer?.display_name || row.appmsg?.refer?.from_user || ''
}

export function quoteLabel(row: WeChatDbMessage) {
  const author = quoteAuthor(row)
  const content = quoteContent(row)
  return author ? `${author}: ${content}` : content
}


export function shouldShowAppCard(row: WeChatDbMessage) {
  return row.appmsg?.app_type !== 57 && Boolean(row.appmsg?.title || row.appmsg?.description || row.appmsg?.url || appMessageFile(row))
}

export function shouldShowQuoteMessage(row: WeChatDbMessage) {
  return row.appmsg?.app_type === 57 && Boolean(appMessageTitle(row) || quoteContent(row))
}

function compactXmlContent(text: string, row: WeChatDbMessage) {
  const lower = text.toLowerCase()
  if (!lower.includes('<msg') && !lower.includes('<?xml') && !lower.includes('<appmsg')) return ''
  if (lower.includes('<appmsg')) {
    const title = extractXmlTag(text, 'title')
    const description = extractXmlTag(text, 'des')
    if (title) return `[${typeLabel(messageType(row))}] ${title}${description ? `\n${description}` : ''}`
  }
  if (lower.includes('<img ')) return '<图片>'
  if (lower.includes('<videomsg')) return '<视频>'
  if (lower.includes('<voicemsg')) return '<语音>'
  if (lower.includes('<emoji')) return '<表情>'
  if (lower.includes('<location')) return '<位置>'
  const revoke = extractXmlTag(text, 'replacemsg')
  if (revoke) return revoke
  return `<${typeLabel(messageType(row))}>`
}

function stripSenderPrefix(text: string, row: WeChatDbMessage) {
  let result = text.trim()
  const candidates = [row.sender_username, row.sender_name].filter(Boolean) as string[]
  for (const candidate of candidates) {
    for (const separator of [':\n', ':\r\n', ': ']) {
      const prefix = `${candidate}${separator}`
      if (result.startsWith(prefix)) {
        result = result.slice(prefix.length).trim()
      }
    }
  }
  return result
}

export function messageContent(row: WeChatDbMessage) {
  if (shouldShowAppCard(row)) return ''
  if (shouldShowQuoteMessage(row)) return appMessageTitle(row)
  const rawText = row.message_text || row.message_content || row.compress_content || row.source_text || row.source || ''
  const text = stripSenderPrefix(rawText, row)
  const resource = resourceSuffix(row)
  const compactXml = compactXmlContent(text, row)
  if (compactXml) return renderWechatEmojiText(`${compactXml}${resource}`)
  if (text) return renderWechatEmojiText(`${text}${resource}`)
  return `<${typeLabel(messageType(row))}${resource}>`
}

export function shouldShowMessageBubble(row: WeChatDbMessage) {
  const content = messageContent(row)
  return Boolean(content) && (!inlineMediaResources(row).length || !/^<图片|^<视频|^<表情/.test(content))
}


export function shouldShowTime(row: WeChatDbMessage, previous?: WeChatDbMessage) {
  if (!row || !row.create_time) return false
  if (!previous || !previous.create_time) return true
  const gapSeconds = Math.abs(row.create_time - previous.create_time)
  const rowDate = toDate(row.create_time)
  const previousDate = toDate(previous.create_time)
  return gapSeconds > 600 || rowDate?.toDateString() !== previousDate?.toDateString()
}

export function getErrorMessage(error: unknown) {
  const candidate = error as { response?: { data?: { detail?: string } }; message?: string }
  return candidate.response?.data?.detail || candidate.message || '读取失败'
}
