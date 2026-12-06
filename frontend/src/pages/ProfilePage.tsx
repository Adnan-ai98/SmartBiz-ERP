import { useState, type FormEvent } from 'react'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import type { AuthResponse, User } from '@/features/auth/types'
import { useAuth } from '@/features/auth/useAuth'
import { api, ApiError, session } from '@/lib/api'

export function ProfilePage() {
  const { user, setUser } = useAuth()
  const [name, setName] = useState(user?.full_name ?? '')
  const [nameMsg, setNameMsg] = useState<string | null>(null)
  const [pw, setPw] = useState({ current_password: '', new_password: '' })
  const [pwMsg, setPwMsg] = useState<string | null>(null)
  const [pwErr, setPwErr] = useState<unknown>(null)

  async function saveName(e: FormEvent) {
    e.preventDefault()
    setUser(await api.patch<User>('auth/me/', { full_name: name }, { noOrg: true }))
    setNameMsg('Saved.')
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault()
    setPwErr(null)
    setPwMsg(null)
    try {
      const res = await api.post<AuthResponse>('auth/password/change/', pw, { noOrg: true })
      session.setAccessToken(res.access)
      setPw({ current_password: '', new_password: '' })
      setPwMsg('Password changed. Other devices have been signed out.')
    } catch (err) {
      setPwErr(err)
    }
  }
  const fe = pwErr instanceof ApiError ? pwErr.fieldErrors : {}

  return (
    <div className="mx-auto grid max-w-3xl gap-5">
      <h1 className="text-2xl font-semibold">Your profile</h1>
      <Card>
        <CardHeader>
          <CardTitle>Details</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={saveName} className="space-y-4">
            <Field label="Email" htmlFor="email">
              <Input id="email" value={user?.email ?? ''} disabled />
            </Field>
            <Field label="Full name" htmlFor="full_name">
              <Input
                id="full_name"
                value={name}
                onChange={(e) => {
                  setName(e.target.value)
                  setNameMsg(null)
                }}
              />
            </Field>
            <div className="flex items-center gap-3">
              <Button type="submit">Save</Button>
              {nameMsg && <span className="text-sm text-success">{nameMsg}</span>}
            </div>
          </form>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Change password</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={changePassword} className="space-y-4">
            {pwMsg && <Alert tone="success">{pwMsg}</Alert>}
            {pwErr && !Object.keys(fe).length ? <ErrorAlert error={pwErr} /> : null}
            <Field
              label="Current password"
              htmlFor="current_password"
              error={fe.current_password?.join(' ')}
            >
              <Input
                id="current_password"
                type="password"
                autoComplete="current-password"
                value={pw.current_password}
                onChange={(e) => setPw({ ...pw, current_password: e.target.value })}
              />
            </Field>
            <Field label="New password" htmlFor="new_password" error={fe.new_password?.join(' ')}>
              <Input
                id="new_password"
                type="password"
                autoComplete="new-password"
                value={pw.new_password}
                onChange={(e) => setPw({ ...pw, new_password: e.target.value })}
              />
            </Field>
            <Button type="submit">Change password</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
