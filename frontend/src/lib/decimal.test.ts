import { describe, expect, it } from 'vitest'
import { centsToString, sumCents } from './decimal'

describe('exact money sums', () => {
  it('adds without float drift', () => {
    expect(centsToString(sumCents(['0.1', '0.2']))).toBe('0.30')
    expect(centsToString(sumCents(['1250.50', '', '49.5', '-300']))).toBe('1000.00')
  })
  it('ignores input that is not a 2-decimal number', () => {
    expect(centsToString(sumCents(['abc', '1.234', '5']))).toBe('5.00')
  })
  it('formats negatives', () => {
    expect(centsToString(-5n)).toBe('-0.05')
  })
})
