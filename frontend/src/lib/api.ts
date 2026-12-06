/**
 * apiClient: the one place the SPA talks to the Django API.
 *
 * - Access token lives in memory only (decision D3). Refresh token is an
 *   HttpOnly cookie the browser sends automatically to /api/v1/auth/.
 * - Every request carries X-Organization-ID once an organization is selected.
 * - Errors come back in the standard envelope and are thrown as ApiError, so
 *   screens can switch on `error.code` (e.g. 'insufficient_stock').
 * - On a 401 the client tries one silent refresh, then retries the request.
 * - Money and quantities stay strings end to end (never parsed into floats).
 */

export const API_BASE = '/api/v1'

export interface ErrorEnvelope {
  code: string
  message: string
  details: Record<string, unknown>
  field_errors: Record<string, string[]>
  request_id: string | null
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  readonly fieldErrors: Record<string, string[]>
  readonly requestId: string | null

  constructor(status: number, envelope: ErrorEnvelope) {
    super(envelope.message)
    this.name = 'ApiError'
    this.status = status
    this.code = envelope.code
    this.details = envelope.details ?? {}
    this.fieldErrors = envelope.field_errors ?? {}
    this.requestId = envelope.request_id ?? null
  }
}

export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

type TokenListener = (token: string | null) => void

let accessToken: string | null = null
let organizationId: string | null = null
let refreshing: Promise<string | null> | null = null
const tokenListeners = new Set<TokenListener>()

export const session = {
  getAccessToken: () => accessToken,
  setAccessToken(token: string | null) {
    accessToken = token
    tokenListeners.forEach((l) => l(token))
  },
  onTokenChange(listener: TokenListener) {
    tokenListeners.add(listener)
    return () => tokenListeners.delete(listener)
  },
  getOrganizationId: () => organizationId,
  setOrganizationId(id: string | null) {
    organizationId = id
    try {
      if (id) localStorage.setItem('smartbiz.org', id)
      else localStorage.removeItem('smartbiz.org')
    } catch {
      /* storage may be unavailable (private mode); the id still lives in memory */
    }
  },
  rememberedOrganizationId(): string | null {
    try {
      return localStorage.getItem('smartbiz.org')
    } catch {
      return null
    }
  },
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  query?: Record<string, string | number | boolean | undefined | null>
  idempotencyKey?: string
  /** Skip the X-Organization-ID header (auth and user-level endpoints). */
  noOrg?: boolean
  signal?: AbortSignal
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  const url = path.startsWith('http') || path.startsWith('/') ? path : `${API_BASE}/${path}`
  if (!query) return url
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== '') params.set(k, String(v))
  }
  const qs = params.toString()
  return qs ? `${url}${url.includes('?') ? '&' : '?'}${qs}` : url
}

async function parseError(res: Response): Promise<ApiError> {
  let envelope: ErrorEnvelope = {
    code: 'http_error',
    message: `Request failed with status ${res.status}`,
    details: {},
    field_errors: {},
    request_id: res.headers.get('X-Request-ID'),
  }
  try {
    const body = await res.json()
    if (body && typeof body === 'object' && 'error' in body) envelope = body.error
  } catch {
    /* non-JSON error body (e.g. proxy error page) */
  }
  return new ApiError(res.status, envelope)
}

/** Ask the server for a new access token using the HttpOnly refresh cookie. */
export async function refreshAccessToken(): Promise<string | null> {
  // Several requests may 401 at once; share one refresh call between them.
  refreshing ??= (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/token/refresh/`, {
        method: 'POST',
        credentials: 'include',
        // The API requires this header on refresh: a cross-site form cannot set it.
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      })
      if (!res.ok) {
        session.setAccessToken(null)
        return null
      }
      const data = (await res.json()) as { access: string }
      session.setAccessToken(data.access)
      return data.access
    } catch {
      session.setAccessToken(null)
      return null
    } finally {
      setTimeout(() => (refreshing = null), 0)
    }
  })()
  return refreshing
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const res = await apiFetch(path, options)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** Authenticated request that returns the raw Response (for file downloads). */
async function apiFetch(path: string, options: RequestOptions = {}): Promise<Response> {
  const send = async (): Promise<Response> => {
    const headers: Record<string, string> = { Accept: 'application/json' }
    if (options.body !== undefined) headers['Content-Type'] = 'application/json'
    if (accessToken) headers.Authorization = `Bearer ${accessToken}`
    if (organizationId && !options.noOrg) headers['X-Organization-ID'] = organizationId
    if (options.idempotencyKey) headers['Idempotency-Key'] = options.idempotencyKey
    return fetch(buildUrl(path, options.query), {
      method: options.method ?? 'GET',
      headers,
      credentials: 'include',
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    })
  }

  let res = await send()
  const isAuthCall = /auth\/(login|register|token\/refresh|password\/reset)/.test(path)
  if (res.status === 401 && !isAuthCall) {
    const token = await refreshAccessToken()
    if (token) res = await send()
  }
  if (!res.ok) throw await parseError(res)
  return res
}

/** Download a file from an authenticated endpoint and hand it to the browser. */
export async function downloadFile(
  path: string,
  query?: RequestOptions['query'],
  fallbackName = 'download',
): Promise<void> {
  const res = await apiFetch(path, { query })
  const blob = await res.blob()
  const match = /filename="?([^";]+)"?/.exec(res.headers.get('Content-Disposition') ?? '')
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = match?.[1] ?? fallbackName
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const api = {
  get: <T>(path: string, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    apiRequest<T>(path, { ...opts, method: 'GET' }),
  post: <T>(path: string, body?: unknown, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    apiRequest<T>(path, { ...opts, method: 'POST', body: body ?? {} }),
  patch: <T>(path: string, body: unknown, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    apiRequest<T>(path, { ...opts, method: 'PATCH', body }),
  put: <T>(path: string, body: unknown, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    apiRequest<T>(path, { ...opts, method: 'PUT', body }),
  delete: <T = void>(path: string, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    apiRequest<T>(path, { ...opts, method: 'DELETE' }),
}

/** New random key per user action, for POSTs with stock or ledger effects. */
export function newIdempotencyKey(): string {
  return crypto.randomUUID()
}
