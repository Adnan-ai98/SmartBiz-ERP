import { Fragment, useState, type FormEvent } from 'react'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { usePermissionCatalogue } from '@/features/admin/api'
import { useAuth } from '@/features/auth/useAuth'
import {
  AUTOMATION_KEYS,
  useApiKeys,
  useDeliveries,
  useEventTypes,
  useInboundEvents,
  useOutboxEvents,
  useWebhooks,
  type ApiKeyCreated,
  type DeliveryStatus,
  type WebhookDelivery,
  type WebhookSubscription,
} from '@/features/automation/api'
import { api } from '@/lib/api'
import { fieldError } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

const DELIVERY_TONE: Record<DeliveryStatus, 'neutral' | 'info' | 'success' | 'danger' | 'warning'> =
  {
    pending: 'neutral',
    retrying: 'warning',
    succeeded: 'success',
    dead: 'danger',
  }

function useDateTime() {
  const { organization } = useAuth()
  return (v: string | null) =>
    v
      ? new Intl.DateTimeFormat(organization?.locale ?? 'en', {
          dateStyle: 'medium',
          timeStyle: 'short',
          timeZone: organization?.timezone,
        }).format(new Date(v))
      : ''
}

/** Shows a secret exactly once, with a copy button. */
function SecretDialog({
  title,
  secrets,
  onClose,
}: {
  title: string
  secrets: { label: string; value: string }[]
  onClose: () => void
}) {
  return (
    <Dialog open onClose={onClose} title={title}>
      <div className="space-y-4">
        <Alert tone="info">
          Copy this now. It is stored encrypted and will not be shown again.
        </Alert>
        {secrets.map((s) => (
          <Field key={s.label} label={s.label} htmlFor={`secret-${s.label}`}>
            <div className="flex gap-2">
              <Input id={`secret-${s.label}`} readOnly value={s.value} className="font-mono" />
              <Button
                variant="outline"
                onClick={() => void navigator.clipboard?.writeText(s.value)}
              >
                Copy
              </Button>
            </div>
          </Field>
        ))}
        <div className="flex justify-end">
          <Button onClick={onClose}>Done</Button>
        </div>
      </div>
    </Dialog>
  )
}

