import { answerKey, RECORDS } from './stack.ts'
import { card, expect, expectAccessible, figure, rowsOf, settled, test } from './test.ts'

// One story, because each part changes what the next one finds.
test.describe.configure({ mode: 'serial' })

const count = (value: number) => value.toLocaleString('en-US')
const file = (name: string, content: string) => ({
  name,
  mimeType: 'application/octet-stream',
  buffer: Buffer.from(content),
})
const SCRIPT = '<img src=x onerror="document.title=1">'

test('an empty installation leads to the upload', async ({ page }) => {
  for (const path of ['/', '/analytics', '/anomalies', '/forecasts']) {
    await page.goto(path)
    await expect(page.getByText('There are no results yet')).toBeVisible()
    await expectAccessible(page)
  }
  await page.getByRole('link', { name: 'Upload a file' }).click()
  await expect(page).toHaveURL('/ingestion')
  await expect(page.getByText('No file was ingested yet')).toBeVisible()
  await expectAccessible(page)
})

test.describe('files that cannot be used', () => {
  // The browser reports refused requests as errors.
  test.use({ expectedErrors: /status of 4(00|22)/ })

  test('are refused with a reason, and their content is never run', async ({ page }) => {
    await page.goto('/ingestion')
    const sent = page.getByRole('list', { name: 'Uploaded files' })
    await page.getByLabel('Choose files').setInputFiles([
      file('1.txt', 'x'),
      file('2.csv', ''),
      file(`3 ${SCRIPT}.csv`, `${SCRIPT},${SCRIPT}\n1,2\n`),
    ])
    const [third, second, first] = [2, 1, 0].map((i) => sent.getByRole('listitem').nth(i))
    await expect(first).toContainText('Not accepted. 1.txt: expected one of .csv, .jsonl')
    await expect(second).toContainText('Not accepted. The file is empty.')
    await expect(third).toContainText(`3 ${SCRIPT}.csv`)
    await third.getByRole('link').click()

    await expect(page.getByRole('alert')).toContainText('This job stopped: the header repeats columns')
    await expect(page.getByRole('alert')).toContainText(SCRIPT)
    await settled(page)
    await expect(page.locator('img[src=x]')).toHaveCount(0)
    await expect(page).toHaveTitle(`3 ${SCRIPT}.csv · LabFlow`)
    await expectAccessible(page)
  })
})

test('the first file is ingested as its answer key says, and analysed', async ({ page }) => {
  test.setTimeout(150_000)
  const expected = answerKey()
  await page.goto('/ingestion')
  await page.getByLabel('Choose files').setInputFiles(RECORDS)
  const sent = page.getByRole('list', { name: 'Uploaded files' })
  await expect(sent).toContainText('Received as job')
  await sent.getByRole('link').click()

  // The page follows the worker without being reloaded.
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('records.csv')
  await expect(page.getByRole('main').getByText('Finished')).toBeVisible({ timeout: 90_000 })

  // The simulator knows what is wrong with its file, and wrote that down separately.
  await expect(figure(page, 'Received')).toHaveText(count(expected.rows))
  await expect(figure(page, 'Accepted')).toHaveText(count(expected.accept))
  await expect(figure(page, 'Rejected')).toHaveText(count(expected.reject))
  await expect(figure(page, 'Duplicates')).toHaveText(count(expected.duplicate))

  // A rejected row is kept with its reason.
  const rejected = card(page, 'Rejected rows')
  await rejected.getByLabel('Reason').selectOption({ label: 'Invalid timestamp' })
  await expect(page).toHaveURL(/reason=invalid_timestamp/)
  await settled(page)
  const rows = await rowsOf(rejected.getByRole('table'))
  expect(rows.length).toBeGreaterThan(5)
  for (const [line, problems, raw] of rows) {
    expect(line).toMatch(/^[\d,]+$/)
    expect(problems).toContain('Invalid timestamp in ')
    expect(raw).toContain('REC-')
  }

  // Afterwards, the worker looks for anomalies and makes a forecast.
  await page.getByRole('link', { name: 'Operations' }).click()
  await expect(async () => {
    await page.reload()
    await settled(page)
    await expect(card(page, 'Active alerts')).toContainText('Checked until', { timeout: 1000 })
    await expect(card(page, 'Expected workload')).toContainText(/About [\d,]+ tests in the 7 days/, { timeout: 1000 })
  }).toPass({ timeout: 60_000 })
})

test('the same file again changes nothing', async ({ page }) => {
  await page.goto('/ingestion')
  const jobs = card(page, 'Ingestion jobs')
  await settled(page)
  const before = await rowsOf(jobs.getByRole('table'))
  expect(before).toHaveLength(2)
  await page.getByLabel('Choose files').setInputFiles(RECORDS)
  const sent = page.getByRole('list', { name: 'Uploaded files' })
  await expect(sent).toContainText(/Already ingested as job \d+, so nothing changes/)
  await page.reload()
  await settled(page)
  expect(await rowsOf(jobs.getByRole('table'))).toEqual(before)
})
