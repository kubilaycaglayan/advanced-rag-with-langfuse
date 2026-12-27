# Millennium Corpus frontend

The web app has two parts:

- **`ui/`** is the user interface: a React (TanStack Start) app in the [dragon-tattoo-oracle](https://github.com/kubilaycaglayan/dragon-tattoo-oracle) repository, included here as a git submodule. That repository is connected to Lovable, so commits pushed to its `main` show up in the Lovable editor. Lovable's preview answers with built-in sample answers; it never reaches the pipeline.
- **`server.js`** is a small Express server. It serves the built UI, asks the existing `/ask` pipeline (or `/ask/stream` when the browser accepts newline-delimited JSON, forwarding tokens to the page), keeps Langfuse credentials off the browser, and sends user ratings to Langfuse. Answers and question history stay in the browser.

Requires Node 22. Fetch the UI with `git submodule update --init` (or clone this repository with `--recurse-submodules`). The UI repository is private, so git needs GitHub credentials for it; `gh auth setup-git` configures them when the GitHub CLI is signed in.

Copy `example.env` to `.env`, fill in the Langfuse project keys, and make sure the existing API, Qdrant, Ollama, Langfuse, and corpus index are running. Install both parts with `npm install && npm --prefix ui ci`, then start development with `npm run dev` from this directory. The Express server listens on `http://127.0.0.1:43179` and starts the UI's Vite dev server on `http://127.0.0.1:43180` (`UI_DEV_PORT`), which reloads on change and sends `/api` requests to Express; open the second address. For a built UI, run `npm run build && npm start` and open `http://127.0.0.1:43179`. `npm test` runs the server tests and the UI tests.

The build sets `STATIC_SPA=true`, which turns the UI into a static single-page app in `ui/dist/client`; the Express server serves those files and every `/api` route. Without it, the UI builds for Lovable's own hosting.

To update the UI, commit inside `ui/`, push it to the UI repository, then commit the new submodule pointer here (`git add frontends/millennium/ui`).

The server reads `frontends/millennium/.env` when present. `RAG_API_URL` is the server-side API address; `LANGFUSE_BASE_URL` is the server-side Langfuse address; `LANGFUSE_UI_URL` is the browser-reachable Langfuse address.

For Docker, check out the submodule, then run `docker compose up -d --build --no-deps frontend` from the repository root after the API is running. The image builds the UI from `ui/` and serves it with the Express server. The frontend service uses host networking and listens on `127.0.0.1:43179`. It reads the existing root `.env` for Langfuse keys and connects to the existing API on port `8001`.

To publish the frontend through a dashboard-managed Cloudflare Tunnel, set `CLOUDFLARE_PRODUCTION_TUNNEL_TOKEN` in the root `.env` and run `docker compose --profile cloudflare up -d --build --no-deps frontend cloudflared` after the API is running. In Cloudflare, configure a published application route for your chosen hostname with service URL `http://127.0.0.1:43179`. The tunnel connector and frontend share the host network; the frontend stays bound to loopback. The tunnel UUID is not needed to run this connector.

Interactive questions and feedback use the Langfuse `interactive-ui` environment. Oracle UI questions use the catalog `v2.51` pipeline (local Ollama `qwen4:35b-a3b` by default). The Python `/ask` endpoint supplies exact trace and pipeline IDs. The frontend server listens on `FRONTEND_PORT` (default `43179`).

Interactive question traces store the client's IP address as `clientIp` metadata on the root “rag ask” observation. With `TRUST_CLOUDFLARE_PROXY=true`, the frontend uses `CF-Connecting-IP` only when the connection comes from loopback. Other forwarding headers are ignored. Keep the frontend bound to loopback when enabling this setting.

The UI requests NDJSON streaming from `/ask/stream`. Supported Ollama and OpenAI answer-producing calls forward provider deltas as `token` events. If the agent revises a draft or finalizes citation labels, an `answer_replace` event replaces the visible partial text instead of appending another answer. Internal verification calls are not forwarded. If streaming fails before output, the provider retries non-streaming; if no deltas are available, the API emits one buffered token. The non-streaming `/ask` endpoint and cached-answer behavior are unchanged.

The Python API allows one interactive question at a time across `/ask` and `/ask/stream`, regardless of client IP or whether the request comes from the frontend or directly through the API. Another request receives HTTP 429 with “A question is already in progress. Please try again later.” The slot is held while the question is processed and released after success or failure. Its file lock lives in `EXPERIMENT_DATA_DIR/interactive-ask.lock`, so API workers sharing that directory share the same limit.

In production (`NODE_ENV=production`), the frontend also rejects a second active `/api/ask` request from the same remote client IP. Loopback clients (`127.0.0.0/8` and `::1`) are exempt from this frontend check. The Docker Compose app API listens on loopback. The Compose frontend enables trusted Cloudflare client IP handling and secure session cookies for its local tunnel origin.

The production app also enforces rolling per-IP quotas for remote frontend questions: 3 per minute, 10 per 30 minutes, 15 per hour, and 25 per day. An accepted question consumes one quota entry even if its answer later fails; rejected or invalid requests do not. Quotas are stored in `EXPERIMENT_DATA_DIR/frontend-rate-limits.sqlite3`, so they survive service restarts. A quota rejection returns HTTP 429 with `Retry-After`. Set `FRONTEND_RATE_LIMIT_ENABLED=true` on the app to enable these quotas; the Docker Compose app sets it already. The frontend marks requests as production only when `NODE_ENV=production`. Loopback, development, and direct API requests are exempt.

“View trace” opens a panel in the app with the question's Langfuse observation timeline. Trace details are available only to the browser session that asked the question, so the Langfuse UI does not need to be reachable from the browser.
