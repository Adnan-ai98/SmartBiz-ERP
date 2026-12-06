import { ApiError } from '@/lib/api'
import { useMutation, useQueryClient } from '@tanstack/react-query'

/** Mutation that refreshes every query starting with one of the given keys afterwards. */
export function useInvalidatingMutation<TVars, TResult = unknown>(
  fn: (vars: TVars) => Promise<TResult>,
  invalidate: readonly (readonly unknown[])[],
) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => Promise.all(invalidate.map((k) => qc.invalidateQueries({ queryKey: k }))),
  })
}

/**
 * Wrap an async UI handler that awaits mutations. A failed API call is already
 * shown by the mutation's ErrorAlert, so the handler just stops there (the
 * dialog stays open) instead of leaking an unhandled promise rejection.
 * Programming errors still propagate.
 */
export function keepOpenOnError<A extends unknown[]>(fn: (...args: A) => Promise<unknown>) {
  return (...args: A) => {
    void fn(...args).catch((e: unknown) => {
      if (!(e instanceof ApiError)) throw e
    })
  }
}
