const byId = (id) => document.getElementById(id);
const book = byId("scene-book");
const chapter = byId("scene-section");
const scene = byId("scene-select");
const mapBook = byId("map-book");
const overlap = byId("hide-overlaps");
const canvas = byId("scene-plot");
const colors = ["#2355a6", "#a84422", "#13775b"];

let scenes;
let books;
let selected;
let view;
let neighborsRequest;
let searchRequest;
let searchResults = [];
let mapRequest;
let points;
let displayedPoints = [];
let entityCardsVersion = "";

function activeVersion() {
  const queryVersion = new URLSearchParams(location.search).get("version");
  const hashVersion = new URLSearchParams(location.hash.slice(1)).get("version");
  const version = queryVersion || hashVersion || "";
  return version && version !== "legacy" ? version : "";
}

function versionedPath(path) {
  const version = activeVersion();
  if (!version) return path;
  return path + (path.includes("?") ? "&" : "?") + "version=" + encodeURIComponent(version);
}

function syncVersionChrome() {
  const version = activeVersion();
  const homeLink = document.querySelector(".masthead > a");
  if (homeLink) homeLink.href = version ? "/?version=" + encodeURIComponent(version) : "/";
  const heading = document.querySelector(".masthead h1");
  if (!heading) return;
  let badge = heading.querySelector(".version-badge");
  if (version === "teacher") {
    if (!badge) {
      badge = element("span", "Teacher-Generated", "version-badge");
      heading.append(badge);
    }
  } else if (badge) {
    badge.remove();
  }
}

function element(tag, content, className) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (className) node.className = className;
  return node;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

function route(nextView, id, hide = overlap.checked) {
  const params = new URLSearchParams({ view: nextView, scene: id });
  if (hide) params.set("hide", "1");
  const hashVersion = new URLSearchParams(location.hash.slice(1)).get("version");
  if (hashVersion && !new URLSearchParams(location.search).get("version")) {
    params.set("version", hashVersion);
  }
  return "#" + params;
}

function options(select, values, current) {
  select.replaceChildren(...values.map(([value, label]) => new Option(label, value)));
  select.value = current;
}

function sceneLabel(row) {
  return `Paragraph ${row.passages[0].paragraph} · ${row.summary.slice(0, 65)}`;
}

function summary(row) {
  const sources = element("details");
  sources.append(element("summary", `Source passages (${row.passages.length})`));
  const list = element("ol");
  for (const [index, passage] of row.passages.entries()) {
    const item = element("li");
    const link = element("a", `Passage ${index + 1} · Paragraph ${passage.paragraph}`);
    const cardsBase = entityCardsVersion
      ? "/entity-cards?version=" + encodeURIComponent(entityCardsVersion)
      : "/entity-cards";
    link.href = cardsBase + "#" + new URLSearchParams({ passage: passage.id });
    item.append(link);
    list.append(item);
  }
  sources.append(list);
  return [element("p", row.summary), sources];
}

function renderHits(container, hits, currentView) {
  container.replaceChildren(...hits.map((hit) => {
    const row = scenes.get(hit.id);
    const item = element("li");
    const link = element("a", `${row.book} · ${row.chapter}`);
    link.href = route(currentView, row.id);
    const score = `Cosine similarity ${hit.cosine_similarity.toFixed(3)}`;
    const shared = hit.shared_passages === undefined ? "" : ` · Shared passages ${hit.shared_passages}`;
    item.append(link, element("p", score + shared, "muted"), ...summary(row));
    return item;
  }));
}

async function renderNeighbors() {
  const status = byId("scene-neighbor-status");
  const list = byId("scene-neighbors");
  list.replaceChildren();
  status.textContent = "Finding similar scenes…";
  const controller = new AbortController();
  neighborsRequest = controller;
  try {
    const hits = await request(versionedPath(`/api/scene-neighbors/${encodeURIComponent(selected.id)}?hide_overlaps=${Number(overlap.checked)}`),
      { signal: controller.signal });
    if (controller.signal.aborted) return;
    renderHits(list, hits, "browse");
    status.textContent = hits.length ? "" : "No similar scenes match this filter.";
  } catch (error) {
    if (!controller.signal.aborted) status.textContent = error.message;
  }
}

function drawMap() {
  if (view !== "map" || !points?.length) return;
  canvas.hidden = false;
  const { width, height } = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const context = canvas.getContext("2d");
  context.scale(scale, scale);
  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const xMin = Math.min(...xs);
  const yMin = Math.min(...ys);
  const xSpan = Math.max(...xs) - xMin;
  const ySpan = Math.max(...ys) - yMin;
  const padding = 16;
  const unit = Math.min((width - 2 * padding) / (xSpan || 1), (height - 2 * padding) / (ySpan || 1));
  const xOffset = (width - xSpan * unit) / 2;
  const yOffset = (height - ySpan * unit) / 2;
  displayedPoints = points
    .filter((point) => !mapBook.value || scenes.get(point.id).book === mapBook.value)
    .map((point) => ({ id: point.id, x: xOffset + (point.x - xMin) * unit,
      y: height - yOffset - (point.y - yMin) * unit }));
  const resultIds = new Set(searchResults.map((hit) => hit.id));
  for (const point of displayedPoints) {
    context.beginPath();
    context.arc(point.x, point.y, 3, 0, 2 * Math.PI);
    context.fillStyle = colors[books.indexOf(scenes.get(point.id).book) % colors.length];
    context.globalAlpha = 0.65;
    context.fill();
  }
  context.globalAlpha = 1;
  for (const point of displayedPoints.filter(({ id }) => id === selected.id || resultIds.has(id))) {
    const active = point.id === selected.id;
    context.beginPath();
    context.arc(point.x, point.y, active ? 8 : 6, 0, 2 * Math.PI);
    context.strokeStyle = active ? "#181818" : "#825e00";
    context.lineWidth = active ? 3 : 2;
    context.stroke();
  }
  byId("scene-map-status").textContent = `${displayedPoints.length.toLocaleString()} scenes`;
}

