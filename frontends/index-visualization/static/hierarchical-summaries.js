const get = (id) => document.getElementById(id);
const form = get("hierarchy-filters");
const queryInput = get("hierarchy-query");
const docSelect = get("hierarchy-document");
const status = get("hierarchy-status");
const layout = get("hierarchy-layout");
const tree = get("hierarchy-tree");
const reader = get("hierarchy-reader");
const number = new Intl.NumberFormat();

let hierarchy;
let selectedPassageId = "";
let passageRequest;

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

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
      badge = node("span", "Teacher-Generated", "version-badge");
      heading.append(badge);
    }
  } else if (badge) {
    badge.remove();
  }
}

function hashState() {
  const params = new URLSearchParams(location.hash.slice(1));
  return {
    q: params.get("q") || "",
    doc: params.get("doc") || "",
    passage: params.get("passage") || "",
    version: params.get("version") || "",
  };
}

function writeHash(changes) {
  const next = { ...hashState(), ...changes };
  const params = new URLSearchParams();
  const searchHasVersion = Boolean(new URLSearchParams(location.search).get("version"));
  for (const key of ["version", "doc", "q", "passage"]) {
    if (key === "version" && searchHasVersion) continue;
    if (next[key]) params.set(key, next[key]);
  }
  const target = params.toString() ? "#" + params.toString() : location.pathname + location.search;
  if (location.hash !== (params.toString() ? "#" + params.toString() : "")) {
    history.replaceState(null, "", target);
  }
}

async function fetchJSON(url, signal) {
  const response = await fetch(url, { signal });
  let data;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) throw new Error(data?.error || "Could not load hierarchical summaries.");
  return data;
}

function locationLabel(passage) {
  const chapter = passage.chapter || passage.section;
  const start = passage.paragraph;
  const end = passage.paragraph_end ?? start;
  const range = start == null ? "" : end !== start ? `Paragraphs ${start}–${end}` : `Paragraph ${start}`;
  const parts = passage.part == null ? "" : `parts ${passage.part}–${passage.part_end ?? passage.part}`;
  return [chapter, range, parts].filter(Boolean).join(" · ") || passage.id;
}

function passageChips(passages, labelPrefix = "Grounded passages") {
  if (!passages?.length) return null;
  const wrap = node("div", undefined, "hierarchy-passages");
  wrap.append(node("span", `${labelPrefix} (${passages.length}):`, "muted"));
  const list = node("ul", undefined, "passage-chip-list");
  for (const passage of passages) {
    const li = node("li");
    const button = node("button", locationLabel(passage), "passage-chip");
    button.type = "button";
    button.dataset.passageId = passage.id;
    if (passage.id === selectedPassageId) button.setAttribute("aria-current", "true");
    li.append(button);
    list.append(li);
  }
  wrap.append(list);
  return wrap;
}

function matchesTerm(term, ...fields) {
  if (!term) return true;
  return fields.some((value) => typeof value === "string" && value.toLowerCase().includes(term));
}

const REVERSAL_LABELS = {
  false_premise_disproven: "False Premise (Disproven)",
  dismissed_truth_confirmed: "Dismissed Truth (Confirmed)",
};

function arcMatches(term, arc) {
  return Boolean(arc) && matchesTerm(term, arc.title, arc.summary);
}

function reversalMatches(term, rev) {
  return Boolean(rev) && matchesTerm(
    term,
    rev.title,
    rev.premise,
    rev.held_by,
    rev.reality,
    REVERSAL_LABELS[rev.kind] || rev.kind,
  );
}

function filterHierarchy(data, docFilter, term) {
  const showCorpus = !docFilter;
  const corpusMain = showCorpus && arcMatches(term, data.corpus_main_plotline)
    ? data.corpus_main_plotline : null;
  const corpusSubplots = showCorpus
    ? (data.corpus_subplots || []).filter((subplot) => arcMatches(term, subplot))
    : [];
  const corpusReversals = showCorpus
    ? (data.corpus_reversals || []).filter((rev) => reversalMatches(term, rev))
    : [];

  const documents = [];
  let visibleChapters = 0;
  let visibleScenes = 0;
  let visibleDocSubplots = 0;
  let visibleDocReversals = 0;
  for (const doc of data.documents) {
    if (docFilter && doc.id !== docFilter) continue;
    const docMatches = matchesTerm(term, doc.title, doc.summary);
    const mainPlotline = doc.main_plotline && (docMatches || arcMatches(term, doc.main_plotline))
      ? doc.main_plotline : null;
    const subplots = (doc.subplots || []).filter((subplot) => docMatches || arcMatches(term, subplot));
    const reversals = (doc.reversals || []).filter((rev) => docMatches || reversalMatches(term, rev));
    const chapters = [];
    for (const chapter of doc.chapters) {
      const chMatches = docMatches || matchesTerm(term, chapter.title, chapter.summary);
      const scenes = chapter.scenes.filter(
        (scene) => chMatches || matchesTerm(term, scene.title, scene.summary)
      );
      if (chMatches || scenes.length) {
        chapters.push({ ...chapter, scenes });
        visibleChapters += 1;
        visibleScenes += scenes.length;
      }
    }
    if (docMatches || mainPlotline || subplots.length || reversals.length || chapters.length) {
      visibleDocSubplots += subplots.length;
      visibleDocReversals += reversals.length;
      documents.push({ ...doc, main_plotline: mainPlotline, subplots, reversals, chapters });
    }
  }
  return {
    corpusMain,
    corpusSubplots,
    corpusReversals,
    documents,
    chapters: visibleChapters,
    scenes: visibleScenes,
    documentSubplots: visibleDocSubplots,
    documentReversals: visibleDocReversals,
  };
}

