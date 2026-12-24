const $ = (selector) => document.querySelector(selector);
const workspace = $(".workspace");
const directory = $("#directory");
const cardPane = $("#card");
const reader = $("#reader");
const search = $("#search");
const type = $("#type");
const sort = $("#sort");
const indexSelect = $("#index");
const indexFilter = $("#index-filter");
const more = $("#more");
const pageSize = 60;
const tabs = ["Claims", "Relationships", "Passages", "Graph"];
const number = new Intl.NumberFormat();
const collator = new Intl.Collator(undefined, { sensitivity: "base" });

let catalog;
let defaultIndex = "current";
let loadedIndex = "";
let loadedVersion;
let indexOptions = [];
let resultLimit = pageSize;
let shownCard;
let shownReader;
let catalogToken = 0;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function state() {
  const params = new URLSearchParams(location.hash.slice(1));
  return {
    version: params.get("version") || "",
    index: params.get("index") || "",
    card: params.get("card") || "",
    passage: params.get("passage") || "",
    evidence: params.get("evidence") || "",
    tab: tabs.find((tab) => tab === params.get("tab")) || tabs[0],
    pane: params.get("pane") || (params.has("passage") ? "reader" : params.has("card") ? "card" : "directory"),
  };
}

function activeVersion() {
  const queryVersion = new URLSearchParams(location.search).get("version");
  const version = queryVersion || state().version || "";
  return version && version !== "legacy" ? version : "";
}

function versionQuery(path) {
  const version = activeVersion();
  if (!version) return path;
  return path + (path.includes("?") ? "&" : "?") + "version=" + encodeURIComponent(version);
}

function syncVersionChrome() {
  const version = activeVersion();
  const homeLink = $(".index-navigation a");
  if (homeLink) homeLink.href = version ? "/?version=" + encodeURIComponent(version) : "/";
  const heading = $(".masthead h1");
  if (!heading) return;
  let badge = heading.querySelector(".version-badge");
  if (version === "teacher") {
    if (!badge) {
      badge = el("span", "Teacher-Generated", "version-badge");
      heading.append(badge);
    }
  } else if (badge) {
    badge.remove();
  }
}

function effectiveIndex() {
  const requested = state().index;
  if (requested && (!indexOptions.length || indexOptions.some((option) => option.id === requested))) return requested;
  return defaultIndex;
}

function api(path) {
  const withIndex = path + (path.includes("?") ? "&" : "?") + "index=" + encodeURIComponent(effectiveIndex());
  return versionQuery(withIndex);
}

function href(next) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(next)) {
    if (value && !(key === "tab" && value === tabs[0])) params.set(key, value);
  }
  return "#" + params.toString();
}

function link(text, changes, className) {
  const node = el("a", text, className);
  node.href = href({ ...state(), ...changes });
  node.dataset.route = JSON.stringify(changes);
  return node;
}

function entityLink(entity, className) {
  return link(entity.name, { card: entity.key, tab: tabs[0], pane: "card" }, className);
}

async function get(path) {
  const response = await fetch(path);
  let data;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new Error(data?.error || (response.status === 404 ? "This item could not be found." : "The explorer server returned an error."));
  }
  return data;
}

function renderDirectory() {
  if (!catalog) return;
  const terms = search.value.toLocaleLowerCase().trim().split(/\s+/);
  const selected = state().card;
  const matches = catalog.cards.filter((card) =>
    (!type.value || card.types.includes(type.value)) &&
    terms.every((term) => [card.name, card.key, ...card.aliases, ...(card.search_names || [])].some((name) => name.toLocaleLowerCase().includes(term)))
  );
  matches.sort((a, b) => {
    const nameOrder = collator.compare(a.name, b.name);
    return sort.value === "name" ? nameOrder : b.mentions - a.mentions || nameOrder;
  });
  $("#result-count").textContent = matches.length ? `${number.format(matches.length)} entities` : "No matching entities.";
  const items = matches.slice(0, resultLimit).map((card) => {
    const item = el("li");
    const anchor = entityLink(card);
    if (card.key === selected) anchor.setAttribute("aria-current", "true");
    anchor.append(el("small", card.types.join(", ")), el("span", number.format(card.mentions), "mentions"));
    anchor.lastChild.title = "Mentions";
    item.append(anchor);
    return item;
  });
  $("#results").replaceChildren(...items);
  more.hidden = resultLimit >= matches.length;
}

function locationLabel(passage) {
  const chapter = passage.chapter || passage.section;
  const start = passage.paragraph;
  const end = passage.paragraph_end ?? start;
  const range = start == null ? "" : end !== start ? `Paragraphs ${start}–${end}` : `Paragraph ${start}`;
  const parts = passage.part == null ? "" : `parts ${passage.part}–${passage.part_end ?? passage.part}`;
  return [chapter, range, parts].filter(Boolean).join(" · ");
}

