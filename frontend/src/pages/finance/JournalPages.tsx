import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  financeKeys,
  useAccounts,
  useEntries,
  useEntry,
  type JournalEntry,
} from '@/features/finance/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { fieldError, todayIn } from '@/lib/errors'
import { centsToString, sumCents } from '@/lib/decimal'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

const JOURNALS = ['GEN', 'SAL', 'PUR', 'BNK', 'PAY', 'STK']

interface LineForm {
  account: string
  debit: string
  credit: string
  description: string
}

const blank = (): LineForm => ({ account: '', debit: '', credit: '', description: '' })

export function EntryEditor({ onClose }: { onClose: () => void }) {
  const { organization } = useAuth()
  const navigate = useNavigate()
  const fmt = useFormat()
  const accounts = useAccounts()
  const [head, setHead] = useState({
    journal: 'GEN',
    entry_date: todayIn(organization?.timezone),
    memo: '',
  })
  const [lines, setLines] = useState<LineForm[]>([blank(), blank()])
  const save = useInvalidatingMutation(
    async (post: boolean) => {
      const entry = await api.post<JournalEntry>('finance/journal-entries/', {
        ...head,
        lines: lines
          .filter((l) => l.account)
          .map((l) => ({ ...l, debit: l.debit || '0', credit: l.credit || '0' })),
      })
      return post ? api.post<JournalEntry>(`finance/journal-entries/${entry.id}/post/`) : entry
    },
    [financeKeys.all],
  )
  const debit = sumCents(lines.map((l) => l.debit))
  const credit = sumCents(lines.map((l) => l.credit))
  const balanced = debit === credit && debit > 0n
  const setLine = (i: number, patch: Partial<LineForm>) =>
    setLines(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)))

  async function submit(e: FormEvent, post: boolean) {
    e.preventDefault()
    const entry = await save.mutateAsync(post)
    onClose()
    navigate(`/finance/journal/${entry.id}`)
  }

  return (
    <Dialog open onClose={onClose} title="New journal entry">
      <form onSubmit={keepOpenOnError((e: FormEvent) => submit(e, true))} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Journal" htmlFor="je-j">
            <Select
              id="je-j"
              value={head.journal}
              onChange={(e) => setHead({ ...head, journal: e.target.value })}
            >
              {JOURNALS.map((j) => (
                <option key={j}>{j}</option>
              ))}
            </Select>
          </Field>
          <Field label="Date" htmlFor="je-d" error={fieldError(save.error, 'entry_date')}>
            <Input
              id="je-d"
              type="date"
              required
              value={head.entry_date}
              onChange={(e) => setHead({ ...head, entry_date: e.target.value })}
            />
          </Field>
          <Field label="Memo" htmlFor="je-m">
            <Input
              id="je-m"
              value={head.memo}
              onChange={(e) => setHead({ ...head, memo: e.target.value })}
            />
          </Field>
        </div>
        <div className="space-y-2">
          {lines.map((l, i) => (
            <div key={i} className="grid grid-cols-12 gap-2">
              <Select
                aria-label={`Line ${i + 1} account`}
                className="col-span-12 sm:col-span-5"
                value={l.account}
                onChange={(e) => setLine(i, { account: e.target.value })}
              >
                <option value="">Choose account…</option>
                {accounts.data
                  ?.filter((a) => a.is_active && a.is_postable)
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} · {a.name}
                    </option>
                  ))}
              </Select>
              <Input
                aria-label={`Line ${i + 1} debit`}
                placeholder="Debit"
                inputMode="decimal"
                className="col-span-5 sm:col-span-3 text-right"
                value={l.debit}
                onChange={(e) => setLine(i, { debit: e.target.value, credit: '' })}
              />
              <Input
                aria-label={`Line ${i + 1} credit`}
                placeholder="Credit"
                inputMode="decimal"
                className="col-span-5 sm:col-span-3 text-right"
                value={l.credit}
                onChange={(e) => setLine(i, { credit: e.target.value, debit: '' })}
              />
              <Button
                variant="ghost"
                size="icon"
                className="col-span-2 sm:col-span-1"
                aria-label={`Remove line ${i + 1}`}
                disabled={lines.length <= 2}
                onClick={() => setLines(lines.filter((_, j) => j !== i))}
              >
                ×
              </Button>
            </div>
          ))}
          <Button variant="outline" size="sm" onClick={() => setLines([...lines, blank()])}>
            Add line
          </Button>
        </div>
        <div className="flex justify-between rounded-md bg-muted/50 px-3 py-2 text-sm tabular-nums">
          <span>Debits {fmt.money(centsToString(debit))}</span>
          <span>Credits {fmt.money(centsToString(credit))}</span>
          <Badge tone={balanced ? 'success' : 'warning'}>
            {balanced ? 'Balanced' : `Off by ${fmt.money(centsToString(debit - credit))}`}
          </Badge>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="outline"
            disabled={save.isPending}
            onClick={keepOpenOnError((e: FormEvent) => submit(e, false))}
          >
            Save draft
          </Button>
          <Button type="submit" disabled={save.isPending || !balanced}>
            Post entry
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

