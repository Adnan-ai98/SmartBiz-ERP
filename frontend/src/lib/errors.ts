import { ApiError } from '@/lib/api'

/** First server-side validation message for a field, if any. */
export function fieldError(error: unknown, name: string): string | undefined {
  if (error instanceof ApiError) return error.fieldErrors[name]?.[0]
  return undefined
}

/** Today's date as YYYY-MM-DD in the organization's timezone (business date). */
export function todayIn(timeZone?: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone, dateStyle: 'short' }).format(new Date())
}
