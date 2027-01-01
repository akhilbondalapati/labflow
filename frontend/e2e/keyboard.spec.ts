import type { Page } from '@playwright/test'

import { card, expect, PAGES, settled, test, visit } from './test.ts'

const scrolled = (page: Page) => page.evaluate(() => window.scrollY)

test('the first key leads past the menu', async ({ page }) => {
  await visit(page, '/', 'Operations')
  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Skip to content' })
  await expect(skip).toBeFocused()
  await expect(skip).toBeInViewport()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Tab')
  const inside = await page.evaluate(() => document.activeElement?.closest('main') !== null)
  expect(inside).toBe(true)
})

test('a new page starts at the top with its title, and going back returns', async ({ page }) => {
  await visit(page, '/?days=all', 'Operations')
  // Arriving for the first time must not skip the menu.
  await expect(page.locator('body')).toBeFocused()
  await page.evaluate(() => { window.scrollTo(0, 500) })
  const before = await scrolled(page)
  expect(before).toBeGreaterThan(400)
  const link = page.getByRole('link', { name: 'Analytics' })
  await link.focus()
  await page.keyboard.press('Enter')
  const title = page.getByRole('heading', { level: 1 })
  await expect(title).toHaveText('Analytics')
  await expect(title).toBeFocused()
  expect(await scrolled(page)).toBe(0)
  await settled(page)

  await page.goBack()
  await expect(title).toHaveText('Operations')
  await expect(title).toBeFocused()
  await expect.poll(async () => Math.abs((await scrolled(page)) - before)).toBeLessThan(3)

  // From a page that loads its title later than its frame.
  await page.goto('/ingestion')
  await settled(page)
  await page.getByRole('link', { name: 'records.csv' }).press('Enter')
  await expect(title).toHaveText('records.csv')
  await expect(title).toBeFocused()

  // Choosing something on the same page is not a new page.
  await visit(page, '/', 'Operations')
  const laboratory = page.getByRole('combobox', { name: 'Laboratory' })
  await laboratory.focus()
  await laboratory.selectOption('LAB-01')
  await settled(page)
  await expect(laboratory).toBeFocused()
})

test('no button loses the focus by being used', async ({ page }) => {
  await visit(page, '/?laboratory=LAB-01', 'Operations')
  const reset = page.getByRole('button', { name: 'Reset' })
  await reset.press('Enter')
  await expect(page).not.toHaveURL(/laboratory/)
  await settled(page)
  await expect(reset).toBeFocused()

  await visit(page, '/anomalies?days=all', 'Anomalies')
  const more = page.getByRole('button', { name: 'Show more' })
  await more.press('Enter')
  const all = page.getByRole('button', { name: 'Everything is shown' })
  await expect(all).toBeFocused()

  for (const name of ['Table', 'Alerts as a table']) {
    const button = card(page, 'Alerts').getByRole('button', { name })
    if (await button.count()) {
      await button.press('Enter')
      await expect(button).toBeFocused()
    }
  }
})

test.describe('after a failure', () => {
  test.use({ expectedErrors: /status of 503/ })

  test('trying again leads to what was missing', async ({ page }) => {
    const path = '**/api/v1/analytics/throughput*'
    await page.route(path, (route) => route.fulfill({ status: 503 }))
    await page.goto('/')
    const tests = card(page, 'Completed tests per day')
    const again = tests.getByRole('button', { name: 'Try again' })
    await expect(again).toBeVisible()
    await page.unroute(path)
    await again.press('Enter')
    await expect(tests.locator('path.recharts-line-curve')).toBeVisible()
    await expect(tests).toBeFocused()
  })
})

test('charts and the heatmap can be read with the arrow keys, and say what they show', async ({ page }) => {
  await visit(page, '/?days=all', 'Operations')
  const tests = card(page, 'Completed tests per day')
  const spoken = tests.getByRole('status')
  await expect(spoken).toHaveText('')
  await tests.getByRole('application').focus()
  await page.keyboard.press('ArrowRight')
  await expect(spoken).toHaveText(/^Fri, Jan 2, 2026, [\d,]+ completed$/)
  await page.keyboard.press('ArrowRight')
  await expect(spoken).toHaveText(/^Sat, Jan 3, 2026, [\d,]+ completed$/)

  await visit(page, '/analytics', 'Analytics')
  const heatmap = page.getByRole('application', { name: /hour of the week/ })
  await heatmap.focus()
  await page.keyboard.press('ArrowRight')
  const before = await page.getByText(/tests on average$/).textContent()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByText(/tests on average$/)).not.toHaveText(before ?? '')
})

for (const [path, title] of PAGES) {
  test(`${title}: every stop of the Tab key has a name and can be seen`, async ({ page }) => {
    await visit(page, path, title)
    const stops: string[] = []
    for (let i = 0; i < 400; i++) {
      await page.keyboard.press('Tab')
      const stop = await page.evaluate(() => {
        const it = document.activeElement
        if (!(it instanceof Element) || it === document.body) return null
        // Radio buttons and the file input are drawn by their labels.
        const drawn = it.matches('.sr-only') ? (it.closest('label') ?? it) : it
        const { top, bottom, width, height } = drawn.getBoundingClientRect()
        const style = getComputedStyle(drawn)
        return {
          html: it.outerHTML.slice(0, 120),
          seen: bottom > 0 && top < window.innerHeight && width > 1 && height > 1,
          marked: style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) >= 1,
        }
      })
      if (!stop) break // the end of the page
      expect(stop, stop.html).toMatchObject({ seen: true, marked: true })
      stops.push(stop.html)
    }
    expect(stops.length).toBeGreaterThan(7) // more than the menu
    expect(stops.length).toBeLessThan(400) // and no trap
  })
}
