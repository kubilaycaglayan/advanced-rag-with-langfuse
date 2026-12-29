import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

export const root = dirname(dirname(fileURLToPath(import.meta.url)))
export const dev = process.argv.includes('--dev')
export const port = Number(process.env.FRONTEND_PORT || 43179)
export const host = process.env.FRONTEND_HOST || '127.0.0.1'
export const ragUrl = (process.env.RAG_API_URL || 'http://127.0.0.1:8001').replace(/\/$/, '')
export const langfuseUrl = (process.env.LANGFUSE_BASE_URL || 'http://127.0.0.1:28420').replace(/\/$/, '')
export const langfuseUiUrl = (process.env.LANGFUSE_UI_URL || langfuseUrl).replace(/\/$/, '')
export const projectId = process.env.LANGFUSE_PROJECT_ID || 'millenium'
// The UI is the dragon-tattoo-oracle submodule in ./ui, built as a static app (see the Dockerfile).
export const uiDist = join(root, 'ui', 'dist', 'client')
export const uiDevPort = Number(process.env.UI_DEV_PORT || 43180)
export const cookieName = 'millennium_session'
export const environment = 'interactive-ui'
export const defaultCorpus = 'millennium'

const envFileCache = new Map()

function readEnvFile(filePath) {
  if (!filePath || !existsSync(filePath)) return {}
  if (envFileCache.has(filePath)) return envFileCache.get(filePath)
  const parsed = {}
  for (const rawLine of readFileSync(filePath, 'utf8').split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#')) continue
    const eq = line.indexOf('=')
    if (eq <= 0) continue
    const key = line.slice(0, eq).trim()
    let value = line.slice(eq + 1).trim()
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1)
    }
    parsed[key] = value
  }
  envFileCache.set(filePath, parsed)
  return parsed
}

export function resolveCorpus(value) {
  const id = value === undefined || value === null || value === '' ? defaultCorpus : value
  if (typeof id !== 'string') return null
  if (id === 'millennium') {
    return {
      id,
      ragUrl: (process.env.RAG_API_URL || ragUrl).replace(/\/$/, ''),
      langfuseProjectId: process.env.LANGFUSE_PROJECT_ID || projectId,
      langfusePublicKey: process.env.LANGFUSE_PUBLIC_KEY || '',
      langfuseSecretKey: process.env.LANGFUSE_SECRET_KEY || '',
    }
  }
  if (id === 'thealienist') {
    const fileEnv = (!process.env.THEALIENIST_LANGFUSE_PUBLIC_KEY || !process.env.THEALIENIST_LANGFUSE_SECRET_KEY)
      ? readEnvFile(process.env.THEALIENIST_LANGFUSE_ENV_FILE || '')
      : {}
    return {
      id,
      ragUrl: (process.env.THEALIENIST_RAG_API_URL || 'http://127.0.0.1:8002').replace(/\/$/, ''),
      langfuseProjectId: process.env.THEALIENIST_LANGFUSE_PROJECT_ID || 'thealienist',
      langfusePublicKey: process.env.THEALIENIST_LANGFUSE_PUBLIC_KEY || fileEnv.LANGFUSE_PUBLIC_KEY || '',
      langfuseSecretKey: process.env.THEALIENIST_LANGFUSE_SECRET_KEY || fileEnv.LANGFUSE_SECRET_KEY || '',
    }
  }
  return null
}

export function fastAgentSettings() {
  const provider = (process.env.FAST_AGENT_PROVIDER || 'openai').trim()
  const model = (process.env.FAST_AGENT_MODEL || 'gpt-6.2-sol').trim()
  const effort = (process.env.FAST_AGENT_REASONING_EFFORT || 'low').trim()
  const settings = { agent_provider: provider, agent_model: model }
  if (provider === 'openai' && effort) settings.agent_reasoning_effort = effort
  return settings
}
