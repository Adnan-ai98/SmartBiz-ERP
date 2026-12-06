/**
 * Session state for the whole SPA.
 *
 * On start-up we try a silent refresh: if the HttpOnly refresh cookie is still
 * valid the user is signed in without typing anything (the access token lives
 * only in memory, so a page reload always starts here).
 */
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, refreshAccessToken, session } from '@/lib/api'
import type { AuthResponse, MyMembership, MyPermissions, Organization, User } from './types'

type Status = 'loading' | 'anonymous' | 'authenticated'

export interface AuthState {
  status: Status
  user: User | null
  memberships: MyMembership[]
  membership: MyMembership | null
  organization: Organization | null
  permissions: Set<string>
  isOwner: boolean
  can: (...codes: string[]) => boolean
  signIn: (email: string, password: string) => Promise<void>
  acceptAuth: (res: AuthResponse) => Promise<void>
  signOut: () => Promise<void>
  switchOrganization: (orgId: string) => Promise<void>
  reload: () => Promise<void>
  setUser: (u: User) => void
}

// eslint-disable-next-line react-refresh/only-export-components
export const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<Status>('loading')
  const [user, setUser] = useState<User | null>(null)
  const [memberships, setMemberships] = useState<MyMembership[]>([])
  const [orgId, setOrgId] = useState<string | null>(null)
  const [perms, setPerms] = useState<MyPermissions | null>(null)

  const selectOrg = useCallback(async (list: MyMembership[], preferred?: string | null) => {
    const pick =
      list.find((m) => m.organization.id === preferred) ??
      list.find((m) => m.organization.id === session.rememberedOrganizationId()) ??
      list[0]
    if (!pick) {
      session.setOrganizationId(null)
      setOrgId(null)
      setPerms(null)
      return
    }
    session.setOrganizationId(pick.organization.id)
    setOrgId(pick.organization.id)
    setPerms(await api.get<MyPermissions>('auth/me/permissions/'))
  }, [])

  const loadSession = useCallback(
    async (preferredOrg?: string | null) => {
      const [me, list] = await Promise.all([
        api.get<User>('auth/me/', { noOrg: true }),
        api.get<MyMembership[]>('auth/me/organizations/', { noOrg: true }),
      ])
      setUser(me)
      setMemberships(list)
      await selectOrg(list, preferredOrg)
      setStatus('authenticated')
    },
    [selectOrg],
  )

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      const token = await refreshAccessToken()
      if (cancelled) return
      if (!token) {
        setStatus('anonymous')
        return
      }
      try {
        await loadSession()
      } catch {
        if (!cancelled) setStatus('anonymous')
      }
    })()
    // If a refresh fails later (session revoked elsewhere), drop to signed out.
    const off = session.onTokenChange((t) => {
      if (t === null) {
        setStatus((s) => (s === 'authenticated' ? 'anonymous' : s))
      }
    })
    return () => {
      cancelled = true
      off()
    }
  }, [loadSession])

  const acceptAuth = useCallback(
    async (res: AuthResponse) => {
      session.setAccessToken(res.access)
      queryClient.clear()
      await loadSession(res.organization_id)
    },
    [loadSession, queryClient],
  )

  const signIn = useCallback(
    async (email: string, password: string) => {
      const res = await api.post<AuthResponse>('auth/login/', { email, password }, { noOrg: true })
      await acceptAuth(res)
    },
    [acceptAuth],
  )

  const signOut = useCallback(async () => {
    try {
      await api.post('auth/logout/', undefined, { noOrg: true })
    } finally {
      session.setAccessToken(null)
      session.setOrganizationId(null)
      queryClient.clear()
      setUser(null)
      setMemberships([])
      setOrgId(null)
      setPerms(null)
      setStatus('anonymous')
    }
  }, [queryClient])

  const switchOrganization = useCallback(
    async (id: string) => {
      queryClient.clear() // never show one org's cached data under another
      await selectOrg(memberships, id)
    },
    [memberships, queryClient, selectOrg],
  )

  const value = useMemo<AuthState>(() => {
    const membership = memberships.find((m) => m.organization.id === orgId) ?? null
    const permissions = new Set(perms?.permissions ?? [])
    return {
      status,
      user,
      memberships,
      membership,
      organization: membership?.organization ?? null,
      permissions,
      isOwner: !!perms?.is_owner,
      can: (...codes) => codes.every((c) => permissions.has(c)),
      signIn,
      acceptAuth,
      signOut,
      switchOrganization,
      reload: () => loadSession(orgId),
      setUser,
    }
  }, [
    status,
    user,
    memberships,
    orgId,
    perms,
    signIn,
    acceptAuth,
    signOut,
    switchOrganization,
    loadSession,
  ])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
