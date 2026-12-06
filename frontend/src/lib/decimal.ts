/**
 * Exact decimal helpers for money typed by users. Amounts stay strings; we add
 * them as integer cents (BigInt), so 0.1 + 0.2 is exactly 0.30, never 0.30000000000000004.
 */

/** Sum decimal strings exactly by working in integer cents (no float drift). */
export function sumCents(values: string[]): bigint {
  return values.reduce((acc, v) => {
    const s = (v || '0').trim()
    if (!/^-?\d*(\.\d{0,2})?$/.test(s)) return acc
    const neg = s.startsWith('-')
    const [i = '0', f = ''] = s.replace('-', '').split('.')
    const cents = BigInt(i || '0') * 100n + BigInt((f + '00').slice(0, 2))
    return acc + (neg ? -cents : cents)
  }, 0n)
}

export function centsToString(c: bigint): string {
  const neg = c < 0n
  const a = neg ? -c : c
  return `${neg ? '-' : ''}${a / 100n}.${String(a % 100n).padStart(2, '0')}`
}