function renderArcCard(arc, { kind, label, headingTag = "h4" }) {
  const card = node("article", undefined, `hierarchy-arc ${kind.endsWith("main") ? "hierarchy-arc-main" : "hierarchy-arc-subplot"}`);
  card.dataset.arcKind = kind;
  if (label) card.append(node("span", label, "hierarchy-arc-label"));
  if (arc.title) card.append(node(headingTag, arc.title));
  card.append(node("p", arc.summary));
  const chips = passageChips(arc.passages);
  if (chips) card.append(chips);
  return card;
}

function renderSubplotsBlock(subplots, kind) {
  if (!subplots.length) return null;
  const group = node("details", undefined, "hierarchy-subplots-group");
  group.open = true;
  const summaryEl = node("summary");
  summaryEl.append(
    node("span", "Subplots & Side Stories", "hierarchy-level"),
    node("span", `${number.format(subplots.length)} ${subplots.length === 1 ? "subplot" : "subplots"}`, "hierarchy-meta"),
  );
  group.append(summaryEl);
  const list = node("ul", undefined, "hierarchy-arc-list");
  for (const subplot of subplots) {
    const li = node("li");
    li.append(renderArcCard(subplot, { kind, headingTag: "h4" }));
    list.append(li);
  }
  group.append(list);
  return group;
}

function renderReversalCard(reversal, scope) {
  const card = node("article", undefined, `hierarchy-reversal hierarchy-reversal-${reversal.kind}`);
  card.dataset.reversalKind = reversal.kind;
  card.dataset.reversalScope = scope;
  const badge = node("span", REVERSAL_LABELS[reversal.kind] || reversal.kind, "reversal-badge");
  card.append(badge);
  if (reversal.title) card.append(node("h4", reversal.title));

  const details = node("dl", undefined, "reversal-fields");
  const premiseDt = node("dt", reversal.kind === "dismissed_truth_confirmed" ? "Dismissed / Hidden Premise" : "Initial False Premise");
  const premiseDd = node("dd", reversal.premise);
  details.append(premiseDt, premiseDd);
  if (reversal.held_by) {
    details.append(node("dt", "Held by"), node("dd", reversal.held_by));
  }
  details.append(node("dt", "Established Reality"), node("dd", reversal.reality));
  card.append(details);

  const premiseChips = passageChips(reversal.premise_passages, "Premise passages");
  if (premiseChips) card.append(premiseChips);
  const resolutionChips = passageChips(reversal.resolution_passages, "Resolution passages");
  if (resolutionChips) card.append(resolutionChips);
  const generalChips = passageChips(reversal.passages, "Grounded passages");
  if (generalChips) card.append(generalChips);
  return card;
}

function renderReversalsBlock(reversals, scope) {
  if (!reversals.length) return null;
  const group = node("details", undefined, "hierarchy-reversals-group");
  group.open = true;
  const summaryEl = node("summary");
  summaryEl.append(
    node("span", "False Premises & Epistemic Reversals", "hierarchy-level"),
    node("span", `${number.format(reversals.length)} ${reversals.length === 1 ? "reversal" : "reversals"}`, "hierarchy-meta"),
  );
  group.append(summaryEl);
  const list = node("ul", undefined, "hierarchy-arc-list");
  for (const reversal of reversals) {
    const li = node("li");
    li.append(renderReversalCard(reversal, scope));
    list.append(li);
  }
  group.append(list);
  return group;
}

function syncActivePassageButtons() {
  for (const btn of tree.querySelectorAll("button[data-passage-id]")) {
    if (btn.dataset.passageId === selectedPassageId) btn.setAttribute("aria-current", "true");
    else btn.removeAttribute("aria-current");
  }
}

