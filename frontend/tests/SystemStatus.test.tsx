import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'

import { open, type Reply, serve } from './api'

const healthy: Reply = [200, { status: 'ok', version: '9.8.7', environment: 'test' }]
const ready: Reply = [200, { status: 'ready', database: { status: 'ok', latency_ms: 1.25 } }]
const notReady: Reply = [
  503,
  { status: 'not_ready', database: { status: 'unavailable', latency_ms: null } },
]

const renderApp = () => {
  open('/system')
}

function row(name: string) {
  const item = screen.getByRole('heading', { name }).closest('li')
  if (!item) throw new Error(`no row for ${name}`)
  return within(item)
}

test('shows the values the API reported', async () => {
  serve({ '/health': healthy, '/ready': ready })
  renderApp()
  expect(await row('API').findByText('Operational')).toBeVisible()
  expect(row('API').getByText('Version 9.8.7, test')).toBeVisible()
  expect(await row('Database').findByText('Answered in 1.25 ms')).toBeVisible()
})

test('reports a database outage separately from the API', async () => {
  serve({ '/health': healthy, '/ready': notReady })
  renderApp()
  expect(await row('Database').findByText('Unavailable')).toBeVisible()
  expect(await row('API').findByText('Operational')).toBeVisible()
})

test('does not claim to know the database state when the API is down', async () => {
  serve({})
  renderApp()
  expect(await row('API').findByText('Unavailable')).toBeVisible()
  expect(row('API').getByText('The API could not be reached.')).toBeVisible()
  expect(await row('Database').findByText('Unknown')).toBeVisible()
})

test('a new failure replaces earlier good results', async () => {
  serve({ '/health': healthy, '/ready': ready })
  renderApp()
  await row('Database').findByText('Operational')

  serve({})
  await userEvent.click(screen.getByRole('button', { name: 'Check now' }))
  expect(await row('API').findByText('Unavailable')).toBeVisible()
  expect(await row('Database').findByText('Unknown')).toBeVisible()
  expect(screen.queryByText('Operational')).not.toBeInTheDocument()
})
