const $ = (id) => document.getElementById(id);
const fmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 });
let directory;
let activeRequest;
let lastSemantic;
const savedRoutes = {};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function link(text, href) {
  const anchor = element("a", text);
  anchor.href = href;
  return anchor;
}

function route(tab, values = {}) {
  return "#" + new URLSearchParams({ tab, ...values });
}

function reader(row) {
  return link("Read source", "/entity-cards#" + new URLSearchParams({ passage: row.id, pane: "reader" }));
}

async function request(path, options) {
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The explorer returned an error.");
  return result;
}

function locationLabel(row) {
  return [row.book, row.chapter].filter(Boolean).join(" · ");
}

function status(tab, message, error = false) {
  const node = $(tab + "-status");
  node.textContent = message;
  node.className = error ? "error" : "muted";
}

function resultCard(row, metadata, actions) {
  const item = element("li");
  item.append(element("h3", locationLabel(row)), element("p", metadata, "score-line"),
    element("p", row.text.slice(0, 300) + (row.text.length > 300 ? "…" : "")));
  const links = element("div", undefined, "passage-actions");
  links.append(reader(row), ...actions);
  item.append(links);
  return item;
}

async function renderSemantic(params, signal) {
  const query = params.get("q") || "";
  const k = Number(params.get("k") || 5);
  $("query").value = query;
  $("limit").value = k;
  $("rankings").hidden = true;
  if (!query.trim()) {
    status("semantic", "");
    return;
  }

  status("semantic", "Searching and reranking passages…");
  const input = JSON.stringify({ query, k });
  const result = lastSemantic?.input === input ? lastSemantic.result :
    await request("/api/semantic-search", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: input, signal,
    });
  if (signal.aborted) return;
  lastSemantic = { input, result };
  if (!result.candidates.length) {
    status("semantic", "No passages returned.");
    return;
  }

  const positions = new Map(result.candidates.map((row, index) => [row.id, index]));
  const finalRanks = new Map(result.hits.map((id, index) => [id, index + 1]));
  function card(row) {
    const finalRank = finalRanks.get(row.id);
    const scores = [
      `Candidate #${positions.get(row.id) + 1}`,
      finalRank ? `Final #${finalRank}` : null,
      `Cosine ${fmt.format(row.cosine_similarity)}`,
      `Reranker ${fmt.format(row.score)}`,
    ].filter(Boolean);
    return resultCard(row, scores.join(" · "), [
      link("Find neighbors", route("neighbors", { passage: row.id })),
    ]);
  }
  $("candidates").replaceChildren(...result.candidates.map(card));
  $("reranked").replaceChildren(...result.hits.map((id) => card(result.candidates[positions.get(id)])));
  $("rankings").hidden = false;
  status("semantic", `${result.candidates.length} candidates · ${result.hits.length} final results`);
}

function options(id, entries, selected) {
  $(id).replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
  if (entries.some(([value]) => value === selected)) $(id).value = selected;
}

function distinct(rows, field) {
  return [...new Set(rows.map((row) => row[field] || ""))];
}

function updateSelectors(params) {
  const rows = directory.passages;
  const seed = rows.find((row) => row.id === params.get("passage"));
  const books = distinct(rows, "book").map((book) => [book, book]);
  options("source-book", books, seed?.book || params.get("source"));
  const inBook = rows.filter((row) => row.book === $("source-book").value);
  const chapters = distinct(inBook, "chapter").map((chapter) => [chapter, chapter || "Untitled"]);
  options("chapter", chapters, seed ? seed.chapter || "" : params.get("chapter"));
  const inChapter = inBook.filter((row) => (row.chapter || "") === $("chapter").value);
  options("seed", [["", "Choose a passage"], ...inChapter.map((row, index) =>
    [row.id, `Passage ${index + 1} · Paragraph ${row.paragraph}`])], seed?.id);
  options("filter", [["", "All books"], ...books], params.get("book"));
}

async function renderNeighbors(params, signal) {
  $("neighbors-results").replaceChildren();
  $("seed-preview").replaceChildren();
  status("neighbors", "Loading passages…");
  if (!directory) directory = await request("/api/embeddings", { signal });
  if (signal.aborted) return;
  updateSelectors(params);
  $("neighbors-form").hidden = false;
  const passage = $("seed").value;
  const book = $("filter").value;
  if (!passage) {
    const missing = params.has("passage");
    status("neighbors", missing ? "This passage is unavailable in the current collection." : "", missing);
    return;
  }
  status("neighbors", "Finding nearby passages…");
  const result = await request("/api/neighbors/" + encodeURIComponent(passage) + "?" +
    new URLSearchParams({ book }), { signal });
  if (signal.aborted) return;
  const preview = element("details", undefined, "seed-preview");
  preview.open = true;
  preview.append(element("summary", `Selected passage · ${locationLabel(result.seed)}`),
    element("p", result.seed.text), reader(result.seed));
  $("seed-preview").replaceChildren(preview);
  $("neighbors-results").replaceChildren(...result.hits.map((row) =>
    resultCard(row, `Cosine ${fmt.format(row.cosine_similarity)}`, [
      link("Find neighbors", route("neighbors", { passage: row.id, book })),
    ])));
  status("neighbors", result.hits.length ? `${result.hits.length} nearest passages` : "No neighbors match this filter.");
}

async function render() {
  activeRequest?.abort();
  activeRequest = new AbortController();
  const { signal } = activeRequest;
  const params = new URLSearchParams(location.hash.slice(1));
  const tab = params.get("tab") === "neighbors" ? "neighbors" : "semantic";
  savedRoutes[tab] = location.hash || route(tab);
  for (const name of ["semantic", "neighbors"]) {
    const active = name === tab;
    $(name).hidden = !active;
    const anchor = $(name + "-tab");
    anchor.href = savedRoutes[name] || route(name);
    if (active) anchor.setAttribute("aria-current", "page");
    else anchor.removeAttribute("aria-current");
  }

  try {
    if (tab === "semantic") await renderSemantic(params, signal);
    else await renderNeighbors(params, signal);
  } catch (error) {
    if (!signal.aborted) status(tab, error.message, true);
  }
}

$("query-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const q = $("query").value.trim();
  if (!q) {
    status("semantic", "Enter a search query.", true);
    return;
  }
  const next = route("semantic", { q, k: $("limit").value });
  if (next === location.hash) render();
  else location.hash = next;
});

$("neighbors-form").addEventListener("change", (event) => {
  const next = { book: $("filter").value, source: $("source-book").value };
  if (event.target.id !== "source-book") next.chapter = $("chapter").value;
  if (["seed", "filter"].includes(event.target.id) && $("seed").value) next.passage = $("seed").value;
  location.hash = route("neighbors", next);
});

window.addEventListener("hashchange", render);
request("/api/embeddings").then((result) => {
  directory = result;
  $("embedding-source").textContent = `Collection · ${result.collection}`;
}, () => {});
render();
