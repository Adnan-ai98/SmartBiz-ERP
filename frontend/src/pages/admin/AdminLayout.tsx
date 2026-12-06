import { Navigate, NavLink, Outlet } from 'react-router'
import { useAuth } from '@/features/auth/useAuth'
import { cn } from '@/lib/utils'

const TABS = [
  { to: '/admin/organization', label: 'Organization', perm: 'admin.view_organization' },
  { to: '/admin/members', label: 'Members', perm: 'admin.view_members' },
  { to: '/admin/roles', label: 'Roles', perm: 'admin.manage_roles' },
  { to: '/admin/audit-log', label: 'Audit log', perm: 'admin.view_audit_log' },
]

export function AdminLayout() {
  const { can } = useAuth()
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <h1 className="text-2xl font-semibold">Administration</h1>
      <nav
        className="flex gap-1 overflow-x-auto border-b border-border"
        aria-label="Administration"
      >
        {TABS.filter((t) => can(t.perm)).map((t) => (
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

export function AdminIndexRedirect() {
  const { can } = useAuth()
  const first = TABS.find((t) => can(t.perm))
  if (!first) return <p className="text-sm text-muted-foreground">No administration access.</p>
  // Send the user to the first tab they are allowed to see.
  return <Navigate to={first.to} replace />
}
