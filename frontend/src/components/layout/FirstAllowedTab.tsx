import { Navigate } from 'react-router'
import { useAuth } from '@/features/auth/useAuth'
import type { ModuleTab } from './ModuleLayout'

export function FirstAllowedTab({ tabs }: { tabs: ModuleTab[] }) {
  const { can } = useAuth()
  const first = tabs.find((t) => t.anyOf.length === 0 || t.anyOf.some((c) => can(c)))
  if (!first) return <p className="text-sm text-muted-foreground">You have no access here.</p>
  return <Navigate to={first.to} replace />
}