export function JournalPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [status, setStatus] = useState('')
  const [journal, setJournal] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [creating, setCreating] = useState(false)
  const entries = useEntries({ status, journal, search, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('finance.create_journal_entry') && (
            <Button onClick={() => setCreating(true)}>New entry</Button>
          )
        }
      >
        <Input
          aria-label="Search entries"
          placeholder="Number or memo"
          className="w-56"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Select
          aria-label="Journal"
          className="w-32"
          value={journal}
          onChange={(e) => setJournal(e.target.value)}
        >
          <option value="">All journals</option>
          {JOURNALS.map((j) => (
            <option key={j}>{j}</option>
          ))}
        </Select>
        <Select
          aria-label="Status"
          className="w-32"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">Any status</option>
          <option value="posted">Posted</option>
          <option value="draft">Draft</option>
        </Select>
      </PageToolbar>
      <ErrorAlert error={entries.error} />
      <Table>
        <thead>
          <tr>
            <Th>Date</Th>
            <Th>Number</Th>
            <Th>Memo</Th>
            <Th>Source</Th>
            <Th>Status</Th>
            <Th className="text-right">Amount</Th>
          </tr>
        </thead>
        <tbody>
          {entries.data?.results.map((e) => (
            <tr
              key={e.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/finance/journal/${e.id}`)}
            >
              <Td className="whitespace-nowrap">{fmt.date(e.entry_date)}</Td>
              <Td className="font-mono text-xs">{e.number || '(draft)'}</Td>
              <Td>{e.memo}</Td>
              <Td className="text-xs text-muted-foreground">{e.source_type || 'manual'}</Td>
              <Td>
                <Badge tone={e.status === 'posted' ? 'success' : 'neutral'}>{e.status}</Badge>
                {e.reversed_by_entry && (
                  <Badge className="ml-1" tone="warning">
                    reversed
                  </Badge>
                )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(e.total)}</Td>
            </tr>
          ))}
          {entries.data?.results.length === 0 && <EmptyRow cols={6}>No entries.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={entries.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {creating && <EntryEditor onClose={() => setCreating(false)} />}
    </div>
  )
}

export function JournalEntryPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const entry = useEntry(id)
  const [reversing, setReversing] = useState(false)
  const [memo, setMemo] = useState('')
  const post = useInvalidatingMutation(
    () => api.post(`finance/journal-entries/${id}/post/`),
    [financeKeys.all],
  )
  const remove = useInvalidatingMutation(
    () => api.delete(`finance/journal-entries/${id}/`),
    [financeKeys.all],
  )
  const reverse = useInvalidatingMutation(
    () => api.post<JournalEntry>(`finance/journal-entries/${id}/reverse/`, { memo }),
    [financeKeys.all],
  )
  const e = entry.data
  if (entry.error) return <ErrorAlert error={entry.error} />
  if (!e) return <p className="text-sm text-muted-foreground">Loading…</p>
  const debit = sumCents(e.lines.map((l) => l.debit))

  return (
    <div className="space-y-4">
      <Link to="/finance/journal" className="text-sm text-muted-foreground">
        ← Journal
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">
            {e.number || 'Draft entry'}{' '}
            <Badge tone={e.status === 'posted' ? 'success' : 'neutral'}>{e.status}</Badge>
          </h2>
          <p className="text-sm text-muted-foreground">
            {e.journal} · {fmt.date(e.entry_date)} · {e.period} {e.memo && `· ${e.memo}`}
          </p>
          {e.posted_at && (
            <p className="text-xs text-muted-foreground">
              Posted {fmt.date(e.posted_at)} by {e.posted_by ?? 'system'}
              {e.source_type && ` · from ${e.source_type}`}
            </p>
          )}
        </div>
        <div className="flex gap-2">
          {e.status === 'draft' && can('finance.post_journal_entry') && (
            <Button onClick={() => post.mutate()} disabled={post.isPending}>
              Post
            </Button>
          )}
          {e.status === 'draft' && can('finance.create_journal_entry') && (
            <Button
              variant="ghost"
              onClick={keepOpenOnError(async () => {
                await remove.mutateAsync()
                navigate('/finance/journal')
              })}
            >
              Delete draft
            </Button>
          )}
          {e.status === 'posted' && !e.reversed_by_entry && can('finance.post_journal_entry') && (
            <Button variant="outline" onClick={() => setReversing(true)}>
              Reverse
            </Button>
          )}
        </div>
      </div>
      {e.reverses_entry && (
        <Alert tone="info">
          This entry reverses{' '}
          <Link to={`/finance/journal/${e.reverses_entry.id}`}>{e.reverses_entry.number}</Link>.
        </Alert>
      )}
      {e.reversed_by_entry && (
        <Alert tone="info">
          Reversed by{' '}
          <Link to={`/finance/journal/${e.reversed_by_entry.id}`}>
            {e.reversed_by_entry.number}
          </Link>
          .
        </Alert>
      )}
      <ErrorAlert error={post.error ?? remove.error} />
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Account</Th>
            <Th>Description</Th>
            <Th className="text-right">Debit</Th>
            <Th className="text-right">Credit</Th>
          </tr>
        </thead>
        <tbody>
          {e.lines.map((l) => (
            <tr key={l.id}>
              <Td className="text-xs text-muted-foreground">{l.line_no}</Td>
              <Td>
                <span className="font-mono text-xs">{l.account.code}</span> {l.account.name}
              </Td>
              <Td className="text-sm">{l.description}</Td>
              <Td className="text-right tabular-nums">
                {Number(l.debit) ? fmt.money(l.debit) : ''}
              </Td>
              <Td className="text-right tabular-nums">
                {Number(l.credit) ? fmt.money(l.credit) : ''}
              </Td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="font-semibold">
            <Td colSpan={3}>Total</Td>
            <Td className="text-right tabular-nums">{fmt.money(centsToString(debit))}</Td>
            <Td className="text-right tabular-nums">
              {fmt.money(centsToString(sumCents(e.lines.map((l) => l.credit))))}
            </Td>
          </tr>
        </tfoot>
      </Table>
      {reversing && (
        <Dialog open onClose={() => setReversing(false)} title={`Reverse ${e.number}`}>
          <form
            className="space-y-4"
            onSubmit={keepOpenOnError(async (ev) => {
              ev.preventDefault()
              const rev = await reverse.mutateAsync()
              setReversing(false)
              navigate(`/finance/journal/${rev.id}`)
            })}
          >
            <p className="text-sm text-muted-foreground">
              Posted entries are never edited. Reversing posts a mirror entry (debits and credits
              swapped) today, so the books show both the mistake and its correction.
            </p>
            <ErrorAlert error={reverse.error} />
            <Field label="Reason" htmlFor="rev-memo">
              <Input id="rev-memo" value={memo} onChange={(ev) => setMemo(ev.target.value)} />
            </Field>
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setReversing(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={reverse.isPending}>
                Post reversal
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  )
}
