const get = (id) => document.getElementById(id);
const form = get("event-filters");
const nameQuery = get("name-query");
const namePicker = get("event-name");
const status = get("events-status");
const layout = document.querySelector(".events-layout");
const number = new Intl.NumberFormat();
let catalog;
let pending;

function node(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}

async function fetchJSON(url, signal) {
  const response = await fetch(url, { signal });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Could not load events.");
  return data;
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
      badge = node("span", "Teacher-Generated");
      badge.className = "version-badge";
      heading.append(badge);
    }
  } else if (badge) {
    badge.remove();
  }
}

function locationFor(params) {
  const next = new URLSearchParams(params);
  const version = activeVersion();
  if (version && !next.has("version")) next.set("version", version);
  const query = next.toString();
  return query ? "?" + query : "/extracted-events";
}

function link(text, params) {
  const anchor = node("a", text);
  anchor.href = locationFor(params);
  return anchor;
}

function pickerOptions(selected = namePicker.value) {
  const query = nameQuery.value.trim().toLowerCase();
  const options = [new Option("All names", "")];
  const ambiguous = new Set();
  for (const name of Object.values(catalog.names)) {
    if (query && name.label.toLowerCase().includes(query)) {
      name.choices.forEach((choice) => ambiguous.add("card:" + choice));
    }
  }
  for (const [key, name] of Object.entries(catalog.names)) {
    const aliases = name.aliases.filter((alias) => alias.toLowerCase().includes(query));
    const labelMatches = name.label.toLowerCase().includes(query);
    if (key !== selected && !labelMatches && !aliases.length && !ambiguous.has(key)) continue;
    const detail = name.choices.length ? " (exact extracted name)"
      : query && aliases.length ? " (alias: " + aliases.join(", ") + ")" : "";
    options.push(new Option(name.label + detail, key));
  }
  if (query && options.length === 1) {
    const empty = new Option("No matching names", "");
    empty.disabled = true;
    options.push(empty);
  }
  namePicker.replaceChildren(...options);
  namePicker.value = catalog.names[selected] ? selected : "";
  showNameMatches();
}

function showNameMatches() {
  const name = catalog.names[namePicker.value];
  get("name-matches").textContent = name ? "Matches extracted names: " + name.matched.join(", ") : "";
}

function renderOverview(chapters, params) {
  const overview = get("event-chapters");
  overview.replaceChildren();
  let book;
  let list;
  for (const chapter of chapters) {
    if (chapter.book !== book) {
      book = chapter.book;
      list = node("ul");
      overview.append(node("h3", book), list);
    }
    const target = new URLSearchParams(params);
    target.set("page", chapter.page);
    target.set("chapter", chapter.id);
    const anchor = link(chapter.chapter, target);
    const count = node("span", number.format(chapter.count));
    count.className = "event-chapter-count";
    anchor.append(" ", count);
    if (params.get("chapter") === String(chapter.id)) anchor.setAttribute("aria-current", "location");
    const item = node("li");
    item.append(anchor);
    list.append(item);
  }
}

function renderEvents(events, selected) {
  const results = get("event-results");
  const name = catalog.names[selected];
  let section;
  let chapterId;
  results.replaceChildren();
  for (const event of events) {
    if (event.chapter_id !== chapterId) {
      chapterId = event.chapter_id;
      section = node("section");
      const title = node("h2", event.chapter);
      title.id = "chapter-" + chapterId;
      title.tabIndex = -1;
      section.setAttribute("aria-labelledby", title.id);
      const book = node("p", event.book);
      book.className = "event-book";
      section.append(book, title);
      results.append(section);
    }
    const card = node("article");
    card.className = "event-record";
    card.append(node("p", event.fact));
    if (event.people.length) {
      card.append(node("p", "Extracted names: " + event.people.join(", ")));
    }
    if (selected?.startsWith("card:") && name) {
      const aliases = event.people.filter((person) =>
        name.matched.includes(person) && person.toLowerCase() !== selected.slice(5).toLowerCase());
      if (aliases.length) card.append(node("p", "Matched via alias: " + [...new Set(aliases)].join(", ")));
    }
    const details = node("details");
    const sources = node("ol");
    for (const passage of event.passages) {
      const item = node("li");
      const anchor = node("a", "Paragraph " + passage.paragraph);
      const route = new URLSearchParams({ passage: passage.id, pane: "reader" });
      const cardsBase = catalog.entity_cards_version
        ? "/entity-cards?version=" + encodeURIComponent(catalog.entity_cards_version)
        : "/entity-cards";
      anchor.href = cardsBase + "#" + route.toString();
      item.append(anchor);
      sources.append(item);
    }
    details.append(node("summary", "Source passages (" + event.passages.length + ")"), sources);
    card.append(details);
    section.append(card);
  }
}

