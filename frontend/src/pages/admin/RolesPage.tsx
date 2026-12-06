import { Lock } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  adminKeys,
  useAdminMutation,
  usePermissionCatalogue,
  useRoles,
  type Role,
} from '@/features/admin/api'
import { keepOpenOnError } from '@/lib/mutation'
import { api } from '@/lib/api'

interface Draft {
  id?: string
  name: string
  description: string
  permission_codes: string[]
}

export function RolesPage() {
  const roles = useRoles()
  const catalogue = usePermissionCatalogue()
  const [draft, setDraft] = useState<Draft | null>(null)
  const byModule = useMemo(() => {
    const m = new Map<string, { code: string; description: string }[]>()
    for (const p of catalogue.data ?? []) m.set(p.module, [...(m.get(p.module) ?? []), p])
    return [...m.entries()]
  }, [catalogue.data])

  const save = useAdminMutation(
    (d: Draft) =>
      d.id
        ? api.patch<Role>(`admin/roles/${d.id}/`, {
            name: d.name,
            description: d.description,
            permission_codes: d.permission_codes,
          })
        : api.post<Role>('admin/roles/', d),
    [adminKeys.roles],
  )
  const remove = useAdminMutation(
    (id: string) => api.delete(`admin/roles/${id}/`),
    [adminKeys.roles],
  )

  const startFrom = (r?: Role, copy = false) =>
    setDraft({
      id: r && !copy ? r.id : undefined,
      name: r ? (copy ? `${r.name} (copy)` : r.name) : '',
      description: r?.description ?? '',
      permission_codes: r?.permissions ?? [],
    })

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">
          Built-in roles stay in sync with the app. Copy one to make a custom version.
        </p>
        <Button onClick={() => startFrom()}>New role</Button>
      </div>
      <ErrorAlert error={roles.error ?? remove.error} />
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {roles.data?.map((r) => (
          <Card key={r.id}>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                {r.name}
                {r.is_system && (
                  <Lock className="size-3.5 text-muted-foreground" aria-label="Built-in" />
                )}
              </CardTitle>
              <CardDescription>{r.description || 'Custom role'}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex gap-2 text-xs">
                <Badge>{r.permissions.length} permissions</Badge>
                <Badge tone="info">{r.member_count} members</Badge>
              </div>
              <div className="flex gap-1">
                {r.is_system ? (
                  <Button size="sm" variant="outline" onClick={() => startFrom(r, true)}>
                    Copy
                  </Button>
                ) : (
                  <>
                    <Button size="sm" variant="outline" onClick={() => startFrom(r)}>
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="text-destructive"
                      onClick={() => remove.mutate(r.id)}
                    >
                      Delete
                    </Button>
                  </>
                )}
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <Dialog
        open={!!draft}
        onClose={() => setDraft(null)}
        title={draft?.id ? 'Edit role' : 'New role'}
      >
        {draft && (
          <div className="space-y-4">
            <ErrorAlert error={save.error} />
            <Field label="Name" htmlFor="role_name">
              <Input
                id="role_name"
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            </Field>
            <Field label="Description" htmlFor="role_desc">
              <Input
                id="role_desc"
                value={draft.description}
                onChange={(e) => setDraft({ ...draft, description: e.target.value })}
              />
            </Field>
            {byModule.map(([module, perms]) => (
              <fieldset key={module} className="space-y-1.5">
                <legend className="text-sm font-semibold capitalize">{module}</legend>
                {perms.map((p) => (
                  <label key={p.code} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={draft.permission_codes.includes(p.code)}
                      onChange={(e) =>
                        setDraft({
                          ...draft,
                          permission_codes: e.target.checked
                            ? [...draft.permission_codes, p.code]
                            : draft.permission_codes.filter((c) => c !== p.code),
                        })
                      }
                    />
                    {p.description} <code className="text-xs text-muted-foreground">{p.code}</code>
                  </label>
                ))}
              </fieldset>
            ))}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDraft(null)}>
                Cancel
              </Button>
              <Button
                disabled={save.isPending || !draft.name.trim()}
                onClick={keepOpenOnError(async () => {
                  await save.mutateAsync(draft)
                  setDraft(null)
                })}
              >
                Save role
              </Button>
            </div>
          </div>
        )}
      </Dialog>
    </div>
  )
}
