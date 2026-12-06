import { http, HttpResponse } from 'msw'
import type { MyMembership, Organization, User } from '@/features/auth/types'

export const user: User = {
  id: 'u1',
  email: 'owner@indus.test',
  full_name: 'Demo Owner',
  date_joined: '2026-12-01T00:00:00Z',
  last_login: null,
}

export function org(over: Partial<Organization> = {}): Organization {
  return {
    id: 'org-indus',
    name: 'Indus Traders',
    slug: 'indus-traders',
    legal_name: '',
    tax_id: '',
    base_currency: 'PKR',
    locale: 'en-PK',
    timezone: 'Asia/Karachi',
    fiscal_year_start_month: 7,
    allow_negative_stock: false,
    price_variance_tolerance_percent: '5.0000',
    email: '',
    phone: '',
    address_line1: '',
    address_line2: '',
    city: '',
    region: '',
    postal_code: '',
    country: 'PK',
    document_prefixes: {},
    status: 'active',
    created_at: '2026-12-01T00:00:00Z',
    ...over,
  }
}

export function membership(o: Organization, is_owner = true): MyMembership {
  return {
    id: `m-${o.id}`,
    organization: o,
    is_owner,
    status: 'active',
    roles: [],
    joined_at: null,
  }
}

const err = (status: number, code: string, message: string) =>
  HttpResponse.json(
    { error: { code, message, details: {}, field_errors: {}, request_id: 'r1' } },
    { status },
  )

/** Handlers for a signed-in session (or signed-out when `signedIn` is false). */
export function sessionHandlers({
  signedIn = true,
  memberships = [membership(org())],
  permissions = {
    owner: true,
    codes: [
      'admin.view_organization',
      'admin.manage_organization',
      'admin.view_members',
      'admin.manage_members',
      'admin.manage_roles',
      'admin.view_audit_log',
    ],
  },
}: {
  signedIn?: boolean
  memberships?: MyMembership[]
  permissions?: { owner: boolean; codes: string[] }
} = {}) {
  return [
    http.post('*/api/v1/auth/token/refresh/', () =>
      signedIn
        ? HttpResponse.json({ access: 'tok' })
        : err(401, 'invalid_refresh', 'Session ended'),
    ),
    http.get('*/api/v1/auth/me/', () => HttpResponse.json(user)),
    http.get('*/api/v1/auth/me/organizations/', () => HttpResponse.json(memberships)),
    http.get('*/api/v1/auth/me/permissions/', ({ request }) =>
      HttpResponse.json({
        organization_id: request.headers.get('X-Organization-ID'),
        is_owner: permissions.owner,
        permissions: permissions.codes,
      }),
    ),
    http.get('*/health/ready/', () =>
      HttpResponse.json({ status: 'ok', checks: { database: 'ok', cache: 'ok' } }),
    ),
    http.post('*/api/v1/auth/logout/', () => new HttpResponse(null, { status: 204 })),
  ]
}
