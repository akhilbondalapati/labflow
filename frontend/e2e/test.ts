import { AxeBuilder } from '@axe-core/playwright'
import { expect, type Locator, type Page, test as base } from '@playwright/test'

/**
 * Every test also fails if the browser reports an error, such as an exception or something that the
 * security policy blocked. A test that causes errors on purpose names them.
 */
export const test = base.extend<{ expectedErrors: RegExp | null; watched: undefined }>({
  expectedErrors: [null, { option: true }],
  watched: [
    async ({ page, expectedErrors }, use) => {
      const errors: string[] = []
      page.on('pageerror', (error) => errors.push(error.message))
      page.on('console', (message) => {
        if (message.type() === 'error') errors.push(message.text())
      })
      await use(undefined)
      expect(errors.filter((error) => !expectedErrors?.test(error))).toEqual([])
    },
    { auto: true },
  ],
})

export { expect }

export const PAGES = [
  ['/', 'Operations'],
  ['/analytics', 'Analytics'],
  ['/anomalies', 'Anomalies'],
  ['/forecasts', 'Forecasts'],
  ['/ingestion', 'Ingestion'],
  ['/performance', 'System performance'],
  ['/system', 'System status'],
] as const

/** Open a page and wait until every part of it has its data. */
export async function visit(page: Page, path: string, title?: string): Promise<void> {
  await page.goto(path)
  if (title) await expect(page.getByRole('heading', { level: 1 })).toHaveText(title)
  await settled(page)
}

export async function settled(page: Page): Promise<void> {
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.getByText(/^Loading /)).toHaveCount(0)
  await expect(page.locator('[aria-busy=true]')).toHaveCount(0)
}

export const card = (page: Page, name: string): Locator => page.getByRole('region', { name, exact: true })

/** The main figure with this label, as shown. */
export const figure = (page: Page, label: string): Locator =>
  page.locator('dl > div').filter({ has: page.getByText(label, { exact: true }) }).locator('dd > span').first()

/** The rows of a table without its header, each as the text of its cells. */
export function rowsOf(table: Locator): Promise<string[][]> {
  return table
    .locator('tbody tr')
    .evaluateAll((rows) => rows.map((row) => [...row.children].map((cell) => cell.textContent)))
}

/** Every rule of WCAG 2.2 A and AA that a program can check, and the good practices of axe. */
export async function expectAccessible(page: Page): Promise<void> {
  const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']
  const { violations } = await new AxeBuilder({ page }).withTags(tags).analyze()
  const found = violations.map(({ id, help, nodes }) => ({ id, help, where: nodes.map((n) => n.html) }))
  expect(found).toEqual([])
}
