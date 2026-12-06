import { useMemo } from 'react'
import { useAuth } from '@/features/auth/useAuth'
import { formatDate, formatMoney, formatQuantity } from '@/lib/format'

/** Formatters bound to the current organization's currency, locale and timezone. */
export function useFormat() {
  const { organization } = useAuth()
  return useMemo(() => {
    const currency = organization?.base_currency ?? 'USD'
    const locale = organization?.locale ?? 'en'
    const tz = organization?.timezone
    return {
      currency,
      money: (v: string | number | null | undefined) =>
        v === null || v === undefined ? '' : formatMoney(String(v), currency, locale),
      qty: (v: string | number | null | undefined) =>
        v === null || v === undefined ? '' : formatQuantity(String(v), locale),
      date: (v: string | null | undefined) => formatDate(v, locale, tz),
    }
  }, [organization])
}
