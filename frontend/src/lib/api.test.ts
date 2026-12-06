import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '@/test/server'
import { ApiError, api, session } from './api'

describe('apiClient', () => {
  it('sends the bearer token and organization header', async () => {
    let seen: Headers | null = null
    server.use(
      http.get('*/api/v1/things/', ({ request }) => {
        seen = request.headers
        return HttpResponse.json({ ok: true })
      }),
    )
    session.setAccessToken('tok')
    session.setOrganizationId('org-1')
    await api.get('things/')
    expect(seen!.get('Authorization')).toBe('Bearer tok')
    expect(seen!.get('X-Organization-ID')).toBe('org-1')
    session.setAccessToken(null)
    session.setOrganizationId(null)
  })

  it('throws ApiError from the error envelope', async () => {
    server.use(
      http.post('*/api/v1/stock/', () =>
        HttpResponse.json(
          {
            error: {
              code: 'insufficient_stock',
              message: 'Only 3 left',
              details: { available: '3.0000' },
              field_errors: {},
              request_id: 'abc12345',
            },
          },
          { status: 409 },
        ),
      ),
    )
    const err = (await api.post('stock/', {}).catch((e: unknown) => e)) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.code).toBe('insufficient_stock')
    expect(err.status).toBe(409)
    expect(err.details).toEqual({ available: '3.0000' })
    expect(err.requestId).toBe('abc12345')
  })

  it('refreshes once on 401 and retries', async () => {
    let calls = 0
    server.use(
      http.get('*/api/v1/me/', ({ request }) => {
        calls++
        if (request.headers.get('Authorization') !== 'Bearer fresh') {
          return HttpResponse.json(
            {
              error: {
                code: 'token_expired',
                message: 'x',
                details: {},
                field_errors: {},
                request_id: null,
              },
            },
            { status: 401 },
          )
        }
        return HttpResponse.json({ email: 'a@b.c' })
      }),
      http.post('*/api/v1/auth/token/refresh/', () => HttpResponse.json({ access: 'fresh' })),
    )
    session.setAccessToken('stale')
    await expect(api.get('me/')).resolves.toEqual({ email: 'a@b.c' })
    expect(calls).toBe(2)
    expect(session.getAccessToken()).toBe('fresh')
    session.setAccessToken(null)
  })
})
