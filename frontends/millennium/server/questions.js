import { fastAgentSettings, resolveCorpus } from './config.js'
import { sessionFor, ipSession, isLoopbackIp } from './security.js'
import { jsonResponse, answerPayload, ndjsonEvents, quotaMessage } from './responses.js'

export function registerQuestions(app, { fetcher, production, clientIpForRequest }) {
  const activeAskIps = new Set()
  const pendingWarm = new Map()
  const pipeline = 'v2.64'

  app.post('/api/warm', async (req, res) => {
    const corpusConfig = resolveCorpus(req.body?.corpus)
    if (!corpusConfig) return res.status(400).json({ error: 'Unknown corpus.' })
    try {
      if (!pendingWarm.has(corpusConfig.id)) {
        const request = fetcher(`${corpusConfig.ragUrl}/warm`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pipeline, source: 'frontend' }),
          signal: AbortSignal.timeout(5_000),
        })
          .then(async upstream => (upstream.ok ? await jsonResponse(upstream) : { status: 'unavailable' }))
          .catch(() => ({ status: 'unavailable' }))
          .finally(() => { pendingWarm.delete(corpusConfig.id) })
        pendingWarm.set(corpusConfig.id, request)
      }
      return res.status(202).json(await pendingWarm.get(corpusConfig.id))
    } catch {
      return res.status(202).json({ status: 'unavailable' })
    }
  })

  app.post('/api/ask', async (req, res) => {
    const question = typeof req.body?.question === 'string' ? req.body.question.trim() : ''
    if (!question || question.length > 2000) return res.status(400).json({ error: 'Enter a question of up to 2,000 characters.' })
    const corpusConfig = resolveCorpus(req.body?.corpus)
    if (!corpusConfig) return res.status(400).json({ error: 'Unknown corpus.' })
    if (req.body?.fast !== undefined && typeof req.body.fast !== 'boolean') {
      return res.status(400).json({ error: 'Invalid fast mode option.' })
    }
    const fast = req.body?.fast === true
    const ip = clientIpForRequest(req) || 'unknown'
    const limited = production && !isLoopbackIp(ip)
    if (limited && activeAskIps.has(ip)) {
      return res.status(429).json({ error: 'A question from this IP address is already in progress. Please try again when it finishes.' })
    }
    if (limited) activeAskIps.add(ip)
    try {
      const browserId = sessionFor(req, res)
      // A browser that accepts NDJSON gets the answer as it is written: status and token events, then one done event
      // carrying the same payload a plain request gets. Errors before the stream starts keep their HTTP status.
      const streaming = (req.headers.accept || '').includes('application/x-ndjson')
      const upstreamPayload = {
        question, pipeline,
        session_id: ip === 'unknown' ? browserId : ipSession(ip), user_id: browserId,
        source: 'frontend', client_ip: ip === 'unknown' ? null : ip,
        production,
      }
      if (fast) upstreamPayload.settings = fastAgentSettings()
      const upstream = await fetcher(`${corpusConfig.ragUrl}/ask${streaming ? '/stream' : ''}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(upstreamPayload),
        signal: AbortSignal.timeout(960_000),
      })
      if (!upstream.ok) {
        const result = await jsonResponse(upstream)
        const retryAfter = upstream.headers.get('retry-after')
        if (upstream.status === 429 && retryAfter) {
          res.set('Retry-After', retryAfter)
          return res.status(429).json({ error: quotaMessage(retryAfter) })
        }
        return res.status(upstream.status >= 500 ? 502 : upstream.status).json({ error: typeof result.detail === 'string' ? result.detail : 'The pipeline could not answer this question.' })
      }
      if (!streaming) return res.json(answerPayload(await jsonResponse(upstream), corpusConfig))
      res.set({ 'Content-Type': 'application/x-ndjson; charset=utf-8', 'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no' })
      res.flushHeaders()
      for await (const event of ndjsonEvents(upstream.body)) {
        if (event.type === 'token' || event.type === 'status' || event.type === 'answer_replace') res.write(JSON.stringify(event) + '\n')
        else if (event.type === 'done') res.write(JSON.stringify({ type: 'done', ...answerPayload(event.result || {}, corpusConfig) }) + '\n')
        else if (event.type === 'error') res.write(JSON.stringify({ type: 'error', error: 'The pipeline could not answer this question.' }) + '\n')
      }
      res.end()
    } catch (error) {
      const message = error?.name === 'TimeoutError' ? 'The answer took too long. Please try again.' : 'The answer service is unavailable.'
      if (res.headersSent) res.end(JSON.stringify({ type: 'error', error: message }) + '\n')
      else res.status(502).json({ error: message })
    } finally {
      if (limited) activeAskIps.delete(ip)
    }
  })

}
