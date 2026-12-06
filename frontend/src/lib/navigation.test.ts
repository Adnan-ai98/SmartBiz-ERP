import { expect, it } from 'vitest'
import { safeNext } from './navigation'

it('only allows same-app redirect paths', () => {
  expect(safeNext('/admin/members')).toBe('/admin/members')
  expect(safeNext('//evil.example')).toBe('/')
  expect(safeNext('https://evil.example')).toBe('/')
  expect(safeNext(null)).toBe('/')
})
