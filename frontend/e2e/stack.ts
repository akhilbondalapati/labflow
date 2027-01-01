import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'

const ROOT = new URL('../../', import.meta.url)
const DATA = new URL('data/e2e/', ROOT)

export const WEB = 'http://127.0.0.1:8082'
export const API = 'http://127.0.0.1:8002'

export const RECORDS = new URL('source/records.csv', DATA).pathname

/** What the simulator says a correct pipeline does with its file. */
export function answerKey() {
  const manifest = JSON.parse(readFileSync(new URL('ground_truth/manifest.json', DATA), 'utf8')) as {
    expected: { rows: number; accept: number; reject: number; duplicate: number }
  }
  return manifest.expected
}

/** The name is fixed here, so that a test can never stop the stack that someone works with. */
export function compose(...args: string[]): void {
  const env = {
    ...process.env,
    COMPOSE_PROJECT_NAME: 'labflow-e2e',
    DB_PORT: '5434',
    API_PORT: '8002',
    WEB_PORT: '8082',
  }
  execFileSync('docker', ['compose', ...args], { cwd: ROOT, env, stdio: 'pipe' })
}
