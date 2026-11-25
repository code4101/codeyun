/** Parse the common HTTP integer inputs, deferring parser-specific representations to FastAPI. */
export function parsePydanticInteger(input: string): bigint | undefined {
  if (input.length > 4300) throw new Error('Input requires Python integer validation')
  const token = input.replace(/^\p{White_Space}+|\p{White_Space}+$/gu, '')
  if (/^[+-]?\d(?:_?\d)*(?:\.0+)?$/.test(token)) {
    return BigInt(token.split('.', 1)[0].replaceAll('_', ''))
  }
  // Pydantic accepts some nonstandard tokens after stripping a leading zero.
  if (/^[+-]?0[\d_.+-]+$/.test(token)) throw new Error('Input requires Python integer validation')
}