function renderPages(data, params) {
  const pages = get("event-pages");
  pages.replaceChildren();
  if (data.page_count <= 1) return;
  const target = new URLSearchParams(params);
  target.delete("chapter");
  if (data.page > 1) {
    target.set("page", data.page - 1);
    pages.append(link("Previous", target));
  }
  pages.append(node("span", "Page " + data.page + " of " + data.page_count));
  if (data.page < data.page_count) {
    target.set("page", data.page + 1);
    pages.append(link("Next", target));
  }
}

async function loadResults(focusResults = false) {
  pending?.abort();
  const request = new AbortController();
  pending = request;
  const params = new URLSearchParams(location.search);
  const version = activeVersion();
  if (version && !params.has("version")) params.set("version", version);
  get("event-query").value = params.get("q") || "";
  get("event-book").value = params.get("book") || "";
  pickerOptions(params.get("name") || "");
  status.textContent = "Loading events…";
  layout.setAttribute("aria-busy", "true");
  try {
    const data = await fetchJSON("/api/events?" + params.toString(), request.signal);
    if (request.signal.aborted) return;
    status.textContent = data.total
      ? number.format(data.start + 1) + "–" + number.format(data.start + data.events.length)
        + " of " + number.format(data.total) + " events"
      : "No events match these filters.";
    renderOverview(data.chapters, params);
    renderEvents(data.events, params.get("name"));
    renderPages(data, params);
    layout.hidden = !data.total;
    const heading = get("chapter-" + params.get("chapter"));
    if (heading) heading.focus();
    else if (focusResults && data.total) get("event-results").querySelector("h2").focus();
  } catch (error) {
    if (request.signal.aborted) return;
    status.textContent = error.message;
    layout.hidden = true;
  } finally {
    if (pending === request) layout.removeAttribute("aria-busy");
  }
}

function navigate(params) {
  history.pushState(null, "", locationFor(params));
  loadResults(true);
}

async function start() {
  syncVersionChrome();
  try {
    catalog = await fetchJSON(versionedPath("/api/events/catalog"));
    for (const book of catalog.books) get("event-book").add(new Option(book, book));
    get("event-snapshot").textContent = catalog.snapshot;
    get("event-source").hidden = false;
  } catch (error) {
    status.textContent = error.message;
    for (const control of form.elements) control.disabled = true;
    return;
  }
  nameQuery.addEventListener("input", () => pickerOptions());
  nameQuery.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      namePicker.focus();
    }
  });
  namePicker.addEventListener("change", showNameMatches);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const params = new URLSearchParams();
    const version = activeVersion();
    if (version) params.set("version", version);
    for (const [key, value] of [
      ["q", get("event-query").value.trim()], ["name", namePicker.value], ["book", get("event-book").value],
    ]) {
      if (value) params.set(key, value);
    }
    navigate(params);
  });
  layout.addEventListener("click", (event) => {
    const anchor = event.target.closest("#event-chapters a, #event-pages a");
    if (!anchor || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey
        || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(new URL(anchor.href).searchParams);
  });
  window.addEventListener("popstate", () => {
    nameQuery.value = "";
    loadResults();
  });
  loadResults();
}

start();
