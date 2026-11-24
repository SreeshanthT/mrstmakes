import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import App from '../App'
import { writeToken } from '../auth/storage'

/** Render the whole app at a path, optionally signed in with a saved token. */
export function renderApp(path = '/', { token }: { token?: string } = {}) {
  writeToken(token ?? null)
  const user = userEvent.setup()
  const utils = render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
  return { user, ...utils }
}

/** Render one element inside a router (for components that use links). */
export function renderWithRouter(element: ReactElement, path = '/') {
  const user = userEvent.setup()
  return { user, ...render(<MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>) }
}

export const OWNER = { id: 1, username: 'owner', role: 'Owner' }
export const PRODUCTION = { id: 2, username: 'maker', role: 'Production' }
