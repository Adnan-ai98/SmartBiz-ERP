import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { Field } from '@/components/forms/Field'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { AuthLayout } from './AuthLayout'

export function ResetPasswordPage() {
  const [params] = useSearchParams()
  const [password, setPassword] = useState('')
  const [done, setDone] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldError, setFieldError] = useState<string | undefined>()
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setFieldError(undefined)
    try {
      await api.post(
        'auth/password/reset/confirm/',
        { uid: params.get('uid'), token: params.get('token'), new_password: password },
        { noOrg: true },
      )
      setDone(true)
    } catch (err) {
      if (err instanceof ApiError && err.fieldErrors.new_password) {
        setFieldError(err.fieldErrors.new_password.join(' '))
      } else setError(err instanceof Error ? err.message : 'Reset failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout title="Choose a new password">
      {done ? (
        <div className="space-y-4">
          <Alert tone="success">Password changed. You've been signed out on all devices.</Alert>
          <Link to="/login" className="text-sm text-primary hover:underline">
            Sign in with your new password
          </Link>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {error && <Alert>{error}</Alert>}
          <Field label="New password" htmlFor="new_password" error={fieldError}>
            <Input
              id="new_password"
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <Button type="submit" className="w-full" disabled={busy}>
            Set password
          </Button>
        </form>
      )}
    </AuthLayout>
  )
}