function passageLink(passage, evidence = "") {
  return link(locationLabel(passage) || passage.id, { passage: passage.id, evidence, pane: "reader" });
}

function passageGroups(passages) {
  const groups = el("div", undefined, "passage-groups");
  let book, list;
  for (const passage of passages) {
    if (!list || book !== passage.book) {
      book = passage.book;
      list = el("ul", undefined, "passage-list");
      groups.append(el("h4", book), list);
    }
    const item = el("li");
    item.append(passageLink(passage));
    list.append(item);
  }
  if (!list) groups.append(el("p", "No passages are attached.", "muted"));
  return groups;
}

function evidenceLinks(passages) {
  const evidence = passages.map((passage) => passage.id).join(",");
  const list = el("ul", undefined, "evidence-list");
  for (const passage of passages) {
    const item = el("li");
    item.append(passageLink(passage, evidence));
    list.append(item);
  }
  return list;
}

function structuredClaim(claim) {
  const item = el("li");
  item.append(el("p", claim.text));
  item.append(el("small", `${claim.validation} (source integrity only) · extraction: ${claim.support_assessment.status} · manual review: ${claim.manual_review}`));
  item.append(el("p", claim.support_assessment.reason, "muted"));
  if (claim.support_references.length) {
    const first = claim.support_references[0];
    item.append(passageLink(first, claim.support_references.map(p => p.id).join(",")));
    const support = el("details");
    support.append(el("summary", "Supporting evidence"), evidenceLinks(claim.support_references));
    for (const span of claim.evidence) support.append(el("blockquote", span.quote));
    item.append(support);
  }
  const context = el("details");
  context.append(el("summary", "Extraction context (not all evidence)"), evidenceLinks(claim.context_references));
  item.append(context);
  return item;
}

function topicClaimsView(card) {
  const root = el("div");
  const claims = new Map(card.claims.map(c => [c.id, c]));
  const relations = new Map(card.relationships.map(r => [r.id, r]));
  const names = new Map(card.name_records.map(n => [n.id, n]));
  for (const topic of card.topics) {
    const section = el("section");
    section.append(el("h3", topic.name));
    const direct = el("ul", undefined, "entries");
    for (const id of topic.names || []) {
      const name = names.get(id);
      if (name && !name.claim_id) {
        const entry = el("li");
        entry.append(el("p", `${name.usage.replaceAll("_", " ")}: ${name.text}`), evidenceLinks(name.support_references));
        direct.append(entry);
      }
    }
    for (const id of topic.claims) if (claims.has(id)) direct.append(structuredClaim(claims.get(id)));
    section.append(direct);
    for (const id of topic.relationships) {
      const relation = relations.get(id);
      if (!relation) continue;
      const group = el("details");
      const summary = el("summary");
      const subject = relation.from === card.key ? card.name : relation.other.name;
      const object = relation.to === card.key ? card.name : relation.other.name;
      summary.append(el("strong", `${subject} ${relation.predicate.replaceAll("_", " ")} ${object}`),
        el("span", ` · ${relation.qualification}`));
      group.append(summary);
      const children = el("ul", undefined, "entries");
      for (const cid of relation.claims) if (claims.has(cid)) children.append(structuredClaim(claims.get(cid)));
      group.append(children);
      section.append(group);
    }
    root.append(section);
  }
  return root.childElementCount ? root : el("p", "No supported topic information.", "muted");
}

function claimsView(card) {
  if (card.format === "entity-claims-v2") return topicClaimsView(card);
  const list = el("ol", undefined, "entries");
  for (const claim of card.claims) {
    const item = el("li");
    item.append(el("p", claim.text));
    if (!claim.windows.length) {
      item.append(el("small", "Source window unavailable"));
    } else {
      const details = el("details");
      details.append(el("summary", claim.windows.length === 1 ? "Extraction context (not claim-specific evidence)" : `${claim.windows.length} extraction-context windows`));
      for (const window of claim.windows) {
        details.append(el("h4", window[0].book), evidenceLinks(window));
      }
      item.append(details);
    }
    list.append(item);
  }
  return list.childElementCount ? list : el("p", "No extracted claims.", "muted");
}

function relationshipEndpoint(card, relationship) {
  const contents = document.createDocumentFragment();
  if (relationship.from === card.key) contents.append(el("span", relationship.label, "relation"));
  contents.append(relationship.hasCard ? entityLink(relationship.other) : el("span", relationship.other.name, "plain-node"));
  if (relationship.to === card.key) contents.append(el("span", relationship.label + " " + card.name, "relation"));
  return contents;
}

