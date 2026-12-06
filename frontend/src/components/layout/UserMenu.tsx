import { LogOut, UserRound } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/useAuth'

export function UserMenu() {
  const { user, signOut } = useAuth()
  if (!user) return null
  return (
    <div className="flex items-center gap-1">
      <Link
        to="/profile"
        className="flex items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-muted"
        title="Your profile"
      >
        <UserRound className="size-4" aria-hidden />
        <span className="hidden sm:inline">{user.full_name || user.email}</span>
      </Link>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => signOut()}
        aria-label="Sign out"
        title="Sign out"
      >
        <LogOut className="size-4" />
      </Button>
    </div>
  )
}