function renderTree() {
  if (!hierarchy) return;
  const term = queryInput.value.trim().toLowerCase();
  const docFilter = docSelect.value;
  const {
    corpusMain,
    corpusSubplots,
    corpusReversals,
    documents,
    chapters,
    scenes,
    documentSubplots,
    documentReversals,
  } = filterHierarchy(hierarchy, docFilter, term);
  const hasCorpusSection = Boolean(corpusMain || corpusSubplots.length || corpusReversals.length);

  if (!hasCorpusSection && !documents.length) {
    status.textContent = "No summaries match these filters.";
    tree.replaceChildren(node("p", "No summaries match these filters.", "empty"));
    return;
  }

  const total = hierarchy.counts;
  const totalSubplots = (total.corpus_subplots || 0) + (total.document_subplots || 0);
  const visibleSubplots = corpusSubplots.length + documentSubplots;
  const totalReversals = (total.corpus_reversals || 0) + (total.document_reversals || 0);
  const visibleReversals = corpusReversals.length + documentReversals;
  const subplotText = totalSubplots
    ? ` · ${number.format(term || docFilter ? visibleSubplots : totalSubplots)} subplots`
    : "";
  const reversalText = totalReversals
    ? ` · ${number.format(term || docFilter ? visibleReversals : totalReversals)} reversals`
    : "";
  status.textContent = term || docFilter
    ? `Showing ${number.format(documents.length)} of ${number.format(total.documents)} documents · `
      + `${number.format(chapters)} chapters/sections · ${number.format(scenes)} scenes${subplotText}${reversalText}`
    : `${number.format(total.documents)} documents · ${number.format(total.chapters)} chapters/sections · `
      + `${number.format(total.scenes)} scenes${subplotText}${reversalText}`;

  const fragment = document.createDocumentFragment();
  if (hasCorpusSection) {
    const corpusDetails = node("details", undefined, "hierarchy-corpus");
    corpusDetails.open = true;
    const corpusSummaryEl = node("summary");
    const metaParts = [];
    if (corpusMain) metaParts.push("Main plotline");
    if (corpusSubplots.length) {
      metaParts.push(`${number.format(corpusSubplots.length)} ${corpusSubplots.length === 1 ? "subplot" : "subplots"}`);
    }
    if (corpusReversals.length) {
      metaParts.push(`${number.format(corpusReversals.length)} ${corpusReversals.length === 1 ? "reversal" : "reversals"}`);
    }
    corpusSummaryEl.append(
      node("span", "Corpus", "hierarchy-level"),
      node("strong", "Overarching Narrative Arcs"),
      node("span", metaParts.join(" · "), "hierarchy-meta"),
    );
    corpusDetails.append(corpusSummaryEl);
    if (corpusMain) {
      corpusDetails.append(renderArcCard(corpusMain, {
        kind: "corpus-main",
        label: "Corpus Main Plotline",
        headingTag: "h3",
      }));
    }
    const corpusSubplotBlock = renderSubplotsBlock(corpusSubplots, "corpus-subplot");
    if (corpusSubplotBlock) corpusDetails.append(corpusSubplotBlock);
    const corpusReversalBlock = renderReversalsBlock(corpusReversals, "corpus");
    if (corpusReversalBlock) corpusDetails.append(corpusReversalBlock);
    fragment.append(corpusDetails);
  }

  for (const doc of documents) {
    const docDetails = node("details", undefined, "hierarchy-doc");
    docDetails.open = true;
    const docSummaryEl = node("summary");
    docSummaryEl.append(
      node("span", "Document", "hierarchy-level"),
      node("strong", doc.title),
      node("span", `${number.format(doc.chapters.length)} chapters/sections`, "hierarchy-meta"),
    );
    docDetails.append(docSummaryEl);
    if (doc.summary) docDetails.append(node("p", doc.summary, "hierarchy-summary"));
    const docChips = passageChips(doc.passages);
    if (docChips) docDetails.append(docChips);

    if (doc.main_plotline) {
      docDetails.append(renderArcCard(doc.main_plotline, {
        kind: "document-main",
        label: "Main Plotline",
        headingTag: "h4",
      }));
    }
    const docSubplotBlock = renderSubplotsBlock(doc.subplots || [], "document-subplot");
    if (docSubplotBlock) docDetails.append(docSubplotBlock);
    const docReversalBlock = renderReversalsBlock(doc.reversals || [], "document");
    if (docReversalBlock) docDetails.append(docReversalBlock);

    for (const chapter of doc.chapters) {
      const chDetails = node("details", undefined, "hierarchy-chapter");
      chDetails.open = true;
      const chSummaryEl = node("summary");
      chSummaryEl.append(
        node("span", "Chapter / Section", "hierarchy-level"),
        node("strong", chapter.title),
        node("span", `${number.format(chapter.scenes.length)} scenes`, "hierarchy-meta"),
      );
      chDetails.append(chSummaryEl);
      if (chapter.summary) chDetails.append(node("p", chapter.summary, "hierarchy-summary"));
      const chChips = passageChips(chapter.passages);
      if (chChips) chDetails.append(chChips);

      if (chapter.scenes.length) {
        const sceneList = node("ol", undefined, "hierarchy-scenes");
        for (const scene of chapter.scenes) {
          const item = node("li");
          const card = node("article", undefined, "hierarchy-scene");
          if (scene.title) card.append(node("h4", scene.title));
          card.append(node("p", scene.summary));
          const scChips = passageChips(scene.passages);
          if (scChips) card.append(scChips);
          item.append(card);
          sceneList.append(item);
        }
        chDetails.append(sceneList);
      }
      docDetails.append(chDetails);
    }
    fragment.append(docDetails);
  }
  tree.replaceChildren(fragment);
}

