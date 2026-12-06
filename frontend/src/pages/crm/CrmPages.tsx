import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  LEAD_NEXT,
  OPEN_STAGES,
  crmKeys,
  useActivities,
  useCustomerSummary,
  useCustomers,
  useLeads,
  useOpportunities,
  type Activity,
  type Lead,
  type LeadStatus,
  type Opportunity,
  type Stage,
} from '@/features/crm/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'
import {
  ActivityDialog,
  ContactDialog,
  CustomerDialog,
  LeadDialog,
  OpportunityDialog,
} from './CrmDialogs'

const LEAD_TONE: Record<LeadStatus, 'neutral' | 'info' | 'success' | 'warning' | 'danger'> = {
  new: 'info',
  contacted: 'neutral',
  qualified: 'warning',
  converted: 'success',
  lost: 'danger',
}

function MineToggle({ value, onChange }: { value: boolean; onChange: (v: boolean) => void }) {
  const { can } = useAuth()
  if (!can('crm.view_all_records')) return null // reps only ever see their own anyway
  return (
    <label className="flex h-9 items-center gap-2 text-sm">
      <input type="checkbox" checked={value} onChange={(e) => onChange(e.target.checked)} />
      Only mine
    </label>
  )
}

export function CustomersPage() {
  const { can } = useAuth()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('active')
  const [page, setPage] = useState(1)
  const [creating, setCreating] = useState(false)
  const customers = useCustomers({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('crm.manage_customer') && (
            <Button onClick={() => setCreating(true)}>New customer</Button>
          )
        }
      >
        <Input
          aria-label="Search customers"
          placeholder="Name, code, email or phone"
          className="w-64"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(1)
          }}
        />
        <Select
          aria-label="Status"
          className="w-36"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="active">Active</option>
          <option value="archived">Archived</option>
          <option value="all">All</option>
        </Select>
      </PageToolbar>
      <ErrorAlert error={customers.error} />
      <Table>
        <thead>
          <tr>
            <Th>Code</Th>
            <Th>Name</Th>
            <Th>Email</Th>
            <Th>Phone</Th>
            <Th>Owner</Th>
          </tr>
        </thead>
        <tbody>
          {customers.data?.results.map((c) => (
            <tr
              key={c.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/crm/customers/${c.id}`)}
            >
              <Td className="font-mono text-xs">{c.code}</Td>
              <Td>
                <Link
                  to={`/crm/customers/${c.id}`}
                  className="font-medium"
                  onClick={(e) => e.stopPropagation()}
                >
                  {c.name}
                </Link>
                {!c.is_active && (
                  <Badge className="ml-2" tone="neutral">
                    archived
                  </Badge>
                )}
              </Td>
              <Td className="text-sm">{c.email}</Td>
              <Td className="text-sm">{c.phone}</Td>
              <Td className="text-sm text-muted-foreground">{c.owner_detail?.full_name ?? ''}</Td>
            </tr>
          ))}
          {customers.data?.results.length === 0 && (
            <EmptyRow cols={5}>No customers found.</EmptyRow>
          )}
        </tbody>
      </Table>
      <Pager page={page} count={customers.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {creating && (
        <CustomerDialog
          onClose={() => setCreating(false)}
          onSaved={(c) => navigate(`/crm/customers/${c.id}`)}
        />
      )}
    </div>
  )
}

export function CustomerDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const summary = useCustomerSummary(id)
  const [dialog, setDialog] = useState<'edit' | 'contact' | 'opportunity' | 'activity' | null>(null)
  const toggle = useInvalidatingMutation(
    (active: boolean) => api.post(`crm/customers/${id}/${active ? 'restore' : 'archive'}/`),
    [crmKeys.all],
  )
  const s = summary.data
  if (summary.error) return <ErrorAlert error={summary.error} />
  if (!s) return <p className="text-sm text-muted-foreground">Loading…</p>
  const c = s.customer
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/crm/customers" className="text-sm text-muted-foreground">
            ← Customers
          </Link>
          <h2 className="text-xl font-semibold">
            {c.name}{' '}
            <span className="font-mono text-sm font-normal text-muted-foreground">{c.code}</span>
          </h2>
          <p className="text-sm text-muted-foreground">
            {[c.email, c.phone, c.tax_id && `Tax ID ${c.tax_id}`].filter(Boolean).join(' · ')}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {can('crm.manage_activity') && (
            <Button variant="outline" onClick={() => setDialog('activity')}>
              Log activity
            </Button>
          )}
          {can('crm.manage_opportunity') && c.is_active && (
            <Button variant="outline" onClick={() => setDialog('opportunity')}>
              New opportunity
            </Button>
          )}
          {can('crm.manage_customer') && (
            <>
              <Button variant="outline" onClick={() => setDialog('edit')}>
                Edit
              </Button>
              <Button variant="ghost" onClick={() => toggle.mutate(!c.is_active)}>
                {c.is_active ? 'Archive' : 'Restore'}
              </Button>
            </>
          )}
        </div>
      </div>
      <ErrorAlert error={toggle.error} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader>
            <CardDescription>Open pipeline ({s.open_pipeline.count})</CardDescription>
            <CardTitle className="text-xl tabular-nums">
              {fmt.money(s.open_pipeline.value)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>Won ({s.won.count})</CardDescription>
            <CardTitle className="text-xl tabular-nums">{fmt.money(s.won.value)}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>Payment terms</CardDescription>
            <CardTitle className="text-xl">
              {c.payment_terms_days ? `${c.payment_terms_days} days` : 'On receipt'}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>Credit limit</CardDescription>
            <CardTitle className="text-xl tabular-nums">
              {Number(c.credit_limit) ? fmt.money(c.credit_limit) : 'None'}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>
      <p className="text-xs text-muted-foreground">
        Orders, invoices and payments for this customer are in the Sales module.
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Contacts</CardTitle>
            {can('crm.manage_customer') && (
              <Button size="sm" variant="outline" onClick={() => setDialog('contact')}>
                Add
              </Button>
            )}
          </CardHeader>
          <CardContent className="space-y-2">
            {s.contacts.map((ct) => (
              <div key={ct.id} className="text-sm">
                <span className="font-medium">
                  {ct.first_name} {ct.last_name}
                </span>
                {ct.is_primary && (
                  <Badge className="ml-2" tone="info">
                    primary
                  </Badge>
                )}
                <div className="text-xs text-muted-foreground">
                  {[ct.job_title, ct.email, ct.phone].filter(Boolean).join(' · ')}
                </div>
              </div>
            ))}
            {s.contacts.length === 0 && (
              <p className="text-sm text-muted-foreground">No contacts yet.</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Opportunities</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {s.opportunities.map((o) => (
              <div key={o.id} className="flex justify-between text-sm">
                <span>
                  {o.name}{' '}
                  <Badge
                    tone={o.stage === 'won' ? 'success' : o.stage === 'lost' ? 'danger' : 'neutral'}
                  >
                    {o.stage}
                  </Badge>
                </span>
                <span className="tabular-nums">{fmt.money(o.expected_value)}</span>
              </div>
            ))}
            {s.opportunities.length === 0 && (
              <p className="text-sm text-muted-foreground">None yet.</p>
            )}
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Activity</CardTitle>
        </CardHeader>
        <CardContent>
          <ActivityList items={s.activities} />
        </CardContent>
      </Card>
      {dialog === 'edit' && <CustomerDialog customer={c} onClose={() => setDialog(null)} />}
      {dialog === 'contact' && <ContactDialog customerId={c.id} onClose={() => setDialog(null)} />}
      {dialog === 'opportunity' && (
        <OpportunityDialog customerId={c.id} onClose={() => setDialog(null)} />
      )}
      {dialog === 'activity' && (
        <ActivityDialog
          related={{ type: 'customer', id: c.id, label: c.name }}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}

function ActivityList({ items }: { items: Activity[] }) {
  const fmt = useFormat()
  const { can } = useAuth()
  const done = useInvalidatingMutation(
    (a: Activity) => api.patch(`crm/activities/${a.id}/`, { is_done: !a.is_done }),
    [crmKeys.all],
  )
  if (items.length === 0) return <p className="text-sm text-muted-foreground">No activity yet.</p>
  return (
    <ul className="divide-y divide-border">
      {items.map((a) => (
        <li key={a.id} className="flex items-start gap-3 py-2 text-sm">
          <input
            type="checkbox"
            aria-label={`Done: ${a.subject}`}
            className="mt-1"
            checked={a.is_done}
            disabled={!can('crm.manage_activity')}
            onChange={() => done.mutate(a)}
          />
          <div className="flex-1">
            <span className={a.is_done ? 'text-muted-foreground line-through' : 'font-medium'}>
              {a.subject}
            </span>{' '}
            <Badge>{a.activity_type}</Badge>
            {a.body && <p className="text-xs text-muted-foreground">{a.body}</p>}
          </div>
          <div className="whitespace-nowrap text-right text-xs text-muted-foreground">
            {a.due_at ? `Due ${fmt.date(a.due_at)}` : fmt.date(a.created_at)}
            <div>{a.owner_detail?.full_name}</div>
          </div>
        </li>
      ))}
    </ul>
  )
}

export function LeadsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [mine, setMine] = useState(false)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<Lead | 'new' | null>(null)
  const [converting, setConverting] = useState<Lead | null>(null)
  const leads = useLeads({ status, search, page, owner: mine ? 'me' : '' })
  const move = useInvalidatingMutation(
    (v: { lead: Lead; status: LeadStatus }) =>
      api.patch(`crm/leads/${v.lead.id}/`, { status: v.status }),
    [crmKeys.all],
  )
  const convert = useInvalidatingMutation(
    (v: { lead: Lead; create_opportunity: boolean }) =>
      api.post<{ customer: { id: string } }>(`crm/leads/${v.lead.id}/convert/`, {
        create_opportunity: v.create_opportunity,
      }),
    [crmKeys.all],
  )
  const manage = can('crm.manage_lead')
  return (
    <div className="space-y-4">
      <PageToolbar actions={manage && <Button onClick={() => setEditing('new')}>New lead</Button>}>
        <Input
          aria-label="Search leads"
          placeholder="Search"
          className="w-56"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Select
          aria-label="Status"
          className="w-36"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">Any status</option>
          {(Object.keys(LEAD_TONE) as LeadStatus[]).map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <MineToggle value={mine} onChange={setMine} />
      </PageToolbar>
      <ErrorAlert error={leads.error ?? move.error} />
      <Table>
        <thead>
          <tr>
            <Th>Lead</Th>
            <Th>Contact</Th>
            <Th>Status</Th>
            <Th className="text-right">Est. value</Th>
            <Th>Owner</Th>
            <Th className="text-right">Actions</Th>
          </tr>
        </thead>
        <tbody>
          {leads.data?.results.map((l) => (
            <tr key={l.id}>
              <Td>
                <span className="font-medium">{l.title}</span>
                <div className="text-xs text-muted-foreground">
                  {[l.company_name, l.source].filter(Boolean).join(' · ')}
                </div>
              </Td>
              <Td className="text-sm">
                {l.contact_name}
                <div className="text-xs text-muted-foreground">{l.email || l.phone}</div>
              </Td>
              <Td>
                <Badge tone={LEAD_TONE[l.status]}>{l.status}</Badge>
                {l.converted_customer && (
                  <div className="text-xs">
                    <Link to={`/crm/customers/${l.converted_customer.id}`}>
                      {l.converted_customer.code}
                    </Link>
                  </div>
                )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(l.estimated_value)}</Td>
              <Td className="text-sm text-muted-foreground">{l.owner_detail?.full_name}</Td>
              <Td className="whitespace-nowrap text-right">
                {manage && LEAD_NEXT[l.status].length > 0 && (
                  <Select
                    aria-label={`Move ${l.title}`}
                    className="inline-block h-8 w-32 text-xs"
                    value=""
                    onChange={(e) => move.mutate({ lead: l, status: e.target.value as LeadStatus })}
                  >
                    <option value="">Move to…</option>
                    {LEAD_NEXT[l.status].map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </Select>
                )}
                {can('crm.convert_lead') && l.status !== 'converted' && l.status !== 'lost' && (
                  <Button size="sm" variant="ghost" onClick={() => setConverting(l)}>
                    Convert
                  </Button>
                )}
                {manage && l.status !== 'converted' && (
                  <Button size="sm" variant="ghost" onClick={() => setEditing(l)}>
                    Edit
                  </Button>
                )}
              </Td>
            </tr>
          ))}
          {leads.data?.results.length === 0 && <EmptyRow cols={6}>No leads.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={leads.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {editing && (
        <LeadDialog
          lead={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {converting && (
        <Dialog open onClose={() => setConverting(null)} title={`Convert “${converting.title}”`}>
          <div className="space-y-4 text-sm">
            <p>
              This creates a customer
              {converting.company_name ? ` “${converting.company_name}”` : ''}
              {converting.contact_name ? ` with ${converting.contact_name} as primary contact` : ''}
              , and an opportunity worth {fmt.money(converting.estimated_value)}. The lead becomes
              read-only.
            </p>
            <ErrorAlert error={convert.error} />
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConverting(null)}>
                Cancel
              </Button>
              <Button
                variant="outline"
                disabled={convert.isPending}
                onClick={keepOpenOnError(async () => {
                  const r = await convert.mutateAsync({
                    lead: converting,
                    create_opportunity: false,
                  })
                  setConverting(null)
                  navigate(`/crm/customers/${r.customer.id}`)
                })}
              >
                Customer only
              </Button>
              <Button
                disabled={convert.isPending}
                onClick={keepOpenOnError(async () => {
                  const r = await convert.mutateAsync({
                    lead: converting,
                    create_opportunity: true,
                  })
                  setConverting(null)
                  navigate(`/crm/customers/${r.customer.id}`)
                })}
              >
                Convert with opportunity
              </Button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  )
}

const STAGE_LABEL: Record<Stage, string> = {
  prospecting: 'Prospecting',
  proposal: 'Proposal',
  negotiation: 'Negotiation',
  won: 'Won',
  lost: 'Lost',
}

export function OpportunitiesPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const [mine, setMine] = useState(false)
  const [creating, setCreating] = useState(false)
  const [losing, setLosing] = useState<Opportunity | null>(null)
  const [reason, setReason] = useState('')
  const open = useOpportunities({ stage: 'open', page_size: 100, owner: mine ? 'me' : '' })
  const closed = useOpportunities({ stage: 'won', page_size: 10, owner: mine ? 'me' : '' })
  const manage = can('crm.manage_opportunity')
  const act = useInvalidatingMutation(
    (v: {
      o: Opportunity
      action: 'mark-won' | 'mark-lost' | 'stage'
      stage?: Stage
      reason?: string
    }) =>
      v.action === 'stage'
        ? api.patch(`crm/opportunities/${v.o.id}/`, { stage: v.stage })
        : api.post(
            `crm/opportunities/${v.o.id}/${v.action}/`,
            v.reason ? { reason: v.reason } : {},
          ),
    [crmKeys.all],
  )
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={manage && <Button onClick={() => setCreating(true)}>New opportunity</Button>}
      >
        <MineToggle value={mine} onChange={setMine} />
      </PageToolbar>
      <ErrorAlert error={open.error ?? act.error} />
      <div className="grid gap-4 md:grid-cols-3">
        {OPEN_STAGES.map((stage) => {
          const items = open.data?.results.filter((o) => o.stage === stage) ?? []
          const total = items.reduce((t, o) => t + Number(o.expected_value), 0)
          return (
            <section
              key={stage}
              className="space-y-2 rounded-lg bg-muted/40 p-3"
              aria-label={STAGE_LABEL[stage]}
            >
              <div className="flex items-baseline justify-between">
                <h2 className="font-semibold">{STAGE_LABEL[stage]}</h2>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {items.length} · {fmt.money(total.toFixed(2))}
                </span>
              </div>
              {items.map((o) => {
                const i = OPEN_STAGES.indexOf(o.stage)
                return (
                  <Card key={o.id}>
                    <CardContent className="space-y-2 p-3">
                      <div>
                        <div className="font-medium">{o.name}</div>
                        <Link
                          to={`/crm/customers/${o.customer}`}
                          className="text-xs text-muted-foreground"
                        >
                          {o.customer_name}
                        </Link>
                      </div>
                      <div className="flex justify-between text-sm tabular-nums">
                        <span>{fmt.money(o.expected_value)}</span>
                        <span className="text-muted-foreground">{o.probability}%</span>
                      </div>
                      {o.expected_close_date && (
                        <div className="text-xs text-muted-foreground">
                          Close {fmt.date(o.expected_close_date)}
                        </div>
                      )}
                      {manage && (
                        <div className="flex flex-wrap gap-1">
                          {i > 0 && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() =>
                                act.mutate({ o, action: 'stage', stage: OPEN_STAGES[i - 1] })
                              }
                            >
                              ←
                            </Button>
                          )}
                          {i < OPEN_STAGES.length - 1 && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() =>
                                act.mutate({ o, action: 'stage', stage: OPEN_STAGES[i + 1] })
                              }
                            >
                              →
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => act.mutate({ o, action: 'mark-won' })}
                          >
                            Won
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              setReason('')
                              setLosing(o)
                            }}
                          >
                            Lost
                          </Button>
                        </div>
                      )}
                    </CardContent>
                  </Card>
                )
              })}
              {items.length === 0 && <p className="text-xs text-muted-foreground">Nothing here.</p>}
            </section>
          )
        })}
      </div>
      {(closed.data?.results.length ?? 0) > 0 && (
        <section className="space-y-2">
          <h2 className="font-semibold">Recently won</h2>
          <Table>
            <tbody>
              {closed.data?.results.map((o) => (
                <tr key={o.id}>
                  <Td>{o.name}</Td>
                  <Td>{o.customer_name}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(o.expected_value)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </section>
      )}
      {creating && <OpportunityDialog onClose={() => setCreating(false)} />}
      {losing && (
        <Dialog open onClose={() => setLosing(null)} title={`Mark “${losing.name}” as lost`}>
          <form
            className="space-y-4"
            onSubmit={keepOpenOnError(async (e) => {
              e.preventDefault()
              await act.mutateAsync({ o: losing, action: 'mark-lost', reason })
              setLosing(null)
            })}
          >
            <Field label="Why was it lost?" htmlFor="lost-reason">
              <Input id="lost-reason" value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setLosing(null)}>
                Cancel
              </Button>
              <Button type="submit">Mark lost</Button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  )
}

export function ActivitiesPage() {
  const [done, setDone] = useState('false')
  const [mine, setMine] = useState(true)
  const [page, setPage] = useState(1)
  const activities = useActivities({ is_done: done, page, owner: mine ? 'me' : '' })
  return (
    <div className="space-y-4">
      <PageToolbar>
        <Select
          aria-label="Show"
          className="w-40"
          value={done}
          onChange={(e) => setDone(e.target.value)}
        >
          <option value="false">To do</option>
          <option value="true">Done</option>
          <option value="">All</option>
        </Select>
        <MineToggle value={mine} onChange={setMine} />
      </PageToolbar>
      <ErrorAlert error={activities.error} />
      <Card>
        <CardContent className="pt-4">
          <ActivityList items={activities.data?.results ?? []} />
        </CardContent>
      </Card>
      <Pager page={page} count={activities.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}
