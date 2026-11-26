import type { CodexThreadMessage, CodexThreadMessageImage } from '@/api/codexSessions'

interface CodexMessageSummaryItem {
  key: string;
  role: CodexThreadMessage['role'];
  turnIndex: number | null;
  displayMessage: CodexThreadMessage;
  processMessages: CodexThreadMessage[];
  hasExplicitResult: boolean;
}

interface CodexMessageRenderBlock {
  key: string;
  type: 'text' | 'image' | 'image-placeholder';
  text?: string;
  image?: CodexThreadMessageImage;
  imageIndex?: number;
}

const resolveDateValue = (value?: number | string | null) => {
  if (value === null || value === undefined || value === '') return null;
  const date = typeof value === 'number'
    ? new Date(value < 1_000_000_000_000 ? value * 1000 : value)
    : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
};

export const formatDateTime = (value?: number | string | null) => {
  const date = resolveDateValue(value);
  if (!date) return '未记录';
  return date.toLocaleString('zh-CN', { hour12: false });
};

const formatTimeOnly = (value?: number | string | null) => {
  const date = resolveDateValue(value);
  if (!date) return '未记录';
  return [
    String(date.getHours()).padStart(2, '0'),
    String(date.getMinutes()).padStart(2, '0'),
    String(date.getSeconds()).padStart(2, '0'),
  ].join(':');
};

const isSameCalendarDay = (
  left?: number | string | null,
  right?: number | string | null,
) => {
  const leftDate = resolveDateValue(left);
  const rightDate = resolveDateValue(right);
  if (!leftDate || !rightDate) return false;
  return leftDate.getFullYear() === rightDate.getFullYear()
    && leftDate.getMonth() === rightDate.getMonth()
    && leftDate.getDate() === rightDate.getDate();
};

export const formatCount = (value?: number | null, suffix = '') => `${value ?? 0}${suffix}`;

export const extractErrorMessage = (error: any, fallback: string) => {
  const detail = error?.response?.data?.detail;
  const message = typeof detail === 'string' ? detail : error?.message;
  return typeof message === 'string' && message.trim() ? message : fallback;
};

export const formatMessageRole = (role: CodexThreadMessage['role']) => (
  role === 'user' ? '用户' : '助手'
);

export const formatMessagePhase = (phase?: string | null) => {
  if (!phase) return '';
  if (phase === 'final_answer') return '结果';
  if (phase === 'commentary') return '过程';
  return phase;
};

export const summarizeMessageText = (text: string, maxLength = 120) => {
  const compact = text.replace(/\s+/g, ' ').trim();
  if (compact.length <= maxLength) return compact;
  return `${compact.slice(0, maxLength)}...`;
};

export const extractPreferredSummaryText = (text: string) => {
  const normalizedText = text.replace(/\r\n?/g, '\n');
  const lines = normalizedText.split('\n');
  const requestHeadingPattern = /^#+\s*My request for Codex:\s*(.*)$/i;
  const requestLineIndex = lines.findIndex(line => requestHeadingPattern.test(line.trim()));
  const preferredText = requestLineIndex >= 0
    ? (() => {
        const requestMatch = lines[requestLineIndex].trim().match(requestHeadingPattern);
        const inlineText = requestMatch?.[1]?.trim() || '';
        const remainingLines = lines.slice(requestLineIndex + 1).join('\n').trim();
        return [inlineText, remainingLines].filter(Boolean).join('\n').trim();
      })()
    : normalizedText;
  const cleanedText = preferredText
    .replace(/<image>[\s\S]*?<\/image>/gi, ' ')
    .replace(/<\/?image>/gi, ' ')
    .trim();
  return cleanedText || normalizedText;
};

