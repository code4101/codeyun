/** 简写时间输入；省略的分、秒沿用基准值，未提供基准时默认为0。 */
export function expandSmartTime(input: string, baseline = '00:00:00'): string | null {
  const value = input.trim().replace(/：/g, ':');
  if (!value) return null;
  let parts: string[];
  if (value.includes(':')) {
    parts = value.split(':');
    if (parts.length < 2 || parts.length > 3 || parts.some(p => !/^\d{1,2}$/.test(p))) return null;
  } else {
    if (!/^\d{1,6}$/.test(value)) return null;
    const hourDigits = value.length <= 2 ? value.length : value.length % 2 ? 1 : 2;
    parts = [value.slice(0, hourDigits)];
    for (let i = hourDigits; i < value.length; i += 2) parts.push(value.slice(i, i + 2));
  }
  const previous = baseline.split(':').map(Number);
  const values = [0, 1, 2].map(i => parts[i] === undefined ? (previous[i] || 0) : Number(parts[i]));
  if (values.some((v, i) => !Number.isInteger(v) || v < 0 || v > (i === 0 ? 23 : 59))) return null;
  return values.map(v => String(v).padStart(2, '0')).join(':');
}

/** 原子替换年月日，保留时分秒；严格校验以免 JS 将2月30日滚入3月。 */
export function replaceLocalDate(timestamp: number, input: string): number | null {
  const match = /^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$/.exec(input.trim());
  if (!match) return null;
  const [, y, m, d] = match.map(Number);
  const value = new Date(timestamp);
  if (!Number.isFinite(value.getTime())) return null;
  value.setFullYear(y, m - 1, d);
  return value.getFullYear() === y && value.getMonth() === m - 1 && value.getDate() === d ? value.getTime() : null;
}

export function localTimeText(timestamp: number): string {
  const date = new Date(timestamp);
  return [date.getHours(), date.getMinutes(), date.getSeconds()].map(v => String(v).padStart(2, '0')).join(':');
}

export function replaceLocalTime(timestamp: number, input: string): number | null {
  if (!Number.isFinite(new Date(timestamp).getTime())) return null;
  const time = expandSmartTime(input, localTimeText(timestamp));
  if (!time) return null;
  const [h, m, s] = time.split(':').map(Number);
  const date = new Date(timestamp);
  date.setHours(h, m, s);
  return date.getTime();
}
