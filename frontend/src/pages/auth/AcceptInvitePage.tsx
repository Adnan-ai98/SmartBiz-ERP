import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { AuthResponse } from '@/features/auth/types'
import { useAuth } from '@/features/auth/useAuth'
import { api } from '@/lib/api'
import { AuthLayout } from './AuthLayout'

interface Preview {
  email: string
  organization_name: string
  invited_by: string | null
  account_exists: boolean
  expires_at: string
}

export function AcceptInvitePage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const { status, user, acceptAuth } = useAuth()
  const navigate = useNavigate()
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const preview = useQuery({
    queryKey: ['invitation', token],
    queryFn: () => api.get<Preview>('invitations/preview/', { query: { token }, noOrg: true }),
    enabled: !!token,
    retry: false,
  })

  async function accept(e?: FormEvent) {
    e?.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const body = status === 'authenticated' ? { token } : { token, full_name: fullName, password }
      const res = await api.post<AuthResponse>('invitations/accept/', body, { noOrg: true })
      await acceptAuth(res)
      navigate('/', { replace: true })
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  if (!token || preview.error) {
    return (
      <AuthLayout title="Invitation">
        <Alert>This invitation link is invalid, expired or already used.</Alert>
      </AuthLayout>
    )
  }
  if (!preview.data) return <AuthLayout title="Invitation">Loading…</AuthLayout>
  const p = preview.data
  const signedInAsOther = status === 'authenticated' && user?.email !== p.email

  return (
    <AuthLayout
      title={`Join ${p.organization_name}`}
      subtitle={`${p.invited_by ?? 'An admin'} invited ${p.email}.`}
    >
      <div className="space-y-4">
        <ErrorAlert error={error} />
        {signedInAsOther ? (
          <Alert tone="info">
            You're signed in as {user?.email}. Sign out and sign in as {p.email} to accept.
          </Alert>
        ) : status === 'authenticated' ? (
          <Button className="w-full" onClick={() => accept()} disabled={busy}>
            Accept invitation
          </Button>
        ) : p.account_exists ? (
          <Alert tone="info">
            You already have an account.{' '}
            <Link
              className="underline"
              to={`/login?next=${encodeURIComponent(`/accept-invite?token=${token}`)}`}
            >
              Sign in to accept
            </Link>
            .
          </Alert>
        ) : (
          <form onSubmit={accept} className="space-y-4">
            <Field label="Your name" htmlFor="full_name">
              <Input
                id="full_name"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
            </Field>
            <Field label="Choose a password" htmlFor="password" hint="At least 10 characters.">
              <Input
                id="password"
                type="password"
                autoComplete="new-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </Field>
            <Button type="submit" className="w-full" disabled={busy}>
              Create account and join
            </Button>
          </form>
        )}
      </div>
    </AuthLayout>
  )
}
