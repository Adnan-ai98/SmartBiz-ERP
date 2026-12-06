import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import type { Organization, RoleBrief, User } from '@/features/auth/types'
import { api, type Paginated } from '@/lib/api'

export interface Member {
  id: string
  user: User
  status: 'invited' | 'active' | 'deactivated'
  is_owner: boolean
  roles: RoleBrief[]
  joined_at: string | null
  created_at: string
}

export interface Invitation {
  id: string
  email: string
  roles: RoleBrief[]
  status: 'pending' | 'accepted' | 'revoked' | 'expired'
  invited_by: string | null
  expires_at: string
  accepted_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface Role {
  id: string
  name: string
  description: string
  is_system: boolean
  permissions: string[]
  member_count: number
}

export interface PermissionDef {
  code: string
  module: string
  description: string
}

export interface AuditEntry {
  id: string
  created_at: string
  actor_type: string
  actor_email: string | null
  action: string
  entity_type: string
  entity_id: string | null
  entity_label: string
  changes: Record<string, unknown>
  request_id: string
  ip_address: string | null
}

interface CursorPage<T> {
  next: string | null
  previous: string | null
  results: T[]
}

export const adminKeys = {
  org: ['admin', 'organization'] as const,
  members: ['admin', 'members'] as const,
  invitations: ['admin', 'invitations'] as const,
  roles: ['admin', 'roles'] as const,
  permissions: ['admin', 'permissions'] as const,
  audit: (filters: Record<string, string>) => ['admin', 'audit', filters] as const,
}

export const useOrganization = () =>
  useQuery({ queryKey: adminKeys.org, queryFn: () => api.get<Organization>('organization/') })

export const useMembers = () =>
  useQuery({
    queryKey: adminKeys.members,
    queryFn: () => api.get<Paginated<Member>>('admin/members/', { query: { page_size: 100 } }),
  })

export const useInvitations = (enabled = true) =>
  useQuery({
    queryKey: adminKeys.invitations,
    queryFn: () =>
      api.get<Paginated<Invitation>>('admin/invitations/', { query: { page_size: 100 } }),
    enabled,
  })

export const useRoles = () =>
  useQuery({ queryKey: adminKeys.roles, queryFn: () => api.get<Role[]>('admin/roles/') })

export const usePermissionCatalogue = () =>
  useQuery({
    queryKey: adminKeys.permissions,
    queryFn: () => api.get<PermissionDef[]>('admin/permissions/'),
    staleTime: Infinity,
  })

export function useAuditLog(filters: Record<string, string>) {
  return useInfiniteQuery({
    queryKey: adminKeys.audit(filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      pageParam
        ? api.get<CursorPage<AuditEntry>>(pageParam)
        : api.get<CursorPage<AuditEntry>>('admin/audit-logs/', { query: filters }),
    getNextPageParam: (last) => {
      if (!last.next) return null
      const u = new URL(last.next, window.location.origin)
      return u.pathname + u.search
    },
  })
}

/** Kept for the admin pages; same helper as lib/mutation. */
export { useInvalidatingMutation as useAdminMutation } from '@/lib/mutation'
