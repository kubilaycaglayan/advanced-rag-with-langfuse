const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 });
let activeRequests;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function request(route, query, signal, k = 5) {
  const response = await fetch(`/api/${route}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, k }),
    signal,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The retrieval request failed.");
  if (signal.aborted) throw signal.reason;
  byId("retrieval-source").textContent = `Pipeline ${result.pipeline} · ${result.collection}`;
  return result;
}

function resultCard(row, metrics) {
  const item = element("li", "");
  item.dataset.passage = row.id;
  const source = element("a", [row.book, row.chapter].filter(Boolean).join(" · ") || "Read source");
  source.href = "/entity-cards#" + new URLSearchParams({ passage: row.id, pane: "reader" });
  item.append(source, element("p", metrics, "muted"), element("p", row.text));
  return item;
}

function markOverlap() {
  const keyword = Array.from(byId("keyword-results").children);
  const semantic = Array.from(byId("semantic-results").children);
  const shared = new Set(semantic.map((item) => item.dataset.passage));
  const overlap = new Set(keyword.map((item) => item.dataset.passage).filter((id) => shared.has(id)));
  for (const item of [...keyword, ...semantic]) {
    if (overlap.has(item.dataset.passage)) {
      item.classList.add("shared-hit");
      item.prepend(element("span", "In both rankings", "shared-hit-label"));
    }
  }
}

async function loadResults(view, query, route, signal, render, k) {
  const status = byId(`${view}-status`);
  const results = byId(`${view}-results`);
  results.replaceChildren();
  status.textContent = query ? "Loading…" : "";
  if (!query) return;
  try {
    render(await request(route, query, signal, k), status, results);
  } catch (error) {
    if (!signal.aborted) status.textContent = error.message;
  }
}

function renderKeyword(data, status, results) {
  const terms = data.terms.map(({term, passages}) => `${term} (${number.format(passages)})`);
  const summary = terms.length ? `Normalized terms (passage counts): ${terms.join(", ")}.` : "No content words in this query.";
  status.textContent = data.hits.length ? summary : `${summary} No BM25 matches.`;
  results.replaceChildren(...data.hits.map((row) => resultCard(row,
    `BM25 ${number.format(row.keyword_score)} · Matched: ${row.matched_terms.join(", ")}`)));
}

function renderSemantic(data, status, results) {
  const ranks = new Map(data.candidates.map((row, index) => [row.id, { row, rank: index + 1 }]));
  status.textContent = data.hits.length ? `Ranked by the ${data.pipeline} cross-encoder.` : "No semantic matches.";
  results.replaceChildren(...data.hits.map((id) => {
    const {row, rank} = ranks.get(id);
    return resultCard(row,
      `Cross-encoder ${number.format(row.score)} · Cosine ${number.format(row.cosine_similarity)} (rank ${rank})`);
  }));
}

function renderLookup(data, status, results) {
  status.textContent = data.matches.length
    ? (data.likely ? `Likely spelling: ${data.likely}` : "Suggestions from capitalized words in the passages.")
    : "No close spellings found.";
  for (const match of data.matches) {
    const item = element("li", "");
    item.append(
      element("strong", match.book_spelling + (match.same ? " (matches input)" : "")),
      element("p", `${number.format(match.mentions)} occurrences of this spelling.`),
      element("p", match.as_full_name
        ? `${match.full_name} occurs ${number.format(match.as_full_name)} times among ${number.format(match.pair_occurrences)} pairings.`
        : "No two-word pairing found."),
    );
    results.append(item);
  }
}

function renderQuestion(data, status, results) {
  status.textContent = data.replacements.length ? `Name rewrites applied by ${data.pipeline}.` : "No name rewrites.";
  byId("question-preview").replaceChildren(
    element("p", `Original: ${data.question}`),
    element("p", `Normalized: ${data.normalized}`),
  );
  for (const row of data.replacements) {
    const item = element("li", "");
    item.append(
      element("strong", `${row.from} → ${row.to}`),
      element("p", `${row.from} occurs ${row.original_mentions} times (below the 20-occurrence threshold). ` +
        `The closest spelling, ${row.book_spelling}, occurs ${row.mentions} times.`),
    );
    if (row.as_full_name) item.append(element("p", `${row.to} occurs ${row.as_full_name} times as a two-word pairing.`));
    results.append(item);
  }
}

function readParams() {
  return new URLSearchParams(location.hash.slice(1));
}

async function render() {
  activeRequests?.abort();
  activeRequests = new AbortController();
  const {signal} = activeRequests;
  const params = readParams();
  const names = params.get("tab") === "names";
  byId("search").hidden = names;
  byId("names").hidden = !names;
  byId(names ? "names-tab" : "search-tab").setAttribute("aria-current", "page");
  byId(names ? "search-tab" : "names-tab").removeAttribute("aria-current");
  for (const tab of ["search", "names"]) {
    params.set("tab", tab);
    byId(`${tab}-tab`).href = "#" + params;
  }
  for (const id of ["query", "name", "question"]) byId(id).value = params.get(id) || "";
  const limit = Number(params.get("limit"));
  const k = Number.isInteger(limit) && limit >= 1 && limit <= 10 ? limit : 5;
  byId("limit").value = k;
  if (names) {
    byId("question-preview").replaceChildren();
    await Promise.all([
      loadResults("lookup", byId("name").value.trim(), "name-lookup", signal, renderLookup),
      loadResults("question", byId("question").value.trim(), "question-names", signal, renderQuestion),
    ]);
  } else {
    const query = byId("query").value.trim();
    await Promise.all([
      loadResults("keyword", query, "keyword-search", signal, renderKeyword, k),
      loadResults("semantic", query, "semantic-search", signal, renderSemantic, k),
    ]);
    if (!signal.aborted) markOverlap();
  }
}

for (const [form, tab, fields] of [
  ["search-form", "search", ["query", "limit"]],
  ["lookup-form", "names", ["name"]],
  ["question-form", "names", ["question"]],
]) {
  byId(form).addEventListener("submit", (event) => {
    event.preventDefault();
    const params = readParams();
    params.set("tab", tab);
    for (const field of fields) params.set(field, byId(field).value.trim());
    const hash = "#" + params;
    if (location.hash === hash) render();
    else location.hash = hash;
  });
}

window.addEventListener("hashchange", render);
render();
