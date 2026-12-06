import { Outlet } from 'react-router'
import { AuthProvider } from '@/features/auth/AuthProvider'

export function Root() {
  return (
    <AuthProvider>
      <Outlet />
    </AuthProvider>
  )
}
