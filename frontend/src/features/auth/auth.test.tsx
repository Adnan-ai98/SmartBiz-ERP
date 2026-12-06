import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it } from 'vitest'
import { session } from '@/lib/api'
import { routes } from '@/router'
import { membership, org, sessionHandlers, user } from '@/test/fixtures'
import { renderRoutes } from '@/test/render'
import { server } from '@/test/server'

beforeEach(() => {
  session.setAccessToken(null)
  session.setOrganizationId(null)
})

describe('authentication', () => {
  it('redirects signed-out users to login, then signs in', async () => {
    let refreshOk = false
    server.use(
      http.get('*/api/v1/admin/*', () =>
        HttpResponse.json({ count: 0, next: null, previous: null, results: [] }),
      ),
      http.post('*/api/v1/auth/token/refresh/', () =>
        refreshOk
          ? HttpResponse.json({ access: 'tok' })
          : HttpResponse.json(
              {
                error: {
                  code: 'invalid_refresh',
                  message: 'x',
                  details: {},
                  field_errors: {},
                  request_id: null,
                },
              },
              { status: 401 },
            ),
      ),
      http.post('*/api/v1/auth/login/', async ({ request }) => {
        const body = (await request.json()) as { email: string; password: string }
        if (body.password !== 'right-password') {
          return HttpResponse.json(
            {
              error: {
                code: 'invalid_credentials',
                message: 'Email or password is incorrect.',
                details: {},
                field_errors: {},
                request_id: 'r',
              },
            },
            { status: 401 },
          )
        }
        refreshOk = true
        return HttpResponse.json({ access: 'tok', user })
      }),
      // Handlers listed earlier win, so these overrides go before the defaults.
      ...sessionHandlers(),
    )
    renderRoutes(routes, '/admin/members')
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()

    const u = userEvent.setup()
    await u.type(screen.getByLabelText('Email'), 'owner@indus.test')
    await u.type(screen.getByLabelText('Password'), 'wrong')
    await u.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Email or password is incorrect.')).toBeInTheDocument()

    await u.clear(screen.getByLabelText('Password'))
    await u.type(screen.getByLabelText('Password'), 'right-password')
    await u.click(screen.getByRole('button', { name: 'Sign in' }))
    // Lands on the page originally requested (?next=)
    expect(await screen.findByRole('heading', { name: 'Administration' })).toBeInTheDocument()
    expect(session.getOrganizationId()).toBe('org-indus')
  })

  it('restores the session silently from the refresh cookie', async () => {
    server.use(...sessionHandlers())
    renderRoutes(routes, '/')
    expect(await screen.findByText('Welcome, Demo')).toBeInTheDocument()
    expect(screen.getByText(/Amounts in PKR/)).toBeInTheDocument()
  })

  it('shows money with 2 decimals in the org currency', async () => {
    server.use(
      ...sessionHandlers(),
      http.get('*/api/v1/reports/dashboard/kpis/', () =>
        HttpResponse.json({
          from: '2026-12-01',
          to: '2026-12-04',
          kpis: { receivables: { value: '1250.5', overdue: '0' } },
        }),
      ),
    )
    renderRoutes(routes, '/')
    expect(await screen.findByText(/1,250\.50/)).toBeInTheDocument()
  })

  it('switches organization and refetches permissions with the new header', async () => {
    const usd = org({
      id: 'org-hudson',
      name: 'Hudson Supply Co',
      base_currency: 'USD',
      locale: 'en-US',
      timezone: 'America/New_York',
    })
    server.use(...sessionHandlers({ memberships: [membership(org()), membership(usd, false)] }))
    renderRoutes(routes, '/')
    const select = await screen.findByLabelText('Switch organization')
    await userEvent.selectOptions(select, 'org-hudson')
    await waitFor(() => expect(screen.getByText(/Amounts in USD/)).toBeInTheDocument())
    expect(session.getOrganizationId()).toBe('org-hudson')
  })

  it('hides administration from members without admin permissions', async () => {
    server.use(
      ...sessionHandlers({
        memberships: [membership(org(), false)],
        permissions: { owner: false, codes: [] },
      }),
    )
    renderRoutes(routes, '/')
    await screen.findByText('Welcome, Demo')
    expect(screen.queryByRole('link', { name: 'Administration' })).not.toBeInTheDocument()
  })

  it('blocks admin pages by URL without permission', async () => {
    server.use(
      ...sessionHandlers({
        memberships: [membership(org(), false)],
        permissions: { owner: false, codes: ['admin.view_members'] },
      }),
    )
    renderRoutes(routes, '/admin/roles')
    expect(await screen.findByText('No access')).toBeInTheDocument()
  })
})

describe('registration', () => {
  it('proposes settings from the browser and submits them', async () => {
    let sent: Record<string, unknown> | null = null
    server.use(
      ...sessionHandlers({ signedIn: false }),
      http.post('*/api/v1/auth/register/', async ({ request }) => {
        sent = (await request.json()) as Record<string, unknown>
        return HttpResponse.json(
          {
            error: {
              code: 'validation_error',
              message: 'Some fields are invalid.',
              details: {},
              field_errors: {
                email: ['An account with this email already exists. Sign in instead.'],
              },
              request_id: 'r',
            },
          },
          { status: 400 },
        )
      }),
    )
    renderRoutes(routes, '/register')
    const u = userEvent.setup()
    await u.type(await screen.findByLabelText('Your name'), 'Aadi')
    await u.type(screen.getByLabelText('Work email'), 'a@b.test')
    await u.type(screen.getByLabelText('Password'), 'long-enough-pass')
    await u.type(screen.getByLabelText('Organization name'), 'Test Org')
    await u.click(screen.getByRole('button', { name: 'Create organization' }))
    expect(await screen.findByText(/already exists/)).toBeInTheDocument()
    expect(sent).toMatchObject({ organization_name: 'Test Org', fiscal_year_start_month: 1 })
    expect((sent as unknown as { base_currency: string }).base_currency).toMatch(/^[A-Z]{3}$/)
  })
})
