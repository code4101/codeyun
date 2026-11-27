// Python str.strip includes information separators and NEL, and preserves a BOM.
const whitespace = '[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]'
const edges = new RegExp('^' + whitespace + '+|' + whitespace + '+$', 'gu')

export function stripPythonWhitespace(value: string) {
  return value.replace(edges, '')
}
