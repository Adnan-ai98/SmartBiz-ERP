import { setupServer } from 'msw/node'

/** Mock API for component tests; each test adds the handlers it needs. */
export const server = setupServer()