async function loadPassagePreview(passageId) {
  selectedPassageId = passageId || "";
  syncActivePassageButtons();
  passageRequest?.abort();
  const title = node("h2", "Passage preview");
  if (!selectedPassageId) {
    reader.replaceChildren(title, node("p", "Select a grounded passage to preview the original text.", "empty"));
    return;
  }
  const controller = new AbortController();
  passageRequest = controller;
  reader.replaceChildren(title, node("p", "Loading passage…", "muted"));
  const passageApi = hierarchy?.entity_cards_version
    ? `/api/passage/${encodeURIComponent(selectedPassageId)}?version=${encodeURIComponent(hierarchy.entity_cards_version)}`
    : `/api/passage/${encodeURIComponent(selectedPassageId)}`;
  try {
    const row = await fetchJSON(passageApi, controller.signal);
    if (controller.signal.aborted) return;
    const article = node("article", undefined, "original");
    article.append(node("h3", row.book), node("p", locationLabel(row), "muted"));
    const nav = node("nav", undefined, "reading-nav");
    nav.setAttribute("aria-label", "Reading order");
    for (const [neighborId, label] of [[row.previous, "Previous"], [row.next, "Next"]]) {
      const btn = node("button", label);
      btn.type = "button";
      if (neighborId) {
        btn.addEventListener("click", () => {
          writeHash({ passage: neighborId });
          loadPassagePreview(neighborId);
        });
      } else {
        btn.disabled = true;
      }
      nav.append(btn);
    }
    article.append(nav, node("p", row.text, "passage-text"));
    const cardsBase = hierarchy?.entity_cards_version
      ? "/entity-cards?version=" + encodeURIComponent(hierarchy.entity_cards_version)
      : "/entity-cards";
    const openLink = node("a", "Open in Entity cards");
    openLink.href = cardsBase + "#" + new URLSearchParams({ passage: row.id, pane: "reader" });
    article.append(openLink);
    reader.replaceChildren(title, article);
  } catch (error) {
    if (!controller.signal.aborted) {
      reader.replaceChildren(title, node("p", error.message, "error"));
    }
  }
}

async function start() {
  syncVersionChrome();
  try {
    hierarchy = await fetchJSON(versionedPath("/api/hierarchy"));
  } catch (error) {
    status.textContent = error.message;
    for (const control of form.elements) control.disabled = true;
    return;
  }

  for (const doc of hierarchy.documents) {
    docSelect.add(new Option(doc.title, doc.id));
  }
  get("hierarchy-snapshot").textContent = hierarchy.snapshot;
  get("hierarchy-source").hidden = false;
  layout.hidden = false;

  const initial = hashState();
  queryInput.value = initial.q;
  if (initial.doc && hierarchy.documents.some((d) => d.id === initial.doc)) {
    docSelect.value = initial.doc;
  }
  selectedPassageId = initial.passage;
  renderTree();
  if (selectedPassageId) loadPassagePreview(selectedPassageId);

  const onFilterChange = () => {
    writeHash({ q: queryInput.value.trim(), doc: docSelect.value });
    renderTree();
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    onFilterChange();
  });
  queryInput.addEventListener("input", onFilterChange);
  docSelect.addEventListener("change", onFilterChange);

  get("expand-all").addEventListener("click", () => {
    for (const details of tree.querySelectorAll("details")) details.open = true;
  });
  get("collapse-all").addEventListener("click", () => {
    for (const details of tree.querySelectorAll("details")) details.open = false;
  });

  tree.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-passage-id]");
    if (!btn) return;
    const pid = btn.dataset.passageId;
    writeHash({ passage: pid });
    loadPassagePreview(pid);
  });
}

start();
