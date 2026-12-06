export type Preset = 'this_month' | 'last_month' | 'this_quarter' | 'this_year' | 'custom'

const pad = (n: number) => String(n).padStart(2, '0')
const iso = (y: number, m: number, d: number) => {
  // Normalise month overflow/underflow (m is 1-based and may be 0 or 13).
  const dt = new Date(Date.UTC(y, m - 1, d))
  return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())}`
}

/** Date range for a preset, from the organization's "today" (YYYY-MM-DD) and fiscal year start. */
export function presetRange(preset: Preset, today: string, fiscalStartMonth = 1) {
  const [y, m] = today.split('-').map(Number)
  switch (preset) {
    case 'last_month':
      return { from: iso(y, m - 1, 1), to: iso(y, m, 0) }
    case 'this_quarter': {
      const q = Math.floor((m - 1) / 3) * 3 + 1
      return { from: iso(y, q, 1), to: today }
    }
    case 'this_year': {
      const startYear = m >= fiscalStartMonth ? y : y - 1
      return { from: iso(startYear, fiscalStartMonth, 1), to: today }
    }
    default:
      return { from: iso(y, m, 1), to: today }
  }
}
