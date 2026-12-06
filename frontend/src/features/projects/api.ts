import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export type ProjectStatus = 'planned' | 'active' | 'on_hold' | 'completed' | 'cancelled'
export type TaskStatus = 'todo' | 'in_progress' | 'review' | 'done'
export type Priority = 'low' | 'medium' | 'high' | 'urgent'

export const PROJECT_STATUSES: ProjectStatus[] = [
  'planned',
  'active',
  'on_hold',
  'completed',
  'cancelled',
]
export const TASK_COLUMNS: { status: TaskStatus; label: string }[] = [
  { status: 'todo', label: 'To do' },
  { status: 'in_progress', label: 'In progress' },
  { status: 'review', label: 'Review' },
  { status: 'done', label: 'Done' },
]
export const PRIORITIES: Priority[] = ['low', 'medium', 'high', 'urgent']

export interface Person {
  id: string
  full_name: string
}

export interface Project {
  id: string
  code: string
  name: string
  description: string
  customer: { id: string; name: string } | null
  manager: Person | null
  status: ProjectStatus
  visibility: 'organization' | 'members'
  start_date: string | null
  end_date: string | null
  budget: string
  created_at: string
}

export interface ProjectDetail extends Project {
  summary: {
    tasks_by_status: Partial<Record<TaskStatus, number>>
    tasks_total: number
    hours_logged: string
  }
  can_edit_tasks: boolean
  is_member: boolean
}

export interface ProjectMember {
  id: string
  user: Person
  role: 'manager' | 'member'
}

export interface Task {
  id: string
  project: { id: string; code: string; name: string }
  parent_task: string | null
  title: string
  description: string
  assignee: Person | null
  status: TaskStatus
  priority: Priority
  due_date: string | null
  position: number
  completed_at: string | null
  hours_logged: string
  created_at: string
}

export interface TimeEntry {
  id: string
  task: { id: string; title: string; project: { id: string; code: string; name: string } }
  user: Person
  work_date: string
  hours: string
  note: string
}

type Filters = Record<string, string | number>

export const projectKeys = {
  all: ['projects'] as const,
  list: (f: Filters) => ['projects', 'list', f] as const,
  detail: (id: string) => ['projects', 'detail', id] as const,
  board: (id: string) => ['projects', 'board', id] as const,
  members: (id: string) => ['projects', 'members', id] as const,
  tasks: (f: Filters) => ['projects', 'tasks', f] as const,
  time: (f: Filters) => ['projects', 'time', f] as const,
  people: ['projects', 'people'] as const,
}

export const PROJECTS_CHANGED = [['projects']] as const

export const useProjects = (f: Filters) =>
  useQuery({
    queryKey: projectKeys.list(f),
    queryFn: () => api.get<Paginated<Project>>('projects/projects/', { query: f }),
  })

export const useProject = (id: string) =>
  useQuery({
    queryKey: projectKeys.detail(id),
    queryFn: () => api.get<ProjectDetail>(`projects/projects/${id}/`),
    enabled: !!id,
  })

export const useBoard = (id: string) =>
  useQuery({
    queryKey: projectKeys.board(id),
    queryFn: () => api.get<Task[]>(`projects/projects/${id}/tasks/`),
    enabled: !!id,
  })

export const useProjectMembers = (id: string) =>
  useQuery({
    queryKey: projectKeys.members(id),
    queryFn: () => api.get<ProjectMember[]>(`projects/projects/${id}/members/`),
    enabled: !!id,
  })

export const useTasks = (f: Filters) =>
  useQuery({
    queryKey: projectKeys.tasks(f),
    queryFn: () => api.get<Paginated<Task>>('projects/tasks/', { query: f }),
  })

export const useTimeEntries = (f: Filters) =>
  useQuery({
    queryKey: projectKeys.time(f),
    queryFn: () => api.get<Paginated<TimeEntry>>('projects/time-entries/', { query: f }),
  })

export const usePeople = (enabled = true) =>
  useQuery({
    queryKey: projectKeys.people,
    queryFn: () => api.get<Person[]>('projects/projects/people/'),
    enabled,
  })
