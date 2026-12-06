import { useState } from 'react'
import { ApiError, newIdempotencyKey } from '@/lib/api'

/** A document line as typed in the editor (strings until the server validates them). */
export interface EditableLine {
  key: string
  product: string
  description: string
  quantity: string
  price: string
  tax_rate: string
  expense_account: string
}

let lineSeq = 0
export const blankLine = (): EditableLine => ({
  key: `l${++lineSeq}`,
  product: '',
  description: '',
  quantity: '1',
  price: '',
  tax_rate: '',
  expense_account: '',
})

/** Editor lines -> API payload. Empty optional fields are sent as null, not "". */
export function linesPayload(lines: EditableLine[], priceField: 'unit_price' | 'unit_cost') {
  return lines.map((l) => ({
    product: l.product || null,
    description: l.description,
    quantity: l.quantity,
    [priceField]: l.price === '' ? null : l.price,
    tax_rate: l.tax_rate || null,
    ...(priceField === 'unit_cost' ? { expense_account: l.expense_account || null } : {}),
  }))
}

/**
 * One Idempotency-Key per user action. Retries and double clicks reuse it, so
 * the server posts once; call renew() after a success to start a new action.
 */
export function useActionKey(): [string, () => void] {
  const [key, setKey] = useState(newIdempotencyKey)
  return [key, () => setKey(newIdempotencyKey())]
}

/** Every field the server rejected, flattened for a line table ("lines" errors). */
export function lineErrors(error: unknown): string | undefined {
  if (!(error instanceof ApiError)) return undefined
  const msgs = Object.entries(error.fieldErrors)
    .filter(
      ([k]) =>
        k.startsWith('lines') ||
        ['quantity', 'product', 'unit_price', 'unit_cost', 'expense_account'].includes(k),
    )
    .flatMap(([k, v]) => {
      const m = /^lines\[(\d+)\]\.?(\w*)/.exec(k)
      const where = m ? `Line ${Number(m[1]) + 1}${m[2] ? ` ${m[2].replace('_', ' ')}` : ''}: ` : ''
      return v.map((msg) => `${where}${msg}`)
    })
  return msgs.length ? msgs.join(' ') : undefined
}
