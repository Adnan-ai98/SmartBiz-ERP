import { NavLink, Outlet } from 'react-router'
import { useAuth } from '@/features/auth/useAuth'
import { cn } from '@/lib/utils'

export interface ModuleTab {
  to: string
  label: string
  /** Any one of these codes shows the tab (empty = every member). */
  anyOf: string[]
}

/** Page title plus a tab bar showing only the tabs the user may open. */
export function ModuleLayout({ title, tabs }: { title: string; tabs: ModuleTab[] }) {
  const { can } = useAuth()
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <nav className="flex gap-1 overflow-x-auto border-b border-border" aria-label={title}>
        {tabs
          .filter((t) => t.anyOf.length === 0 || t.anyOf.some((c) => can(c)))
          .map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              className={({ isActive }) =>
                cn(
                  '-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm',
                  isActive
                    ? 'border-primary font-medium text-primary'
                    : 'border-transparent text-muted-foreground hover:text-foreground',
                )
              }
            >
              {t.label}
            </NavLink>
          ))}
      </nav>
      <Outlet />
    </div>
  )
}
