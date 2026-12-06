import { useState, type FormEvent } from 'react'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import {
  adminKeys,
  useAdminMutation,
  useInvitations,
  useMembers,
  useRoles,
  type Invitation,
  type Member,
  type Role,
} from '@/features/admin/api'
import { useAuth } from '@/features/auth/useAuth'
import { keepOpenOnError } from '@/lib/mutation'
import { api } from '@/lib/api'
import { formatDate } from '@/lib/format'

function RolePicker({
  roles,
  value,
  onChange,
}: {
  roles: Role[]
  value: string[]
  onChange: (v: string[]) => void
}) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-2">
      {roles.map((r) => (
        <label key={r.id} className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={value.includes(r.id)}
            onChange={(e) =>
              onChange(e.target.checked ? [...value, r.id] : value.filter((x) => x !== r.id))
            }
          />
          <span>
            {r.name}
            {r.description && (
              <span className="block text-xs text-muted-foreground">{r.description}</span>
            )}
          </span>
        </label>
      ))}
    </div>
  )
}

function statusTone(s: string) {
  return s === 'active' || s === 'accepted' ? 'success' : s === 'pending' ? 'info' : 'neutral'
}

export function MembersPage() {
  const { can, user, organization } = useAuth()
  const manage = can('admin.manage_members')
  const members = useMembers()
  const roles = useRoles()
  const invitations = useInvitations(manage)
  const [editing, setEditing] = useState<Member | null>(null)
  const [roleIds, setRoleIds] = useState<string[]>([])
  const [inviteOpen, setInviteOpen] = useState(false)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRoles, setInviteRoles] = useState<string[]>([])

  const refresh = [adminKeys.members, adminKeys.invitations, adminKeys.roles] as const
  const setRoles = useAdminMutation(
    (v: { id: string; role_ids: string[] }) =>
      api.post(`admin/members/${v.id}/roles/`, { role_ids: v.role_ids }),
    refresh,
  )
  const toggle = useAdminMutation(
    (v: { id: string; action: 'deactivate' | 'reactivate' }) =>
      api.post(`admin/members/${v.id}/${v.action}/`),
    refresh,
  )
  const invite = useAdminMutation(
    (v: { email: string; role_ids: string[] }) => api.post<Invitation>('admin/invitations/', v),
    refresh,
  )
  const revoke = useAdminMutation(
    (id: string) => api.post(`admin/invitations/${id}/revoke/`),
    refresh,
  )

  const locale = organization?.locale ?? 'en'
  const pending = invitations.data?.results.filter((i) => i.status === 'pending') ?? []

  async function submitInvite(e: FormEvent) {
    e.preventDefault()
    await invite.mutateAsync({ email: inviteEmail, role_ids: inviteRoles })
    setInviteOpen(false)
    setInviteEmail('')
    setInviteRoles([])
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">People with access to {organization?.name}.</p>
        {manage && <Button onClick={() => setInviteOpen(true)}>Invite member</Button>}
      </div>
      <ErrorAlert error={members.error ?? toggle.error} />
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th>Roles</Th>
            <Th>Status</Th>
            <Th>Joined</Th>
            {manage && <Th className="text-right">Actions</Th>}
          </tr>
        </thead>
        <tbody>
          {members.data?.results.map((m) => (
            <tr key={m.id}>
              <Td>
                <div className="font-medium">{m.user.full_name || m.user.email}</div>
                <div className="text-xs text-muted-foreground">{m.user.email}</div>
              </Td>
              <Td>
                <div className="flex flex-wrap gap-1">
                  {m.is_owner && <Badge tone="info">Owner</Badge>}
                  {m.roles.map((r) => (
                    <Badge key={r.id}>{r.name}</Badge>
                  ))}
                  {!m.is_owner && m.roles.length === 0 && (
                    <span className="text-xs text-muted-foreground">No roles</span>
                  )}
                </div>
              </Td>
              <Td>
                <Badge tone={statusTone(m.status)}>{m.status}</Badge>
              </Td>
              <Td className="whitespace-nowrap">{formatDate(m.joined_at, locale)}</Td>
              {manage && (
                <Td className="whitespace-nowrap text-right">
                  {!m.is_owner && (
                    <>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setEditing(m)
                          setRoleIds(m.roles.map((r) => r.id))
                        }}
                      >
                        Roles
                      </Button>
                      {m.user.id !== user?.id && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className={m.status === 'active' ? 'text-destructive' : ''}
                          onClick={() =>
                            toggle.mutate({
                              id: m.id,
                              action: m.status === 'active' ? 'deactivate' : 'reactivate',
                            })
                          }
                        >
                          {m.status === 'active' ? 'Deactivate' : 'Reactivate'}
                        </Button>
                      )}
                    </>
                  )}
                </Td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>

      {manage && pending.length > 0 && (
        <div className="space-y-2">
          <h2 className="font-semibold">Pending invitations</h2>
          <Table>
            <thead>
              <tr>
                <Th>Email</Th>
                <Th>Roles</Th>
                <Th>Expires</Th>
                <Th />
              </tr>
            </thead>
            <tbody>
              {pending.map((i) => (
                <tr key={i.id}>
                  <Td>{i.email}</Td>
                  <Td>{i.roles.map((r) => r.name).join(', ') || '—'}</Td>
                  <Td>{formatDate(i.expires_at, locale, organization?.timezone)}</Td>
                  <Td className="text-right">
                    <Button variant="ghost" size="sm" onClick={() => revoke.mutate(i.id)}>
                      Revoke
                    </Button>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}

      <Dialog
        open={!!editing}
        onClose={() => setEditing(null)}
        title={`Roles for ${editing?.user.email ?? ''}`}
      >
        <div className="space-y-4">
          <ErrorAlert error={setRoles.error} />
          <RolePicker roles={roles.data ?? []} value={roleIds} onChange={setRoleIds} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button
              disabled={setRoles.isPending}
              onClick={keepOpenOnError(async () => {
                await setRoles.mutateAsync({ id: editing!.id, role_ids: roleIds })
                setEditing(null)
              })}
            >
              Save
            </Button>
          </div>
        </div>
      </Dialog>

      <Dialog open={inviteOpen} onClose={() => setInviteOpen(false)} title="Invite a member">
        <form onSubmit={keepOpenOnError(submitInvite)} className="space-y-4">
          <ErrorAlert error={invite.error} />
          <Field label="Email" htmlFor="invite_email" hint="They'll get a link valid for 7 days.">
            <Input
              id="invite_email"
              type="email"
              required
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
            />
          </Field>
          <RolePicker roles={roles.data ?? []} value={inviteRoles} onChange={setInviteRoles} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setInviteOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={invite.isPending}>
              Send invitation
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  )
}
