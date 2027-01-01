/** Takes the pictures of the documentation: `make screenshots`. Nothing is edited afterwards. */
import { chromium } from '@playwright/test'

import { settled } from './e2e/test.ts'

const [web] = process.argv.slice(2)
if (!web) throw new Error('Usage: node screenshots.ts http://127.0.0.1:8081')
const FOLDER = new URL('../docs/screenshots/', import.meta.url).pathname

// The latest alert of a slow instrument, whatever its number is in this database.
const answer = await fetch(`${web}/api/v1/anomalies?category=turnaround_time&limit=1`)
const { items } = (await answer.json()) as { items: { id: number }[] }
if (!items[0]) throw new Error('No alerts. Follow the steps in the README first.')

// Name, address, height, and the part of the page to start with.
const PICTURES = [
  ['operations', '/', 1000],
  ['analytics', '/analytics', 1000],
  ['alert', `/anomalies/${String(items[0].id)}`, 900],
  ['forecasts', '/forecasts', 1000],
  ['ingestion', '/ingestion', 1000],
  ['performance', '/performance', 1000, 'Benchmarks'],
] as const

const browser = await chromium.launch()
for (const [name, path, height, start] of PICTURES) {
  const page = await browser.newPage({
    viewport: { width: 1280, height },
    deviceScaleFactor: 1.5,
    reducedMotion: 'reduce',
  })
  await page.goto(web + path)
  await settled(page)
  if (start) {
    const heading = page.getByRole('heading', { name: start, exact: true })
    await heading.evaluate((it) => {
      window.scrollBy(0, it.getBoundingClientRect().top - 24)
    })
  }
  await page.waitForTimeout(500) // charts draw once more after they know their size
  await page.screenshot({ path: `${FOLDER}${name}.png` })
  await page.close()
}
await browser.close()