async function renderMap() {
  if (points) {
    drawMap();
    return;
  }
  byId("scene-map-status").textContent = "Loading the embedding map…";
  try {
    mapRequest ||= request(versionedPath("/api/scene-map"));
    points = await mapRequest;
    if (points.length) drawMap();
    else byId("scene-map-status").textContent = "No scene vectors are available.";
  } catch (error) {
    mapRequest = undefined;
    byId("scene-map-status").textContent = error.message;
  }
}

function render() {
  const params = new URLSearchParams(location.hash.slice(1));
  view = ["browse", "search", "map"].includes(params.get("view")) ? params.get("view") : "browse";
  selected = scenes.get(params.get("scene")) || scenes.values().next().value;
  overlap.checked = params.get("hide") === "1";
  book.value = selected.book;
  const inBook = [...scenes.values()].filter((row) => row.book === selected.book);
  options(chapter, [...new Map(inBook.map((row) => [row.section, row.chapter]))], selected.section);
  options(scene, inBook.filter((row) => row.section === selected.section)
    .map((row) => [row.id, sceneLabel(row)]), selected.id);
  byId("selected-scene").replaceChildren(
    element("h2", `${selected.book} · ${selected.chapter}`), ...summary(selected));
  byId("scene-status").textContent = params.has("scene") && !scenes.has(params.get("scene"))
    ? "That scene is unavailable in this snapshot. Showing the first scene." : "";
  for (const tab of document.querySelectorAll("[data-view]")) {
    const active = tab.dataset.view === view;
    tab.href = route(tab.dataset.view, selected.id);
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
    byId(`scene-${tab.dataset.view}`).hidden = !active;
  }
  neighborsRequest?.abort();
  if (view === "browse") renderNeighbors();
  if (view === "search" && searchResults.length) renderHits(byId("scene-search-results"), searchResults, "search");
  if (view === "map") renderMap();
}

byId("scene-query-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = byId("scene-query").value.trim();
  const status = byId("scene-search-status");
  const list = byId("scene-search-results");
  searchRequest?.abort();
  list.replaceChildren();
  searchResults = [];
  if (!query) {
    status.textContent = "Enter a search query.";
    return;
  }
  const controller = new AbortController();
  searchRequest = controller;
  status.textContent = "Searching scene summaries…";
  try {
    const { hits } = await request(versionedPath("/api/scene-search"), { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, k: 10 }), signal: controller.signal });
    if (controller.signal.aborted) return;
    searchResults = hits.filter((hit) => scenes.has(hit.id));
    renderHits(list, searchResults, "search");
    status.textContent = searchResults.length ? "" : "No matching scenes in this snapshot.";
    drawMap();
  } catch (error) {
    if (!controller.signal.aborted) status.textContent = error.message;
  }
});

book.addEventListener("change", () => {
  const first = [...scenes.values()].find((row) => row.book === book.value);
  location.hash = route(view, first.id);
});
chapter.addEventListener("change", () => {
  const first = [...scenes.values()].find((row) => row.book === book.value && row.section === chapter.value);
  location.hash = route(view, first.id);
});
scene.addEventListener("change", () => { location.hash = route(view, scene.value); });
overlap.addEventListener("change", () => { location.hash = route(view, selected.id); });
mapBook.addEventListener("change", drawMap);
new ResizeObserver(drawMap).observe(byId("scene-map"));
canvas.addEventListener("click", (event) => {
  let nearest;
  let distance = 12;
  for (const point of displayedPoints) {
    const current = Math.hypot(point.x - event.offsetX, point.y - event.offsetY);
    if (current < distance) {
      nearest = point;
      distance = current;
    }
  }
  if (nearest) location.hash = route(view, nearest.id);
});

syncVersionChrome();
try {
  const data = await request(versionedPath("/api/scenes"));
  entityCardsVersion = data.entity_cards_version || "";
  if (!data.scenes.length) throw new Error("No scene summaries are available.");
  scenes = new Map(data.scenes.map((row) => [row.id, row]));
  books = [...new Set(data.scenes.map((row) => row.book))];
  options(book, books.map((name) => [name, name]), books[0]);
  options(mapBook, [["", "All books"], ...books.map((name) => [name, name])], "");
  byId("scene-map-legend").replaceChildren(...books.map((name, index) => {
    const item = element("li");
    item.append(element("span", "●", `scene-book-color-${index % colors.length}`), ` ${name}`);
    return item;
  }));
  byId("scene-source").textContent = `${scenes.size.toLocaleString()} scene summaries · ${data.collection}`;
  byId("scene-explorer").hidden = false;
  window.addEventListener("hashchange", render);
  render();
} catch (error) {
  byId("scene-status").textContent = error.message;
}
