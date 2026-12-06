import { Navigate, Outlet, useLocation, useSearchParams } from 'react-router'
import { safeNext } from '@/lib/navigation'
import { useAuth } from './useAuth'

function FullPageSpinner() {
  return (
    <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
      Loading…
    </div>
  )
}

export function RequireAuth() {
  const { status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageSpinner />
  if (status === 'anonymous') {
    const next = encodeURIComponent(location.pathname + location.search)
    return <Navigate to={`/login?next=${next}`} replace />
  }
  return <Outlet />
}

export function RedirectIfAuthenticated() {
  const { status } = useAuth()
  const [params] = useSearchParams()
  if (status === 'loading') return <FullPageSpinner />
  if (status === 'authenticated') return <Navigate to={safeNext(params.get('next'))} replace />
  return <Outlet />
}

export function RequirePermission({ code }: { code: string }) {
  const { can } = useAuth()
  if (!can(code)) {
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <h1 className="text-xl font-semibold">No access</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Your role in this organization doesn't include this page. Ask an admin if you need it.
        </p>
      </div>
    )
  }
  return <Outlet />
}
