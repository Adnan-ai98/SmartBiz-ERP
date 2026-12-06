import { useState } from 'react'
import { ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuditLog } from '@/features/admin/api'
import { useAuth } from '@/features/auth/useAuth'
import { formatDate } from '@/lib/format'

const ENTITY_TYPES = ['', 'organization', 'membership', 'invitation', 'role']

function Changes({ changes }: { changes: Record<string, unknown> }) {
  const entries = Object.entries(changes)
  if (!entries.length) return <span className="text-muted-foreground">—</span>
  return (
    <ul className="space-y-0.5 text-xs">
      {entries.map(([k, v]) => {
        const d = v as { from?: unknown; to?: unknown }
        const isDiff = v && typeof v === 'object' && 'to' in (v as object)
        return (
          <li key={k}>
            <span className="font-medium">{k}</span>:{' '}
            {isDiff ? `${JSON.stringify(d.from)} → ${JSON.stringify(d.to)}` : JSON.stringify(v)}
          </li>
        )
      })}
    </ul>
  )
}

export function AuditLogPage() {
  const { organization } = useAuth()
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [draft, setDraft] = useState({
    actor: '',
    entity_type: '',
    action: '',
    date_from: '',
    date_to: '',
  })
  const log = useAuditLog(filters)
  const rows = log.data?.pages.flatMap((p) => p.results) ?? []

  return (
    <div className="space-y-4">
      <form
        className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6"
        onSubmit={(e) => {
          e.preventDefault()
          setFilters(Object.fromEntries(Object.entries(draft).filter(([, v]) => v)))
        }}
      >
        <Input
          placeholder="User email"
          aria-label="User email"
          value={draft.actor}
          onChange={(e) => setDraft({ ...draft, actor: e.target.value })}
        />
        <Select
          aria-label="Entity type"
          value={draft.entity_type}
          onChange={(e) => setDraft({ ...draft, entity_type: e.target.value })}
        >
          {ENTITY_TYPES.map((t) => (
            <option key={t} value={t}>
              {t || 'All entities'}
            </option>
          ))}
        </Select>
        <Input
          placeholder="Action (e.g. member.)"
          aria-label="Action"
          value={draft.action}
          onChange={(e) => setDraft({ ...draft, action: e.target.value })}
        />
        <Input
          type="date"
          aria-label="From date"
          value={draft.date_from}
          onChange={(e) => setDraft({ ...draft, date_from: e.target.value })}
        />
        <Input
          type="date"
          aria-label="To date"
          value={draft.date_to}
          onChange={(e) => setDraft({ ...draft, date_to: e.target.value })}
        />
        <Button type="submit" variant="outline">
          Filter
        </Button>
      </form>
      <ErrorAlert error={log.error} />
      <Table>
        <thead>
          <tr>
            <Th>When</Th>
            <Th>Who</Th>
            <Th>Action</Th>
            <Th>Entity</Th>
            <Th>Changes</Th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <Td className="whitespace-nowrap">
                {formatDate(r.created_at, organization?.locale ?? 'en', organization?.timezone)}
              </Td>
              <Td>
                {r.actor_email ?? <span className="text-muted-foreground">{r.actor_type}</span>}
              </Td>
              <Td>
                <code className="text-xs">{r.action}</code>
              </Td>
              <Td>
                <div>{r.entity_label || r.entity_type}</div>
                <div className="text-xs text-muted-foreground">{r.entity_type}</div>
              </Td>
              <Td>
                <Changes changes={r.changes} />
              </Td>
            </tr>
          ))}
          {!log.isPending && rows.length === 0 && (
            <tr>
              <Td colSpan={5} className="text-center text-muted-foreground">
                No entries.
              </Td>
            </tr>
          )}
        </tbody>
      </Table>
      {log.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => log.fetchNextPage()}
          disabled={log.isFetchingNextPage}
        >
          Load older entries
        </Button>
      )}
    </div>
  )
}
