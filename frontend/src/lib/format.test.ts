import { describe, expect, it } from 'vitest'
import { formatDate, formatMoney } from './format'

describe('format helpers use the organization settings', () => {
  it('formats PKR for en-PK and USD for en-US', () => {
    expect(formatMoney('1250.50', 'PKR', 'en-PK')).toMatch(/1,250\.50/)
    expect(formatMoney('1250.50', 'PKR', 'en-PK')).toMatch(/Rs|PKR/)
    expect(formatMoney('1250.50', 'USD', 'en-US')).toBe('$1,250.50')
  })
  it('keeps business dates on the same day', () => {
    expect(formatDate('2026-07-01', 'en-US')).toBe('Jul 1, 2026')
  })
})
