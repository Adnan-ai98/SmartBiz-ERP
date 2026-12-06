import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'
import { ApiError } from './api'

/** Copy server field errors onto react-hook-form fields; returns leftover message. */
export function applyServerErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly string[],
): string | null {
  if (!(error instanceof ApiError)) return 'Something went wrong. Please try again.'
  let unmatched = false
  for (const [field, messages] of Object.entries(error.fieldErrors)) {
    if (fields.includes(field)) setError(field as Path<T>, { message: messages.join(' ') })
    else unmatched = true
  }
  if (Object.keys(error.fieldErrors).length === 0 || unmatched) return error.message
  return null
}
