import type { Page } from '@playwright/test'

import { expect, expectAccessible, PAGES, settled, test, visit } from './test.ts'

/** Nobody should have to scroll sideways to read a page, not even at 400% zoom. Tables may scroll. */
async function expectToFit(page: Page): Promise<void> {
  const beyond = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(beyond, 'pixels beyond the edge').toBeLessThanOrEqual(0)
}

async function check(page: Page): Promise<void> {
  await expectAccessible(page)
  await expectToFit(page)
}

for (const [path, title] of PAGES) {
  test(`${title}, with its charts as tables and its filters open`, async ({ page }) => {
    await visit(page, path, title)
    await expect(page).toHaveTitle(`${title} · LabFlow`)
    await check(page)

    const filters = page.getByRole('button', { name: /^Filters/ })
    if (await filters.isVisible()) await filters.click()
    for (const button of await page.getByRole('button', { name: /as a table$/ }).all()) await button.click()
    await settled(page)
    await check(page)
  })
}

test('one alert and one file', async ({ page }) => {
  await visit(page, '/anomalies?days=all', 'Anomalies')
  await page.getByRole('main').getByRole('table').getByRole('link').first().click()
  await expect(page).toHaveURL(/anomalies\/\d+/)
  await settled(page)
  await check(page)

  await visit(page, '/ingestion', 'Ingestion')
  await page.getByRole('link', { name: 'records.csv' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('records.csv')
  await settled(page)
  await check(page)
})

test.describe('when something is wrong', () => {
  test.use({ expectedErrors: /status of (404|503)/ })

  test('the messages are as accessible as the rest', async ({ page }) => {
    await visit(page, '/nowhere', 'Page not found')
    await check(page)
    await page.goto('/anomalies/999999')
    await expect(page.getByRole('alert')).toBeVisible()
    await check(page)
    await page.route('**/api/v1/analytics/{throughput,overview}*', (route) => route.fulfill({ status: 503 }))
    await page.goto('/')
    await expect(page.getByRole('alert')).toHaveCount(3)
    await check(page)
  })
})
