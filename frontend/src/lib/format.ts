/**
 * Formatting with the organization's own locale and currency (no defaults
 * baked in: callers pass the org's settings). Money arrives from the API as a
 * string like "1250.00"; we format the string without turning the amount into
 * a float for arithmetic.
 */

export function formatMoney(amount: string | null | undefined, currency: string, locale: string) {
  if (amount === null || amount === undefined || amount === '') return ''
  // Intl accepts numeric strings directly (exact decimal formatting).
  // We always show 2 decimals because that is what the ledger stores. Without
  // this, ICU shows some currencies (PKR in en-PK, for example) with 0
  // decimals, so 1250.50 would display as "Rs 1,251": a silent rounding the
  // user never sees in the books.
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount as unknown as number)
}

export function formatQuantity(qty: string | null | undefined, locale: string) {
  if (qty === null || qty === undefined || qty === '') return ''
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 4 }).format(
    qty as unknown as number,
  )
}

export function formatDate(iso: string | null | undefined, locale: string, timeZone?: string) {
  if (!iso) return ''
  // Plain dates (YYYY-MM-DD) are business dates: show them as-is, no TZ shift.
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
    const [y, m, d] = iso.split('-').map(Number)
    return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' }).format(
      new Date(Date.UTC(y, m - 1, d)),
    )
  }
  return new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone,
  }).format(new Date(iso))
}
