import { readFile } from 'node:fs/promises'

import { answerKey } from './stack.ts'
import { card, expect, figure, rowsOf, settled, test, visit } from './test.ts'

const value = (text: string | null | undefined) => Number(text?.replaceAll(',', ''))

test('a laboratory stays chosen from page to page, after a reload and on the way back', async ({ page }) => {
  const samples = async () => value(await figure(page, 'Samples processed').textContent())
  await visit(page, '/?days=all', 'Operations')
  const all = await samples()

  const laboratory = page.getByRole('combobox', { name: 'Laboratory' })
  await laboratory.selectOption('LAB-01')
  await expect(page).toHaveURL(/laboratory=LAB-01/)
  await settled(page)
  const first = await samples()
  await laboratory.selectOption('LAB-02')
  await settled(page)
  // Every sample belongs to exactly one laboratory.
  expect(first).toBeGreaterThan(0)
  expect(first + (await samples())).toBe(all)

  await page.getByRole('link', { name: 'Analytics' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Analytics')
  await expect(laboratory).toHaveValue('LAB-02')
  await settled(page)
  const instruments = card(page, 'Instruments')
  await expect(instruments.getByText(/^LAB-02-/).first()).toBeVisible()
  await expect(instruments.getByText(/^LAB-01-/)).toHaveCount(0)

  await page.reload()
  await expect(laboratory).toHaveValue('LAB-02')
  await page.goBack()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Operations')
  await page.goBack()
  await expect(laboratory).toHaveValue('LAB-01')
  await settled(page)
  expect(await samples()).toBe(first)
})

test('a chart, its table, its download and the figure above agree', async ({ page }) => {
  await visit(page, '/?days=all', 'Operations')
  const tests = card(page, 'Completed tests per day')
  await expect(tests.locator('path.recharts-line-curve')).toBeVisible()
  await tests.getByRole('button', { name: 'Completed tests per day as a table' }).click()
  const rows = await rowsOf(tests.getByRole('table'))
  expect(rows.length).toBeGreaterThanOrEqual(70)
  const total = rows.reduce((sum, [, , completed]) => sum + value(completed), 0)
  const shown = page.getByText(/tests completed$/)
  await expect(shown).toHaveText(`${total.toLocaleString('en-US')} tests completed`)

  const downloading = page.waitForEvent('download')
  await tests.getByRole('button', { name: 'Download CSV' }).click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe('completed-tests-per-day.csv')
  const [header, ...lines] = (await readFile(await download.path(), 'utf8')).trim().split('\r\n')
  expect(header).toBe('Day,Arrived,Completed,Failed')
  expect(lines).toEqual(rows.map((row) => row.map((cell) => cell.replaceAll(',', '')).join(',')))
})

test('an alert can be followed from the list to its evidence and on to the analytics', async ({ page }) => {
  await visit(page, '/anomalies?days=all', 'Anomalies')
  const alerts = card(page, 'Alerts')
  await alerts.getByLabel('Severity').selectOption('high')
  await expect(page).toHaveURL(/severity=high/)
  await settled(page)
  const rows = await rowsOf(alerts.getByRole('table'))
  expect(rows.length).toBeGreaterThan(2)
  expect(new Set(rows.map(([, severity]) => severity))).toEqual(new Set(['● High']))

  const link = alerts.getByRole('table').getByRole('link').first()
  const kind = (await link.textContent()) ?? ''
  await link.click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText(`${kind}: LAB-0`)
  await settled(page)
  // The evidence contains the hour that raised the alert.
  const evidence = card(page, 'Observed and expected')
  await evidence.getByRole('button', { name: 'Observed and expected as a table' }).click()
  const scores = (await rowsOf(evidence.getByRole('table'))).map((row) => value(row[3]))
  const score = (await figure(page, 'Score').textContent()) ?? ''
  expect(scores.map((it) => it.toFixed(1))).toContain(score)

  await page.getByRole('link', { name: 'See this place and time in analytics' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Analytics')
  await expect(page.getByRole('combobox', { name: 'Laboratory' })).toHaveValue(/LAB-0/)
  await page.goBack()
  await page.getByRole('link', { name: 'All alerts' }).click()
  await expect(alerts.getByLabel('Severity')).toHaveValue('high')
})

test('the forecast covers the seven days after the data', async ({ page }) => {
  await visit(page, '/forecasts', 'Forecasts')
  const perDay = card(page, 'Tests per day')
  await perDay.getByRole('button', { name: 'Tests per day as a table' }).click()
  const rows = await rowsOf(perDay.getByRole('table'))
  const coming = rows.filter(([, actual]) => actual === '–')
  // The simulated data starts on January 1 and has 70 days.
  expect(coming.map(([day]) => day)).toEqual(
    Array.from({ length: 7 }, (_, i) => new Date(Date.UTC(2026, 2, 12 + i)).toISOString().slice(0, 10)),
  )
  for (const [, , predicted, lower, upper] of coming) {
    expect(value(lower)).toBeLessThan(value(predicted))
    expect(value(upper)).toBeGreaterThan(value(predicted))
  }
  const total = coming.reduce((sum, row) => sum + value(row[2]), 0)
  const shown = value(await figure(page, 'Tests in the next 7 days').textContent())
  expect(Math.abs(shown - total)).toBeLessThanOrEqual(1)
})

test('the performance page counts what was ingested, and admits missed goals', async ({ page }) => {
  await visit(page, '/performance', 'System performance')
  const stored = await rowsOf(card(page, 'Stored records').getByRole('table'))
  const results = stored.find(([name]) => name === 'Test results')
  expect(value(results?.[1])).toBe(answerKey().accept)
  const goals = card(page, 'Goals').getByRole('table')
  await expect(goals.getByRole('row', { name: /F1/ })).toContainText(/missed/i)
})

test('an address that does not exist leads back', async ({ page }) => {
  await visit(page, '/nowhere', 'Page not found')
  await page.getByRole('link', { name: 'Go to operations' }).click()
  await expect(page).toHaveURL('/')
})
