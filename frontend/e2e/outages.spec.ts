import { compose } from './stack.ts'
import { card, expect, figure, settled, test, visit } from './test.ts'

// Each test stops a part of the stack for real, so they run alone and one after another.
test.describe.configure({ mode: 'serial' })
test.use({ expectedErrors: /status of 50[234]/ })
test.setTimeout(90_000)

test.afterAll(() => {
  compose('up', '--detach', '--wait')
})

test('without its database, the system says so and recovers without a restart', async ({ page }) => {
  await visit(page, '/?days=all', 'Operations')
  const samples = (await figure(page, 'Samples processed').textContent()) ?? ''

  compose('stop', 'db')
  await page.goto('/system')
  const database = page.getByRole('listitem').filter({ hasText: 'Database' })
  const api = page.getByRole('listitem').filter({ hasText: 'API' }).first()
  await expect(database).toContainText('Unavailable')
  await expect(api).toContainText('Operational')
  await page.goto('/?days=all')
  await expect(page.getByRole('alert')).toContainText('The database is not available.')

  compose('up', '--detach', '--wait', 'db')
  await page.getByRole('button', { name: 'Try again' }).click()
  await settled(page)
  await expect(figure(page, 'Samples processed')).toHaveText(samples)
})

test('without the API, the pages still load and explain what is wrong', async ({ page }) => {
  compose('stop', 'api')
  await page.goto('/system')
  await expect(page.getByRole('listitem').filter({ hasText: 'Database' })).toContainText('Unknown')
  await page.goto('/')
  await expect(page.getByRole('alert')).toContainText('This could not be loaded')

  // Its container may have another address afterwards.
  compose('up', '--detach', '--wait', 'api')
  await page.getByRole('button', { name: 'Try again' }).click()
  await settled(page)
  await expect(card(page, 'Completed tests per day').getByRole('application')).toBeVisible()
})

test('without the worker, a file waits and is ingested later', async ({ page }) => {
  compose('stop', 'worker')
  await visit(page, '/ingestion', 'Ingestion')
  const empty = { name: 'waiting.json', mimeType: 'application/json', buffer: Buffer.from('[]') }
  await page.getByLabel('Choose files').setInputFiles(empty)
  const row = card(page, 'Ingestion jobs').getByRole('row').filter({ hasText: 'waiting.json' })
  await expect(row).toContainText('Waiting')
  await expect(page.getByRole('alert')).toContainText('The worker may not be running', { timeout: 30_000 })

  compose('up', '--detach', '--wait', 'worker')
  await expect(row).toContainText('Finished', { timeout: 30_000 })
  await expect(page.getByRole('alert')).toHaveCount(0)
})
