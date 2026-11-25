export function formatNumber(value: number | null | undefined) {
  const numberValue = Number(value || 0);
  const normalized = Object.is(numberValue, -0) ? 0 : numberValue;
  return formatSignificantUnitNumber(normalized);
}

function formatSignificantUnitNumber(value: number, significantDigits = 4) {
  if (!Number.isFinite(value)) return '0';
  const normalized = Object.is(value, -0) ? 0 : value;
  const sign = normalized < 0 ? '-' : '';
  const absValue = Math.abs(normalized);
  if (absValue >= 100000000) {
    return `${sign}${formatSignificantDigits(absValue / 100000000, significantDigits)}亿`;
  }
  if (absValue >= 10000) {
    return `${sign}${formatSignificantDigits(absValue / 10000, significantDigits)}万`;
  }
  return `${sign}${formatSignificantDigits(absValue, significantDigits, false)}`;
}

function formatSignificantDigits(value: number, significantDigits: number, useGrouping = true) {
  if (!Number.isFinite(value) || value === 0) return '0';
  const decimalDigits = Math.max(0, significantDigits - Math.floor(Math.log10(Math.abs(value))) - 1);
  return value.toLocaleString(undefined, {
    useGrouping,
    minimumFractionDigits: 0,
    maximumFractionDigits: decimalDigits,
  });
}

export const formatDateTime = (value: number | null | undefined) => {
  if (!value) return '无';
  return new Date(value * 1000).toLocaleString('zh-CN', { hour12: false });
};
