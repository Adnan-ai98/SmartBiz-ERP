import type { ReactNode } from 'react'
import { useAuth } from './useAuth'

/**
 * Hides UI the user can't use. This is a convenience only: the API enforces
 * every permission again, so hiding a button is never the security boundary.
 */
export function PermissionGate({
  require,
  children,
  fallback = null,
}: {
  require: string | string[]
  children: ReactNode
  fallback?: ReactNode
}) {
  const { can } = useAuth()
  const codes = Array.isArray(require) ? require : [require]
  return <>{can(...codes) ? children : fallback}</>
}