function relationshipsView(card, graph = false) {
  const list = el("ul", undefined, graph ? "graph-branches" : "entries");
  for (const relationship of card.relationships) {
    const item = el("li");
    item.append(relationshipEndpoint(card, relationship));
    if (relationship.passages.length) {
      const details = el("details");
      const count = relationship.passages.length;
      details.append(el("summary", `${count} ${card.format === "entity-claims-v2" ? "supporting" : "extraction-context"} ${count === 1 ? "passage" : "passages"}`),
        passageGroups(relationship.passages));
      item.append(details);
    }
    list.append(item);
  }
  if (!list.childElementCount) return el("p", "No recorded relationships.", "muted");
  if (!graph) return list;
  const network = el("div", undefined, "graph");
  network.append(el("strong", card.name, "graph-root"), list);
  return network;
}

async function renderCard(route) {
  const key = JSON.stringify([loadedIndex, route.card, route.tab]);
  if (shownCard === key) return;
  shownCard = key;
  if (!route.card) {
    cardPane.replaceChildren(el("p", "Select an entity to explore its claims, relationships, and passages.", "empty"));
    return;
  }
  cardPane.scrollTop = 0;
  cardPane.replaceChildren(el("p", "Loading entity…", "muted"));
  try {
    const card = await get(api("/api/card/" + encodeURIComponent(route.card)));
    if (shownCard !== key) return;
    const header = el("header", undefined, "entity-header");
    header.append(el("p", card.types.join(" · "), "eyebrow"), el("h2", card.name),
      el("p", `${number.format(card.mentions)} mentions`, "muted"));
    if (card.aliases.length) header.append(el("p", "Aliases: " + card.aliases.join(", "), "aliases"));
    const nav = el("nav", undefined, "tabs");
    nav.setAttribute("aria-label", "Entity views");
    const counts = [card.claims.length, card.relationships.length, card.passages.length];
    for (const [index, tab] of tabs.entries()) {
      const label = counts[index] === undefined ? tab : `${tab} ${number.format(counts[index])}`;
      const anchor = link(label, { tab, pane: "card" });
      if (tab === route.tab) anchor.setAttribute("aria-current", "page");
      nav.append(anchor);
    }
    const views = {
      Claims: () => claimsView(card),
      Relationships: () => relationshipsView(card),
      Passages: () => passageGroups(card.passages),
      Graph: () => relationshipsView(card, true),
    };
    cardPane.replaceChildren(header, nav, views[route.tab]());
  } catch (error) {
    if (shownCard === key) cardPane.replaceChildren(el("p", error.message, "error"));
  }
}

function passageNavigation(row, evidence) {
  const nav = el("nav", undefined, "reading-nav");
  nav.setAttribute("aria-label", "Reading order");
  for (const [id, label] of [[row.previous, "Previous"], [row.next, "Next"]]) {
    if (id) nav.append(link(label, { passage: id, evidence, pane: "reader" }, "button"));
    else {
      const button = el("button", label);
      button.disabled = true;
      nav.append(button);
    }
  }
  return nav;
}

async function renderReader(route) {
  const key = JSON.stringify([loadedIndex, route.passage, route.evidence, route.card, route.tab]);
  if (shownReader === key) return;
  shownReader = key;
  const title = el("h2", "Passage reader");
  if (!route.passage) {
    reader.replaceChildren(title, el("p", "Select a passage to read the original text.", "empty"));
    return;
  }
  reader.scrollTop = 0;
  reader.replaceChildren(title, el("p", "Loading passage…", "muted"));
  try {
    const row = await get(api("/api/passage/" + encodeURIComponent(route.passage)));
    if (shownReader !== key) return;
    const article = el("article", undefined, "original");
    article.append(el("h3", row.book), el("p", locationLabel(row), "muted"),
      passageNavigation(row, route.evidence), el("p", row.text, "passage-text"));
    const embeddings = el("a", "Find passage neighbors");
    embeddings.href = "/passage-embeddings#" + new URLSearchParams({ tab: "neighbors", passage: row.id });
    article.append(embeddings);
    const backlinks = el("section", undefined, "backlinks");
    backlinks.append(el("h3", "Cards linked to this passage"));
    const list = el("ul");
    for (const entity of row.cards) {
      const item = el("li");
      item.append(entityLink(entity));
      list.append(item);
    }
    backlinks.append(row.cards.length ? list : el("p", "No cards reference this passage.", "muted"));
    reader.replaceChildren(title, article, backlinks);
    if (route.evidence) {
      const ids = route.evidence.split(",");
      const window = el("nav", undefined, "window");
      window.setAttribute("aria-label", "Selected source passages");
      window.append(el("strong", "Selected source passages"));
      for (const [index, id] of ids.entries()) {
        const anchor = link(`Passage ${index + 1}`, { passage: id, pane: "reader" });
        if (id === route.passage) anchor.setAttribute("aria-current", "page");
        window.append(anchor);
      }
      article.before(window);
    }
  } catch (error) {
    if (shownReader === key) reader.replaceChildren(title, el("p", error.message, "error"));
  }
}

