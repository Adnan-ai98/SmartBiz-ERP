/** Projects (PRJ-01..05): project list, Kanban board, members, my tasks and time entries. */
import { useState, type DragEvent, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { useCustomers } from '@/features/crm/api'
import {
  PRIORITIES,
  PROJECT_STATUSES,
  PROJECTS_CHANGED,
  TASK_COLUMNS,
  useBoard,
  usePeople,
  useProject,
  useProjectMembers,
  useProjects,
  useTasks,
  useTimeEntries,
  type Priority,
  type ProjectDetail,
  type Task,
  type TaskStatus,
} from '@/features/projects/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'
import { cn } from '@/lib/utils'

const label = (s: string) => s.replace('_', ' ')

const STATUS_TONE: Record<string, 'neutral' | 'info' | 'success' | 'warning' | 'danger'> = {
  planned: 'neutral',
  active: 'info',
  on_hold: 'warning',
  completed: 'success',
  cancelled: 'danger',
}
const PRIORITY_TONE: Record<Priority, 'neutral' | 'info' | 'warning' | 'danger'> = {
  low: 'neutral',
  medium: 'info',
  high: 'warning',
  urgent: 'danger',
}

function FormDialog({
  title,
  error,
  pending,
  submitLabel,
  onClose,
  onSubmit,
  children,
}: {
  title: string
  error: unknown
  pending: boolean
  submitLabel: string
  onClose: () => void
  onSubmit: () => Promise<unknown>
  children: ReactNode
}) {
  async function submit(e: FormEvent) {
    e.preventDefault()
    await onSubmit()
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={title}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={error} />
        {children}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

// ------------------------------------------------------------------ projects list
export function ProjectsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [creating, setCreating] = useState(false)
  const projects = useProjects({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('projects.manage_project') && (
            <Button onClick={() => setCreating(true)}>New project</Button>
          )
        }
      >
        <Input
          aria-label="Search projects"
          placeholder="Code or name"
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
          <option value="">All statuses</option>
          {PROJECT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {label(s)}
            </option>
          ))}
        </Select>
      </PageToolbar>
      <ErrorAlert error={projects.error} />
      <Table>
        <thead>
          <tr>
            <Th>Code</Th>
            <Th>Name</Th>
            <Th>Customer</Th>
            <Th>Manager</Th>
            <Th>Dates</Th>
            <Th>Status</Th>
            <Th className="text-right">Budget</Th>
          </tr>
        </thead>
        <tbody>
          {projects.data?.results.map((p) => (
            <tr
              key={p.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/projects/all/${p.id}`)}
            >
              <Td className="font-mono text-xs">
                <Link to={`/projects/all/${p.id}`} onClick={(e) => e.stopPropagation()}>
                  {p.code}
                </Link>
              </Td>
              <Td>
                {p.name}
                {p.visibility === 'members' && (
                  <Badge className="ml-2" tone="neutral">
                    private
                  </Badge>
                )}
              </Td>
              <Td>{p.customer?.name ?? '—'}</Td>
              <Td>{p.manager?.full_name ?? '—'}</Td>
              <Td className="text-sm">
                {p.start_date ? fmt.date(p.start_date) : '—'} →{' '}
                {p.end_date ? fmt.date(p.end_date) : '—'}
              </Td>
              <Td>
                <Badge tone={STATUS_TONE[p.status]}>{label(p.status)}</Badge>
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(p.budget)}</Td>
            </tr>
          ))}
          {projects.data?.results.length === 0 && (
            <EmptyRow cols={7}>No projects you can see yet.</EmptyRow>
          )}
        </tbody>
      </Table>
      <Pager page={page} count={projects.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {creating && (
        <ProjectDialog
          onClose={() => setCreating(false)}
          onSaved={(p) => navigate(`/projects/all/${p.id}`)}
        />
      )}
    </div>
  )
}

function ProjectDialog({
  project,
  onClose,
  onSaved,
}: {
  project?: ProjectDetail
  onClose: () => void
  onSaved?: (p: ProjectDetail) => void
}) {
  const customers = useCustomers({ status: 'active', page_size: 100 })
  const people = usePeople()
  const [f, setF] = useState({
    code: project?.code ?? '',
    name: project?.name ?? '',
    description: project?.description ?? '',
    customer: project?.customer?.id ?? '',
    manager: project?.manager?.id ?? '',
    status: project?.status ?? 'planned',
    visibility: project?.visibility ?? 'organization',
    start_date: project?.start_date ?? '',
    end_date: project?.end_date ?? '',
    budget: project?.budget ?? '0',
  })
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF((x) => ({ ...x, [k]: e.target.value }))
  const save = useInvalidatingMutation(
    (body: Record<string, unknown>) =>
      project
        ? api.patch<ProjectDetail>(`projects/projects/${project.id}/`, body)
        : api.post<ProjectDetail>('projects/projects/', body),
    PROJECTS_CHANGED,
  )
  const err = (k: string) => fieldError(save.error, k)
  return (
    <FormDialog
      title={project ? 'Edit project' : 'New project'}
      error={save.error}
      pending={save.isPending}
      submitLabel={project ? 'Save' : 'Create project'}
      onClose={onClose}
      onSubmit={async () => {
        const saved = await save.mutateAsync({
          ...(project ? {} : { code: f.code }),
          name: f.name,
          description: f.description,
          customer: f.customer || null,
          ...(f.manager ? { manager: f.manager } : {}),
          status: f.status,
          visibility: f.visibility,
          start_date: f.start_date || null,
          end_date: f.end_date || null,
          budget: f.budget || '0',
        })
        onSaved?.(saved)
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" htmlFor="pj-name" error={err('name')}>
          <Input id="pj-name" required value={f.name} onChange={set('name')} />
        </Field>
        {!project && (
          <Field label="Code" htmlFor="pj-code" error={err('code')} hint="Leave empty to number it">
            <Input id="pj-code" value={f.code} onChange={set('code')} />
          </Field>
        )}
        <Field label="Customer" htmlFor="pj-cust">
          <Select id="pj-cust" value={f.customer} onChange={set('customer')}>
            <option value="">Internal project</option>
            {customers.data?.results.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Manager" htmlFor="pj-mgr" error={err('manager')}>
          <Select id="pj-mgr" value={f.manager} onChange={set('manager')}>
            <option value="">{project ? '—' : 'Me'}</option>
            {people.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.full_name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Status" htmlFor="pj-status">
          <Select id="pj-status" value={f.status} onChange={set('status')}>
            {PROJECT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Who can see it" htmlFor="pj-vis">
          <Select id="pj-vis" value={f.visibility} onChange={set('visibility')}>
            <option value="organization">Everyone with project access</option>
            <option value="members">Project members only</option>
          </Select>
        </Field>
        <Field label="Start date" htmlFor="pj-start">
          <Input id="pj-start" type="date" value={f.start_date} onChange={set('start_date')} />
        </Field>
        <Field label="End date" htmlFor="pj-end" error={err('end_date')}>
          <Input id="pj-end" type="date" value={f.end_date} onChange={set('end_date')} />
        </Field>
        <Field label="Budget" htmlFor="pj-budget" error={err('budget')}>
          <Input id="pj-budget" inputMode="decimal" value={f.budget} onChange={set('budget')} />
        </Field>
        <Field label="Description" htmlFor="pj-desc">
          <Input id="pj-desc" value={f.description} onChange={set('description')} />
        </Field>
      </div>
    </FormDialog>
  )
}

// ------------------------------------------------------------------ project detail + Kanban
export function ProjectDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const project = useProject(id)
  const [dialog, setDialog] = useState<'edit' | 'task' | 'members' | null>(null)
  const p = project.data
  if (project.error) return <ErrorAlert error={project.error} />
  if (!p) return <p className="text-sm text-muted-foreground">Loading…</p>
  const manage = can('projects.manage_project')
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <Link to="/projects/all" className="text-sm text-muted-foreground">
            ← Projects
          </Link>
          <h2 className="text-xl font-semibold">
            <span className="font-mono text-base text-muted-foreground">{p.code}</span> {p.name}{' '}
            <Badge tone={STATUS_TONE[p.status]}>{label(p.status)}</Badge>
          </h2>
          <p className="text-sm text-muted-foreground">
            {p.customer ? p.customer.name : 'Internal'} · Manager {p.manager?.full_name ?? '—'}
            {p.visibility === 'members' && ' · Private to members'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {p.can_edit_tasks && (
            <Button
              onClick={() => setDialog('task')}
              disabled={['completed', 'cancelled'].includes(p.status)}
            >
              New task
            </Button>
          )}
          <Button variant="outline" onClick={() => setDialog('members')}>
            Members
          </Button>
          {manage && (
            <Button variant="outline" onClick={() => setDialog('edit')}>
              Edit
            </Button>
          )}
        </div>
      </div>
      <dl className="grid gap-3 sm:grid-cols-4">
        <Stat label="Budget" value={fmt.money(p.budget)} />
        <Stat label="Tasks" value={String(p.summary.tasks_total)} />
        <Stat label="Done" value={String(p.summary.tasks_by_status.done ?? 0)} />
        <Stat label="Hours logged" value={fmt.qty(p.summary.hours_logged)} />
      </dl>
      {p.description && <p className="text-sm">{p.description}</p>}
      <KanbanBoard project={p} />
      {dialog === 'edit' && <ProjectDialog project={p} onClose={() => setDialog(null)} />}
      {dialog === 'task' && <TaskDialog project={p} onClose={() => setDialog(null)} />}
      {dialog === 'members' && (
        <MembersDialog project={p} manage={manage} onClose={() => setDialog(null)} />
      )}
    </div>
  )
}

function Stat({ label: l, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2">
      <dt className="text-xs text-muted-foreground">{l}</dt>
      <dd className="text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

function KanbanBoard({ project }: { project: ProjectDetail }) {
  const fmt = useFormat()
  const board = useBoard(project.id)
  const [dragging, setDragging] = useState<string | null>(null)
  const [over, setOver] = useState<TaskStatus | null>(null)
  const [editing, setEditing] = useState<Task | null>(null)
  const move = useInvalidatingMutation(
    ({ task, status, position }: { task: string; status: TaskStatus; position?: number }) =>
      api.post<Task>(`projects/tasks/${task}/move/`, { status, position }),
    PROJECTS_CHANGED,
  )
  const editable = project.can_edit_tasks && !['completed', 'cancelled'].includes(project.status)
  const tasks = board.data ?? []
  function drop(e: DragEvent, status: TaskStatus) {
    e.preventDefault()
    const id = dragging ?? e.dataTransfer.getData('text/plain')
    setDragging(null)
    setOver(null)
    if (id) move.mutate({ task: id, status })
  }
  return (
    <section aria-label="Task board" className="space-y-2">
      <ErrorAlert error={board.error ?? move.error} />
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {TASK_COLUMNS.map((col) => {
          const items = tasks.filter((t) => t.status === col.status)
          return (
            <div
              key={col.status}
              role="list"
              aria-label={col.label}
              onDragOver={(e) => {
                if (!editable) return
                e.preventDefault()
                setOver(col.status)
              }}
              onDragLeave={() => setOver(null)}
              onDrop={(e) => editable && drop(e, col.status)}
              className={cn(
                'min-h-40 space-y-2 rounded-lg border border-border bg-muted/40 p-2',
                over === col.status && 'ring-2 ring-primary',
              )}
            >
              <h3 className="flex items-center justify-between px-1 text-sm font-semibold">
                {col.label} <span className="text-muted-foreground">{items.length}</span>
              </h3>
              {items.map((t) => (
                <article
                  key={t.id}
                  role="listitem"
                  draggable={editable}
                  onDragStart={(e) => {
                    e.dataTransfer.setData('text/plain', t.id)
                    setDragging(t.id)
                  }}
                  className={cn(
                    'space-y-1 rounded-md border border-border bg-card p-2 text-sm shadow-sm',
                    editable && 'cursor-grab',
                  )}
                >
                  <button
                    className="text-left font-medium hover:underline"
                    onClick={() => setEditing(t)}
                    disabled={!editable}
                  >
                    {t.title}
                  </button>
                  <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                    <Badge tone={PRIORITY_TONE[t.priority]}>{t.priority}</Badge>
                    {t.assignee && <span>{t.assignee.full_name}</span>}
                    {t.due_date && <span>· due {fmt.date(t.due_date)}</span>}
                    {Number(t.hours_logged) > 0 && <span>· {fmt.qty(t.hours_logged)} h</span>}
                  </div>
                  {editable && (
                    <Select
                      aria-label={`Move ${t.title}`}
                      className="h-7 text-xs"
                      value={t.status}
                      onChange={(e) =>
                        move.mutate({ task: t.id, status: e.target.value as TaskStatus })
                      }
                    >
                      {TASK_COLUMNS.map((c) => (
                        <option key={c.status} value={c.status}>
                          {c.label}
                        </option>
                      ))}
                    </Select>
                  )}
                </article>
              ))}
            </div>
          )
        })}
      </div>
      {editable && (
        <p className="text-xs text-muted-foreground">
          Drag cards between columns, or use the menu on each card.
        </p>
      )}
      {editing && <TaskDialog project={project} task={editing} onClose={() => setEditing(null)} />}
    </section>
  )
}

function TaskDialog({
  project,
  task,
  onClose,
}: {
  project: ProjectDetail
  task?: Task
  onClose: () => void
}) {
  const members = useProjectMembers(project.id)
  const [f, setF] = useState({
    title: task?.title ?? '',
    description: task?.description ?? '',
    assignee: task?.assignee?.id ?? '',
    priority: task?.priority ?? 'medium',
    due_date: task?.due_date ?? '',
    status: task?.status ?? 'todo',
  })
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF((x) => ({ ...x, [k]: e.target.value }))
  const save = useInvalidatingMutation(
    (body: Record<string, unknown>) =>
      task
        ? api.patch(`projects/tasks/${task.id}/`, body)
        : api.post(`projects/projects/${project.id}/tasks/`, body),
    PROJECTS_CHANGED,
  )
  const remove = useInvalidatingMutation(
    () => api.delete(`projects/tasks/${task?.id}/`),
    PROJECTS_CHANGED,
  )
  return (
    <FormDialog
      title={task ? 'Edit task' : 'New task'}
      error={save.error ?? remove.error}
      pending={save.isPending}
      submitLabel={task ? 'Save' : 'Add task'}
      onClose={onClose}
      onSubmit={() =>
        save.mutateAsync({
          title: f.title,
          description: f.description,
          assignee: f.assignee || null,
          priority: f.priority,
          due_date: f.due_date || null,
          status: f.status,
        })
      }
    >
      <Field label="Title" htmlFor="tk-title" error={fieldError(save.error, 'title')}>
        <Input id="tk-title" required value={f.title} onChange={set('title')} />
      </Field>
      <Field label="Description" htmlFor="tk-desc">
        <Input id="tk-desc" value={f.description} onChange={set('description')} />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Assignee" htmlFor="tk-who" error={fieldError(save.error, 'assignee')}>
          <Select id="tk-who" value={f.assignee} onChange={set('assignee')}>
            <option value="">Unassigned</option>
            {members.data?.map((m) => (
              <option key={m.user.id} value={m.user.id}>
                {m.user.full_name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Priority" htmlFor="tk-prio">
          <Select id="tk-prio" value={f.priority} onChange={set('priority')}>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Due date" htmlFor="tk-due">
          <Input id="tk-due" type="date" value={f.due_date} onChange={set('due_date')} />
        </Field>
        <Field label="Column" htmlFor="tk-status">
          <Select id="tk-status" value={f.status} onChange={set('status')}>
            {TASK_COLUMNS.map((c) => (
              <option key={c.status} value={c.status}>
                {c.label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {task && (
        <Button
          variant="ghost"
          onClick={() => remove.mutate(undefined, { onSuccess: onClose })}
          disabled={remove.isPending}
        >
          Delete task
        </Button>
      )}
    </FormDialog>
  )
}

function MembersDialog({
  project,
  manage,
  onClose,
}: {
  project: ProjectDetail
  manage: boolean
  onClose: () => void
}) {
  const members = useProjectMembers(project.id)
  const people = usePeople(manage)
  const [user, setUser] = useState('')
  const add = useInvalidatingMutation(
    (u: string) => api.post(`projects/projects/${project.id}/members/`, { user: u }),
    PROJECTS_CHANGED,
  )
  const remove = useInvalidatingMutation(
    (u: string) => api.delete(`projects/projects/${project.id}/members/`, { query: { user: u } }),
    PROJECTS_CHANGED,
  )
  const current = new Set(members.data?.map((m) => m.user.id))
  return (
    <Dialog open onClose={onClose} title={`Members of ${project.code}`}>
      <div className="space-y-3">
        <ErrorAlert error={members.error ?? add.error ?? remove.error} />
        <ul className="divide-y divide-border text-sm">
          {members.data?.map((m) => (
            <li key={m.id} className="flex items-center justify-between py-2">
              <span>
                {m.user.full_name}{' '}
                <Badge tone={m.role === 'manager' ? 'info' : 'neutral'}>{m.role}</Badge>
              </span>
              {manage && m.role !== 'manager' && (
                <Button variant="ghost" size="sm" onClick={() => remove.mutate(m.user.id)}>
                  Remove
                </Button>
              )}
            </li>
          ))}
        </ul>
        {manage && (
          <div className="flex gap-2">
            <Select
              aria-label="Person to add"
              value={user}
              onChange={(e) => setUser(e.target.value)}
            >
              <option value="">Choose a person…</option>
              {people.data
                ?.filter((p) => !current.has(p.id))
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.full_name}
                  </option>
                ))}
            </Select>
            <Button
              disabled={!user || add.isPending}
              onClick={() => add.mutate(user, { onSuccess: () => setUser('') })}
            >
              Add
            </Button>
          </div>
        )}
      </div>
    </Dialog>
  )
}

// ------------------------------------------------------------------ my tasks
export function MyTasksPage() {
  const fmt = useFormat()
  const [status, setStatus] = useState('todo,in_progress,review')
  const tasks = useTasks({ assignee: 'me', status, page_size: 100 })
  return (
    <div className="space-y-4">
      <PageToolbar>
        <Select
          aria-label="Show"
          className="w-48"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="todo,in_progress,review">Open tasks</option>
          <option value="done">Done</option>
          <option value="">All</option>
        </Select>
      </PageToolbar>
      <ErrorAlert error={tasks.error} />
      <Table>
        <thead>
          <tr>
            <Th>Task</Th>
            <Th>Project</Th>
            <Th>Status</Th>
            <Th>Priority</Th>
            <Th>Due</Th>
            <Th className="text-right">Hours</Th>
          </tr>
        </thead>
        <tbody>
          {tasks.data?.results.map((t) => (
            <tr key={t.id}>
              <Td>{t.title}</Td>
              <Td>
                <Link to={`/projects/all/${t.project.id}`}>
                  <span className="font-mono text-xs">{t.project.code}</span> {t.project.name}
                </Link>
              </Td>
              <Td>{label(t.status)}</Td>
              <Td>
                <Badge tone={PRIORITY_TONE[t.priority]}>{t.priority}</Badge>
              </Td>
              <Td>{t.due_date ? fmt.date(t.due_date) : '—'}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(t.hours_logged)}</Td>
            </tr>
          ))}
          {tasks.data?.results.length === 0 && (
            <EmptyRow cols={6}>Nothing assigned to you here.</EmptyRow>
          )}
        </tbody>
      </Table>
    </div>
  )
}

// ------------------------------------------------------------------ time entries
export function TimeEntriesPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const [who, setWho] = useState('me')
  const [page, setPage] = useState(1)
  const [logging, setLogging] = useState(false)
  const all = can('projects.view_all_time')
  const entries = useTimeEntries({ page, ...(who === 'me' ? { user: 'me' } : {}) })
  const total = (entries.data?.results ?? []).reduce((s, e) => s + Number(e.hours), 0)
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('projects.log_time') && <Button onClick={() => setLogging(true)}>Log time</Button>
        }
      >
        {all && (
          <Select
            aria-label="Whose time"
            className="w-40"
            value={who}
            onChange={(e) => {
              setWho(e.target.value)
              setPage(1)
            }}
          >
            <option value="me">My time</option>
            <option value="all">Everyone</option>
          </Select>
        )}
      </PageToolbar>
      <ErrorAlert error={entries.error} />
      <Table>
        <thead>
          <tr>
            <Th>Date</Th>
            <Th>Project</Th>
            <Th>Task</Th>
            {who === 'all' && <Th>Person</Th>}
            <Th>Note</Th>
            <Th className="text-right">Hours</Th>
          </tr>
        </thead>
        <tbody>
          {entries.data?.results.map((e) => (
            <tr key={e.id}>
              <Td>{fmt.date(e.work_date)}</Td>
              <Td className="font-mono text-xs">{e.task.project.code}</Td>
              <Td>{e.task.title}</Td>
              {who === 'all' && <Td>{e.user.full_name}</Td>}
              <Td className="text-sm text-muted-foreground">{e.note}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(e.hours)}</Td>
            </tr>
          ))}
          {entries.data?.results.length === 0 && (
            <EmptyRow cols={who === 'all' ? 6 : 5}>No time logged yet.</EmptyRow>
          )}
        </tbody>
        {(entries.data?.results.length ?? 0) > 0 && (
          <tfoot>
            <tr>
              <Td colSpan={who === 'all' ? 5 : 4} className="font-semibold">
                Total on this page
              </Td>
              <Td className="text-right font-semibold tabular-nums">{fmt.qty(String(total))}</Td>
            </tr>
          </tfoot>
        )}
      </Table>
      <Pager page={page} count={entries.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {logging && <LogTimeDialog onClose={() => setLogging(false)} />}
    </div>
  )
}

function LogTimeDialog({ onClose }: { onClose: () => void }) {
  const { organization } = useAuth()
  const projects = useProjects({ mine: 1, status: 'planned,active,on_hold', page_size: 100 })
  const [project, setProject] = useState('')
  const board = useBoard(project)
  const [f, setF] = useState({
    task: '',
    work_date: todayIn(organization?.timezone),
    hours: '',
    note: '',
  })
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF((x) => ({ ...x, [k]: e.target.value }))
  const save = useInvalidatingMutation(
    (body: typeof f) => api.post('projects/time-entries/', body),
    PROJECTS_CHANGED,
  )
  return (
    <FormDialog
      title="Log time"
      error={save.error}
      pending={save.isPending}
      submitLabel="Log time"
      onClose={onClose}
      onSubmit={() => save.mutateAsync(f)}
    >
      <Field label="Project" htmlFor="te-project">
        <Select
          id="te-project"
          required
          value={project}
          onChange={(e) => {
            setProject(e.target.value)
            setF((x) => ({ ...x, task: '' }))
          }}
        >
          <option value="">Choose…</option>
          {projects.data?.results.map((p) => (
            <option key={p.id} value={p.id}>
              {p.code} {p.name}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Task" htmlFor="te-task" error={fieldError(save.error, 'task')}>
        <Select id="te-task" required value={f.task} onChange={set('task')} disabled={!project}>
          <option value="">Choose…</option>
          {board.data?.map((t) => (
            <option key={t.id} value={t.id}>
              {t.title}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Date" htmlFor="te-date" error={fieldError(save.error, 'work_date')}>
          <Input
            id="te-date"
            type="date"
            required
            value={f.work_date}
            onChange={set('work_date')}
          />
        </Field>
        <Field label="Hours" htmlFor="te-hours" error={fieldError(save.error, 'hours')}>
          <Input
            id="te-hours"
            inputMode="decimal"
            required
            placeholder="1.5"
            value={f.hours}
            onChange={set('hours')}
          />
        </Field>
      </div>
      <Field label="Note" htmlFor="te-note">
        <Input id="te-note" value={f.note} onChange={set('note')} />
      </Field>
    </FormDialog>
  )
}