export const buildMessageSummaryItems = (messages: CodexThreadMessage[]): CodexMessageSummaryItem[] => {
  const items: CodexMessageSummaryItem[] = [];
  let index = 0;
  let userTurnIndex = 0;

  while (index < messages.length) {
    const currentMessage = messages[index];
    if (currentMessage.role === 'user') {
      userTurnIndex += 1;
      items.push({
        key: `user-${currentMessage.seq}`,
        role: 'user',
        turnIndex: userTurnIndex,
        displayMessage: currentMessage,
        processMessages: [],
        hasExplicitResult: false,
      });
      index += 1;
      continue;
    }

    const assistantMessages: CodexThreadMessage[] = [];
    while (index < messages.length && messages[index].role === 'assistant') {
      assistantMessages.push(messages[index]);
      index += 1;
    }

    const resultMessage = [...assistantMessages].reverse().find(message => message.phase === 'final_answer') ?? null;
    const displayMessage = resultMessage ?? assistantMessages[assistantMessages.length - 1];
    items.push({
      key: `assistant-${displayMessage.seq}`,
      role: 'assistant',
      turnIndex: userTurnIndex || null,
      displayMessage,
      processMessages: assistantMessages.filter(message => message.seq !== displayMessage.seq),
      hasExplicitResult: Boolean(resultMessage),
    });
  }

  return items;
};

export const hasMessageImagePlaceholder = (message: CodexThreadMessage) => /<image>\s*<\/image>/i.test(message.text);

export const buildMessageRenderBlocks = (
  message: CodexThreadMessage,
  images: readonly CodexThreadMessageImage[],
): CodexMessageRenderBlock[] => {
  const normalizedText = message.text.replace(/\r\n?/g, '\n');
  const blocks: CodexMessageRenderBlock[] = [];
  const imagePattern = /<image>\s*<\/image>/gi;
  let lastIndex = 0;
  let imageIndex = 0;
  let hasPlaceholder = false;

  for (const match of normalizedText.matchAll(imagePattern)) {
    hasPlaceholder = true;
    const start = match.index ?? 0;
    const textPart = normalizedText.slice(lastIndex, start);
    if (textPart.trim()) {
      blocks.push({
        key: `text-${message.seq}-${blocks.length}`,
        type: 'text',
        text: textPart,
      });
    }

    const image = images[imageIndex] ?? null;
    blocks.push({
      key: `image-${message.seq}-${imageIndex}`,
      type: image ? 'image' : 'image-placeholder',
      image: image ?? undefined,
      imageIndex,
    });
    imageIndex += 1;
    lastIndex = start + match[0].length;
  }

  const trailingText = normalizedText.slice(lastIndex);
  if (trailingText.trim() || (!hasPlaceholder && !blocks.length)) {
    blocks.push({
      key: `text-${message.seq}-tail`,
      type: 'text',
      text: trailingText || normalizedText,
    });
  }

  for (const image of images.slice(imageIndex)) {
    blocks.push({
      key: `image-extra-${message.seq}-${image.index}`,
      type: 'image',
      image,
      imageIndex: image.index - 1,
    });
  }

  return blocks;
};

export const formatMessageImageAlt = (message: CodexThreadMessage, imageIndex = 0) => (
  `${formatMessageRole(message.role)}图片 ${imageIndex + 1}`
);

const formatMessageTurnIndex = (turnIndex?: number | null) => (
  turnIndex ? `#${turnIndex}` : ''
);

export const buildCompactMessagePrefix = (
  item: CodexMessageSummaryItem,
  previousItem: CodexMessageSummaryItem | null = null,
) => {
  const parts: string[] = [];
  if (item.role === 'assistant' && !item.hasExplicitResult && item.displayMessage.phase) {
    parts.push(formatMessagePhase(item.displayMessage.phase));
  }
  const timestamp = item.displayMessage.timestamp;
  const timeLabel = previousItem && isSameCalendarDay(timestamp, previousItem.displayMessage.timestamp)
    ? formatTimeOnly(timestamp)
    : formatDateTime(timestamp);
  parts.push(timeLabel);
  if (item.role === 'user' && item.turnIndex) {
    parts.push(formatMessageTurnIndex(item.turnIndex));
  }
  return parts.join(' ');
};

export const buildCompactMessageSummary = (
  item: CodexMessageSummaryItem,
  previousItem: CodexMessageSummaryItem | null = null,
) => (
  `${buildCompactMessagePrefix(item, previousItem)} ${summarizeMessageText(extractPreferredSummaryText(item.displayMessage.text), 4000)}`.trim()
);

export const formatSelectedSummaryMeta = (item: CodexMessageSummaryItem | null) => {
  if (!item) return '';
  if (item.role === 'user') {
    const turnIndex = formatMessageTurnIndex(item.turnIndex);
    return turnIndex ? `${turnIndex} · 用户` : '用户';
  }
  if (item.role === 'assistant' && item.hasExplicitResult) {
    return '助手结果';
  }
  return formatMessageRole(item.role);
};