// ------------------------------------------------------------------ webhooks
function WebhookDialog({
  hook,
  onClose,
  onSecret,
}: {
  hook?: WebhookSubscription
  onClose: () => void
  onSecret: (s: string) => void
}) {
  const types = useEventTypes()
  const [name, setName] = useState(hook?.name ?? '')
  const [url, setUrl] = useState(hook?.target_url ?? '')
  const [events, setEvents] = useState<string[]>(hook?.event_types ?? ['*'])
  const save = useInvalidatingMutation(
    (body: unknown) =>
      hook
        ? api.put<WebhookSubscription & { secret?: string }>(
            `automation/webhooks/${hook.id}/`,
            body,
          )
        : api.post<WebhookSubscription & { secret?: string }>('automation/webhooks/', body),
    AUTOMATION_KEYS,
  )
  const all = events.includes('*')
  const toggle = (t: string) =>
    setEvents(
      events.includes(t) ? events.filter((x) => x !== t) : [...events.filter((x) => x !== '*'), t],
    )
  async function submit(e: FormEvent) {
    e.preventDefault()
    const res = await save.mutateAsync({
      name,
      target_url: url,
      event_types: events,
      is_active: hook?.is_active ?? true,
    })
    onClose()
    if (res.secret) onSecret(res.secret)
  }
  return (
    <Dialog open onClose={onClose} title={hook ? `Edit ${hook.name}` : 'New webhook'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <Field label="Name" htmlFor="wh-name" error={fieldError(save.error, 'name')}>
          <Input id="wh-name" required value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field
          label="Endpoint URL (for example your n8n webhook)"
          htmlFor="wh-url"
          error={fieldError(save.error, 'target_url')}
        >
          <Input
            id="wh-url"
            required
            type="url"
            placeholder="https://"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </Field>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">Events</legend>
          {fieldError(save.error, 'event_types') && (
            <p className="text-sm text-destructive">{fieldError(save.error, 'event_types')}</p>
          )}
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={all} onChange={() => setEvents(all ? [] : ['*'])} />
            All events
          </label>
          {!all &&
            types.data?.map((t) => (
              <label key={t.event_type} className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={events.includes(t.event_type)}
                  onChange={() => toggle(t.event_type)}
                />
                <span>
                  <span className="font-mono text-xs">{t.event_type}</span>
                  <span className="block text-xs text-muted-foreground">{t.description}</span>
                </span>
              </label>
            ))}
        </fieldset>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            Save webhook
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

export function WebhooksPage() {
  const hooks = useWebhooks()
  const [editing, setEditing] = useState<WebhookSubscription | 'new' | null>(null)
  const [secret, setSecret] = useState<string | null>(null)
  const [tested, setTested] = useState<WebhookDelivery | null>(null)
  const act = useInvalidatingMutation(
    async (v: { hook: WebhookSubscription; action: 'test' | 'rotate' | 'toggle' | 'delete' }) => {
      const base = `automation/webhooks/${v.hook.id}/`
      if (v.action === 'test') setTested(await api.post<WebhookDelivery>(`${base}test/`))
      if (v.action === 'rotate')
        setSecret((await api.post<{ secret: string }>(`${base}rotate-secret/`)).secret)
      if (v.action === 'toggle')
        await api.put(base, {
          name: v.hook.name,
          target_url: v.hook.target_url,
          event_types: v.hook.event_types,
          is_active: !v.hook.is_active,
        })
      if (v.action === 'delete') await api.delete(base)
    },
    AUTOMATION_KEYS,
  )
  return (
    <div className="space-y-4">
      <PageToolbar actions={<Button onClick={() => setEditing('new')}>New webhook</Button>}>
        <p className="max-w-3xl text-sm text-muted-foreground">
          SmartBiz sends each business event to these endpoints, signed with HMAC-SHA256 in the{' '}
          <code>X-SmartBiz-Signature</code> header. Failed deliveries are retried with back-off.
        </p>
      </PageToolbar>
      <ErrorAlert error={hooks.error ?? act.error} />
      {tested && (
        <Alert tone={tested.status === 'succeeded' ? 'success' : 'danger'}>
          Test event to {tested.subscription.name}: {tested.status}
          {tested.last_status_code ? ` (HTTP ${tested.last_status_code})` : ''}
          {tested.last_error ? `: ${tested.last_error}` : ''}
        </Alert>
      )}
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th>Endpoint</Th>
            <Th>Events</Th>
            <Th>Deliveries</Th>
            <Th>Status</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {hooks.data?.map((h) => (
            <tr key={h.id}>
              <Td>{h.name}</Td>
              <Td className="max-w-56 truncate font-mono text-xs">{h.target_url}</Td>
              <Td className="text-xs">
                {h.event_types.includes('*') ? 'All events' : h.event_types.join(', ')}
              </Td>
              <Td className="text-xs">
                {h.stats.succeeded} ok · {h.stats.retrying} retrying · {h.stats.dead} failed
              </Td>
              <Td>
                <Badge tone={h.is_active ? 'success' : 'neutral'}>
                  {h.is_active ? 'Active' : 'Paused'}
                </Badge>
                {h.disabled_reason && (
                  <span className="block text-xs text-muted-foreground">{h.disabled_reason}</span>
                )}
              </Td>
              <Td className="whitespace-nowrap text-right">
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={act.isPending}
                  onClick={() => act.mutate({ hook: h, action: 'test' })}
                >
                  Send test
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setEditing(h)}>
                  Edit
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => act.mutate({ hook: h, action: 'toggle' })}
                >
                  {h.is_active ? 'Pause' : 'Resume'}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => act.mutate({ hook: h, action: 'rotate' })}
                >
                  New secret
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => act.mutate({ hook: h, action: 'delete' })}
                >
                  Delete
                </Button>
              </Td>
            </tr>
          ))}
          {hooks.data?.length === 0 && <EmptyRow cols={6}>No webhooks yet.</EmptyRow>}
        </tbody>
      </Table>
      {editing && (
        <WebhookDialog
          hook={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
          onSecret={setSecret}
        />
      )}
      {secret && (
        <SecretDialog
          title="Webhook signing secret"
          secrets={[{ label: 'Signing secret', value: secret }]}
          onClose={() => setSecret(null)}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ logs
export function WebhookDeliveriesPage() {
  const { can } = useAuth()
  const when = useDateTime()
  const [status, setStatus] = useState('')
  const [pageNo, setPageNo] = useState(1)
  const list = useDeliveries({ status, page: pageNo })
  const retry = useInvalidatingMutation(
    (id: string) => api.post(`automation/deliveries/${id}/retry/`),
    AUTOMATION_KEYS,
  )
  return (
    <div className="space-y-4">
      <PageToolbar>
        <Field label="Status" htmlFor="dl-status">
          <Select
            id="dl-status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setPageNo(1)
            }}
          >
            <option value="">All</option>
            <option value="succeeded">Succeeded</option>
            <option value="retrying">Retrying</option>
            <option value="dead">Failed</option>
            <option value="pending">Pending</option>
          </Select>
        </Field>
      </PageToolbar>
      <ErrorAlert error={list.error ?? retry.error} />
      <Table>
        <thead>
          <tr>
            <Th>Event</Th>
            <Th>Webhook</Th>
            <Th>Status</Th>
            <Th className="text-right">Attempts</Th>
            <Th>Last attempt</Th>
            <Th>Result</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {list.data?.results.map((d) => (
            <tr key={d.id}>
              <Td className="font-mono text-xs">{d.event.event_type}</Td>
              <Td>{d.subscription.name}</Td>
              <Td>
                <Badge tone={DELIVERY_TONE[d.status]}>{d.status}</Badge>
              </Td>
              <Td className="text-right tabular-nums">{d.attempt_count}</Td>
              <Td className="text-sm">{when(d.last_attempt_at)}</Td>
              <Td className="max-w-64 truncate text-xs">
                {d.last_status_code ? `HTTP ${d.last_status_code} ` : ''}
                {d.last_error}
                {d.status === 'retrying' && d.next_attempt_at && (
                  <span className="block text-muted-foreground">
                    next try {when(d.next_attempt_at)}
                  </span>
                )}
              </Td>
              <Td className="text-right">
                {can('automation.manage_webhooks') && d.status !== 'succeeded' && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={retry.isPending}
                    onClick={() => retry.mutate(d.id)}
                  >
                    Retry now
                  </Button>
                )}
              </Td>
            </tr>
          ))}
          {list.data?.results.length === 0 && <EmptyRow cols={7}>No deliveries yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={pageNo} count={list.data?.count ?? 0} pageSize={25} onPage={setPageNo} />
    </div>
  )
}

export function EventsPage() {
  const when = useDateTime()
  const [pageNo, setPageNo] = useState(1)
  const [open, setOpen] = useState<string | null>(null)
  const list = useOutboxEvents({ page: pageNo })
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        Every business event is written to the outbox in the same database transaction as the change
        itself, so no event is lost if a webhook endpoint is down.
      </p>
      <ErrorAlert error={list.error} />
      <Table>
        <thead>
          <tr>
            <Th>Event</Th>
            <Th>Occurred</Th>
            <Th>Status</Th>
            <Th className="text-right">Deliveries</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {list.data?.results.map((e) => (
            <Fragment key={e.id}>
              <tr>
                <Td className="font-mono text-xs">{e.event_type}</Td>
                <Td className="text-sm">{when(e.occurred_at)}</Td>
                <Td>
                  <Badge tone={e.status === 'dispatched' ? 'success' : 'neutral'}>{e.status}</Badge>
                </Td>
                <Td className="text-right tabular-nums">{e.delivery_count}</Td>
                <Td className="text-right">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setOpen(open === e.id ? null : e.id)}
                  >
                    {open === e.id ? 'Hide' : 'Payload'}
                  </Button>
                </Td>
              </tr>
              {open === e.id && (
                <tr>
                  <Td colSpan={5}>
                    <pre className="max-h-64 overflow-auto rounded bg-muted p-3 text-xs">
                      {JSON.stringify(e.payload, null, 2)}
                    </pre>
                  </Td>
                </tr>
              )}
            </Fragment>
          ))}
          {list.data?.results.length === 0 && <EmptyRow cols={5}>No events yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={pageNo} count={list.data?.count ?? 0} pageSize={25} onPage={setPageNo} />
    </div>
  )
}

export function InboundEventsPage() {
  const when = useDateTime()
  const [pageNo, setPageNo] = useState(1)
  const list = useInboundEvents({ page: pageNo })
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        Calls made by n8n (or other tools) with an API key. Each call carries an Idempotency-Key, so
        a retried call is answered from this log instead of running twice.
      </p>
      <ErrorAlert error={list.error} />
      <Table>
        <thead>
          <tr>
            <Th>Received</Th>
            <Th>Action</Th>
            <Th>API key</Th>
            <Th>Status</Th>
            <Th>Result</Th>
          </tr>
        </thead>
        <tbody>
          {list.data?.results.map((e) => (
            <tr key={e.id}>
              <Td className="text-sm">{when(e.received_at)}</Td>
              <Td className="font-mono text-xs">{e.action}</Td>
              <Td className="text-sm">{e.api_key?.name}</Td>
              <Td>
                <Badge
                  tone={
                    e.status === 'processed'
                      ? 'success'
                      : e.status === 'received'
                        ? 'neutral'
                        : 'danger'
                  }
                >
                  {e.status}
                </Badge>
              </Td>
              <Td className="max-w-64 truncate text-xs">
                {e.response_status ? `HTTP ${e.response_status} ` : ''}
                {e.error}
              </Td>
            </tr>
          ))}
          {list.data?.results.length === 0 && <EmptyRow cols={5}>No inbound calls yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={pageNo} count={list.data?.count ?? 0} pageSize={25} onPage={setPageNo} />
    </div>
  )
}

// ------------------------------------------------------------------ API keys
function ApiKeyDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (k: ApiKeyCreated) => void
}) {
  const { can } = useAuth()
  const catalogue = usePermissionCatalogue()
  const [name, setName] = useState('n8n')
  const [codes, setCodes] = useState<string[]>([])
  const [ips, setIps] = useState('')
  const [expires, setExpires] = useState('')
  const create = useInvalidatingMutation(
    (body: unknown) => api.post<ApiKeyCreated>('automation/api-keys/', body),
    AUTOMATION_KEYS,
  )
  // A key can never hold more than its creator: only offer codes you have.
  const grantable = (catalogue.data ?? []).filter((p) => can(p.code))
  async function submit(e: FormEvent) {
    e.preventDefault()
    const key = await create.mutateAsync({
      name,
      permission_codes: codes,
      allowed_ips: ips
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
      expires_at: expires ? `${expires}T23:59:59Z` : null,
    })
    onClose()
    onCreated(key)
  }
  return (
    <Dialog open onClose={onClose} title="New API key">
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={create.error} />
        <Field label="Name" htmlFor="key-name" error={fieldError(create.error, 'name')}>
          <Input id="key-name" required value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">Permissions</legend>
          {fieldError(create.error, 'permission_codes') && (
            <p className="text-sm text-destructive">
              {fieldError(create.error, 'permission_codes')}
            </p>
          )}
          <div className="max-h-56 space-y-1 overflow-y-auto rounded border border-border p-2">
            {grantable.map((p) => (
              <label key={p.code} className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={codes.includes(p.code)}
                  onChange={() =>
                    setCodes(
                      codes.includes(p.code)
                        ? codes.filter((c) => c !== p.code)
                        : [...codes, p.code],
                    )
                  }
                />
                <span>
                  <span className="font-mono text-xs">{p.code}</span>
                  <span className="block text-xs text-muted-foreground">{p.description}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label="Allowed IPs (comma separated, optional)"
            htmlFor="key-ips"
            error={fieldError(create.error, 'allowed_ips')}
          >
            <Input id="key-ips" value={ips} onChange={(e) => setIps(e.target.value)} />
          </Field>
          <Field label="Expires on (optional)" htmlFor="key-expires">
            <Input
              id="key-expires"
              type="date"
              value={expires}
              onChange={(e) => setExpires(e.target.value)}
            />
          </Field>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending}>
            Create key
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

export function ApiKeysPage() {
  const when = useDateTime()
  const keys = useApiKeys()
  const [creating, setCreating] = useState(false)
  const [created, setCreated] = useState<ApiKeyCreated | null>(null)
  const revoke = useInvalidatingMutation(
    (id: string) => api.post(`automation/api-keys/${id}/revoke/`),
    AUTOMATION_KEYS,
  )
  return (
    <div className="space-y-4">
      <PageToolbar actions={<Button onClick={() => setCreating(true)}>New API key</Button>}>
        <p className="max-w-3xl text-sm text-muted-foreground">
          n8n uses an API key to read reports and call back into SmartBiz. Give each key only the
          permissions its workflows need.
        </p>
      </PageToolbar>
      <ErrorAlert error={keys.error ?? revoke.error} />
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th>Key prefix</Th>
            <Th>Permissions</Th>
            <Th>Last used</Th>
            <Th>Status</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {keys.data?.map((k) => (
            <tr key={k.id}>
              <Td>{k.name}</Td>
              <Td className="font-mono text-xs">{k.prefix}</Td>
              <Td className="max-w-72 text-xs">{k.permission_codes.join(', ')}</Td>
              <Td className="text-sm">{when(k.last_used_at)}</Td>
              <Td>
                <Badge tone={k.status === 'active' ? 'success' : 'neutral'}>{k.status}</Badge>
              </Td>
              <Td className="text-right">
                {k.status === 'active' && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={revoke.isPending}
                    onClick={() => revoke.mutate(k.id)}
                  >
                    Revoke
                  </Button>
                )}
              </Td>
            </tr>
          ))}
          {keys.data?.length === 0 && <EmptyRow cols={6}>No API keys yet.</EmptyRow>}
        </tbody>
      </Table>
      {creating && <ApiKeyDialog onClose={() => setCreating(false)} onCreated={setCreated} />}
      {created && (
        <SecretDialog
          title={`API key: ${created.name}`}
          secrets={[
            { label: 'API key', value: created.key },
            { label: 'Request signing secret', value: created.signing_secret },
          ]}
          onClose={() => setCreated(null)}
        />
      )}
    </div>
  )
}
