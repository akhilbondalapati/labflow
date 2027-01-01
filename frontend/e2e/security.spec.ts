import { chromium } from '@playwright/test'

import { API, WEB } from './stack.ts'
import { expect, PAGES, settled, test, visit } from './test.ts'

const JOBS = '/api/v1/ingestion/jobs'

test.describe('with a page that tries to do harm', () => {
  test.use({ expectedErrors: /./ })

  test('a foreign name that points to this computer gets no data', async () => {
    // DNS rebinding: the browser takes this for a conversation within evil.example.
    const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP evil.example 127.0.0.1'] })
    try {
      const page = await browser.newPage()
      for (const address of [WEB, API]) {
        const evil = address.replace('127.0.0.1', 'evil.example')
        const response = await page.goto(`${evil}${JOBS}`)
        expect(response?.status()).toBe(421)
        const status = await page.evaluate(
          (url) =>
            fetch(url, {
              method: 'POST',
              headers: { 'Content-Type': 'application/octet-stream' },
              body: 'x',
            }).then((r) => r.status),
          `${JOBS}?name=evil.csv`,
        )
        expect(status).toBe(421)
      }
    } finally {
      await browser.close()
    }
  })

  test('another site can neither read nor upload', async ({ page, request }) => {
    const jobs = async () => (await (await request.get(JOBS)).json()) as { items: unknown[] }
    const before = await jobs()
    await page.route('http://evil.example/', (route) =>
      route.fulfill({ contentType: 'text/html', body: '<h1>Evil</h1>' }),
    )
    await page.goto('http://evil.example/')
    const outcomes = await page.evaluate(async (url) => {
      const attempt = (options?: RequestInit) =>
        fetch(url, options).then(
          (r) => r.type,
          () => 'refused',
        )
      const body = 'a,b\n1,2\n'
      return [
        await attempt(),
        await attempt({ method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body }),
        // Sent without asking for permission, but of a type that the API does not take.
        await attempt({ method: 'POST', mode: 'no-cors', body }),
      ]
    }, `${WEB}${JOBS}?name=evil.csv`)
    expect(outcomes.slice(0, 2)).toEqual(['refused', 'refused'])
    expect(await jobs()).toEqual(before)
  })

  test('the security policy stops scripts that found their way into a page', async ({ page }) => {
    await visit(page, '/system', 'System status')
    const ran = await page.evaluate(() => {
      const script = document.createElement('script')
      script.textContent = 'window.harmed = true'
      document.body.append(script)
      return 'harmed' in window
    })
    expect(ran).toBe(false)
  })
})

test('every kind of answer carries the security headers', async ({ request }) => {
  const script = /\/assets\/[^"]+\.js/.exec(await (await request.get('/')).text())?.[0] ?? ''
  for (const path of ['/', script, JOBS, '/health', '/assets/missing.js', '/api/v1/nope']) {
    const headers = (await request.get(path)).headers()
    expect(headers, path).toMatchObject({
      'content-security-policy': expect.stringContaining("default-src 'self'"),
      'x-content-type-options': 'nosniff',
      'referrer-policy': 'no-referrer',
      'cross-origin-resource-policy': 'same-origin',
    })
    expect(headers.server).toBe('nginx') // and no version
  }
})

test('the application asks nobody else for anything', async ({ page }) => {
  const others: string[] = []
  page.on('request', (request) => {
    const url = request.url()
    if (!url.startsWith(WEB) && !url.startsWith('data:') && !url.startsWith('blob:')) others.push(url)
  })
  for (const [path, title] of PAGES) await visit(page, path, title)
  await settled(page)
  expect(others).toEqual([])
  expect(await page.context().cookies()).toEqual([])
})
