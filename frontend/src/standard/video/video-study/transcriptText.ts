/** Insert a word gap only between Latin/number tokens, never between CJK cues. */
export function cueSeparator(left: string, right: string) {
  const latinEnd = /[A-Za-z0-9](?:[.!?,;:]?["'”’)\]]*)$/.test(left)
  const latinStart = /^["'“‘(\[]*[A-Za-z0-9]/.test(right)
  return latinEnd && latinStart ? ' ' : ''
}
