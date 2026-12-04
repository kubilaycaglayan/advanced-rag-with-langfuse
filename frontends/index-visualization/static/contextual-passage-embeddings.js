const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 });
const form = byId("search-form");
const queryInput = byId("query");
const limitInput = byId("limit");
const rankingInput = byId("ranking");
const status = byId("comparison-status");
const results = byId("comparison-results");
const source = byId("data-source");
let activeRequest;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function ranks(rows) {
  return new Map(rows.map((row, index) => [row.id, index + 1]));
}

function movement(plainRank, contextualRank, k) {
  if (plainRank === undefined) return `Plain rank outside top ${k}`;
  if (contextualRank === undefined) return `Contextual rank outside top ${k}`;
  const delta = plainRank - contextualRank;
  const change = delta === 0 ? "unchanged" : `${delta > 0 ? "up" : "down"} ${Math.abs(delta)}`;
  return `Plain #${plainRank} → Contextual #${contextualRank} · ${change}`;
}

function resultCard(row, rank, plainRank, contextualRank, k) {
  const item = element("li", "");
  if (plainRank !== undefined && contextualRank !== undefined) item.classList.add("shared-hit");

  const link = element("a", [row.book, row.chapter].filter(Boolean).join(" · ") || "Read source");
  link.href = "/entity-cards#" + new URLSearchParams({ passage: row.id, pane: "reader" });
  const cosine = `Cosine ${number.format(row.cosine_similarity)} · Cosine rank #${row.cosine_rank}`;
  const scores = row.rerank_score === undefined
    ? cosine
    : `Cross-encoder rank #${rank} · Score ${number.format(row.rerank_score)} · ${cosine}`;
  const context = document.createElement("details");
  context.append(
    element("summary", "Stored scene context"),
    element("p", row.context || "No scene context is available for this passage."),
  );
  item.append(
    link,
    element("p", movement(plainRank, contextualRank, k), "shared-hit-label"),
    element("p", scores, "muted"),
    element("p", row.text),
    context,
  );
  return item;
}

async function render() {
  activeRequest?.abort();
  activeRequest = new AbortController();
  const { signal } = activeRequest;
  const params = new URLSearchParams(location.hash.slice(1));
  const query = (params.get("query") || "").trim();
  const limit = Number(params.get("limit"));
  const k = Number.isInteger(limit) && limit >= 1 && limit <= 10 ? limit : 5;
  const ranking = params.get("ranking") === "reranked" ? "reranked" : "cosine";
  queryInput.value = query;
  limitInput.value = k;
  rankingInput.value = ranking;
  results.hidden = true;
  source.hidden = true;
  status.textContent = query ? "Comparing rankings…" : "";
  if (!query) return;

  try {
    const response = await fetch("/api/contextual-search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, k, ranking }),
      signal,
    });
    const data = await response.json();
    if (signal.aborted) return;
    if (!response.ok) throw new Error(data.error || "The comparison request failed.");

    const plain = ranks(data.plain);
    const contextual = ranks(data.contextual);
    const overlap = data.plain.filter((row) => contextual.has(row.id)).length;
    for (const side of ["plain", "contextual"]) {
      byId(`${side}-results`).replaceChildren(...data[side].map((row, index) =>
        resultCard(row, index + 1, plain.get(row.id), contextual.get(row.id), k)));
    }
    status.textContent = data.ranking === "reranked"
      ? `Shared results: ${overlap}. Cross-encoder ranks up to ${data.candidate_limit} cosine candidates per collection.`
      : `Shared results: ${overlap}.`;
    byId("model").textContent = `Models from pipeline ${data.model_pipeline} · Experimental snapshots`;
    byId("plain-collection").textContent = `Passage text: ${data.plain_collection}`;
    byId("contextual-collection").textContent = `Scene context + passage text: ${data.contextual_collection}`;
    results.hidden = false;
    source.hidden = false;
  } catch (error) {
    if (!signal.aborted) status.textContent = error.message;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const query = queryInput.value.trim();
  if (!query) return;
  const params = new URLSearchParams({ query, limit: limitInput.value, ranking: rankingInput.value });
  if (location.hash.slice(1) === params.toString()) render();
  else location.hash = params.toString();
});
rankingInput.addEventListener("change", () => {
  if (queryInput.value.trim()) form.requestSubmit();
});
window.addEventListener("hashchange", render);
render();
