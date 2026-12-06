import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'
import { routes } from '@/router'
import { sessionHandlers, user } from '@/test/fixtures'
import { renderRoutes } from '@/test/render'
import { server } from '@/test/server'

const roles = [
  {
    id: 'r-admin',
    name: 'Admin',
    description: 'Admins',
    is_system: true,
    permissions: ['admin.view_members'],
    member_count: 0,
  },
  {
    id: 'r-viewer',
    name: 'Viewer',
    description: 'Read only',
    is_system: true,
    permissions: [],
    member_count: 1,
  },
]

it('lists members and sends an invitation with chosen roles', async () => {
  let invited: unknown = null
  server.use(
    ...sessionHandlers(),
    http.get('*/api/v1/admin/members/', () =>
      HttpResponse.json({
        count: 2,
        next: null,
        previous: null,
        results: [
          {
            id: 'm1',
            user,
            status: 'active',
            is_owner: true,
            roles: [],
            joined_at: '2026-12-01T00:00:00Z',
            created_at: '',
          },
          {
            id: 'm2',
            user: { ...user, id: 'u2', email: 'rep@indus.test', full_name: 'Rep' },
            status: 'active',
            is_owner: false,
            roles: [{ id: 'r-viewer', name: 'Viewer', is_system: true }],
            joined_at: null,
            created_at: '',
          },
        ],
      }),
    ),
    http.get('*/api/v1/admin/roles/', () => HttpResponse.json(roles)),
    http.get('*/api/v1/admin/invitations/', () =>
      HttpResponse.json({ count: 0, next: null, previous: null, results: [] }),
    ),
    http.post('*/api/v1/admin/invitations/', async ({ request }) => {
      invited = await request.json()
      return HttpResponse.json({ id: 'i1' }, { status: 201 })
    }),
  )
  renderRoutes(routes, '/admin/members')
  expect(await screen.findByText('rep@indus.test')).toBeInTheDocument()
  const table = screen.getByRole('table')
  expect(within(table).getByText('Owner')).toBeInTheDocument()

  const u = userEvent.setup()
  await u.click(screen.getByRole('button', { name: 'Invite member' }))
  const dialog = await screen.findByRole('dialog', { name: 'Invite a member' })
  await u.type(within(dialog).getByLabelText('Email'), 'new@indus.test')
  await u.click(within(dialog).getByLabelText(/Admin/))
  await u.click(within(dialog).getByRole('button', { name: 'Send invitation' }))
  await screen.findByRole('table')
  expect(invited).toEqual({ email: 'new@indus.test', role_ids: ['r-admin'] })
})

it('shows built-in roles as copy-only', async () => {
  server.use(
    ...sessionHandlers(),
    http.get('*/api/v1/admin/roles/', () => HttpResponse.json(roles)),
    http.get('*/api/v1/admin/permissions/', () =>
      HttpResponse.json([
        { code: 'admin.view_members', module: 'admin', description: 'View members' },
      ]),
    ),
  )
  renderRoutes(routes, '/admin/roles')
  expect(await screen.findByText('Viewer')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
  expect(screen.getAllByRole('button', { name: 'Copy' })).toHaveLength(2)
})