async function loadIndexes() {
  syncVersionChrome();
  const meta = await get(versionQuery("/api/indexes"));
  loadedVersion = activeVersion();
  defaultIndex = meta.default || "current";
  indexOptions = meta.indexes || [];
  if (indexOptions.length < 2) {
    indexFilter.hidden = true;
    indexSelect.replaceChildren();
    return;
  }
  indexSelect.replaceChildren(...indexOptions.map((option) => {
    const node = new Option(`${option.label} · ${number.format(option.cards)} entities`, option.id);
    node.title = `${number.format(option.relationships)} relationships · ${option.snapshot}`;
    return node;
  }));
  const requested = state().index;
  indexSelect.value = requested && indexOptions.some((option) => option.id === requested) ? requested : defaultIndex;
  indexFilter.hidden = false;
}

async function loadCatalog() {
  const token = ++catalogToken;
  const data = await get(api("/api/index"));
  if (token !== catalogToken) return;
  catalog = data;
  loadedIndex = data.index || effectiveIndex();
  if (indexSelect.options.length) indexSelect.value = loadedIndex;
  const currentType = type.value;
  const types = [...new Set(catalog.cards.flatMap((card) => card.types))].sort(collator.compare);
  type.replaceChildren(new Option("All types", ""));
  for (const name of types) type.add(new Option(name, name));
  type.value = types.includes(currentType) ? currentType : "";
  resultLimit = pageSize;
  const active = indexOptions.find((option) => option.id === loadedIndex);
  $("#source-info").replaceChildren(
    el("p", `${number.format(catalog.cards.length)} entities · ${number.format(catalog.relationshipCount)} relationships · ${number.format(catalog.passageCount)} linked passages`),
    el("h2", "Index"), el("code", active ? `${active.label} · ${active.snapshot}` : catalog.snapshot),
    el("h2", "Passage collection"), el("code", catalog.collection)
  );
}

async function ensureCatalog() {
  syncVersionChrome();
  if (loadedVersion !== activeVersion()) {
    catalog = undefined;
    loadedIndex = "";
    try {
      await loadIndexes();
    } catch (error) {
      $("#result-count").textContent = error.message;
      return false;
    }
  }
  if (catalog && loadedIndex === effectiveIndex()) return true;
  try {
    await loadCatalog();
    return true;
  } catch (error) {
    $("#result-count").textContent = error.message;
    return false;
  }
}

async function render() {
  const route = state();
  workspace.dataset.pane = ["directory", "card", "reader"].includes(route.pane) ? route.pane : "directory";
  for (const button of document.querySelectorAll(".mobile-nav button")) {
    button.setAttribute("aria-pressed", String(button.dataset.pane === workspace.dataset.pane));
  }
  if (!(await ensureCatalog())) return;
  renderDirectory();
  renderCard(route);
  renderReader(route);
}

// Rebase navigation on the current view so visible links from older panes retain the other pane's selection.
document.addEventListener("click", (event) => {
  const anchor = event.target.closest("a[data-route]");
  if (!anchor || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  location.hash = href({ ...state(), ...JSON.parse(anchor.dataset.route) });
});

$(".mobile-nav").addEventListener("click", (event) => {
  const pane = event.target.closest("button")?.dataset.pane;
  if (pane) location.hash = href({ ...state(), pane });
});
indexSelect.addEventListener("change", () => {
  const route = state();
  const changes = { index: indexSelect.value === defaultIndex ? "" : indexSelect.value, card: "" };
  if (route.pane === "card") changes.pane = "directory";
  location.hash = href({ ...route, ...changes });
});
for (const [control, event] of [[search, "input"], [type, "change"], [sort, "change"]]) {
  control.addEventListener(event, () => {
    resultLimit = pageSize;
    directory.scrollTop = 0;
    renderDirectory();
  });
}
more.addEventListener("click", () => {
  resultLimit += pageSize;
  renderDirectory();
});
window.addEventListener("hashchange", render);

try {
  await loadIndexes();
  await render();
} catch (error) {
  $("#result-count").textContent = error.message;
}
