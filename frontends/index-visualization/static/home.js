// Bookmarks created before the explorer moved used fragments on the home URL.
const hashParams = new URLSearchParams(location.hash.slice(1));
if (["card", "passage", "pane"].some((key) => hashParams.has(key))) {
  location.replace("/entity-cards" + location.search + location.hash);
}

const tabsNav = document.getElementById("version-tabs");
const indexList = document.getElementById("index-list");
let versionsData;

function requestedVersion(meta) {
  const queryVersion = new URLSearchParams(location.search).get("version");
  const fragmentVersion = new URLSearchParams(location.hash.slice(1)).get("version");
  const candidate = queryVersion || fragmentVersion || "";
  if (candidate && meta.versions.some((version) => version.id === candidate)) return candidate;
  return meta.default || meta.versions[0]?.id || "legacy";
}

function versionHref(id, defaultId) {
  return id === defaultId ? "/" : "/?version=" + encodeURIComponent(id);
}

function renderVersions() {
  if (!versionsData || !tabsNav || !indexList) return;
  const { versions, default: defaultId = "legacy" } = versionsData;
  if (versions.length < 2) {
    tabsNav.hidden = true;
    tabsNav.replaceChildren();
    return;
  }
  const activeId = requestedVersion(versionsData);
  const active = versions.find((version) => version.id === activeId) || versions[0];

  tabsNav.replaceChildren(...versions.map((version) => {
    const anchor = document.createElement("a");
    anchor.href = versionHref(version.id, defaultId);
    anchor.dataset.version = version.id;
    anchor.textContent = version.label;
    if (version.id === active.id) anchor.setAttribute("aria-current", "page");
    return anchor;
  }));
  tabsNav.hidden = false;

  indexList.replaceChildren(...active.links.map((item) => {
    const li = document.createElement("li");
    const anchor = document.createElement("a");
    anchor.href = item.href;
    anchor.textContent = item.label;
    li.append(anchor);
    return li;
  }));
}

async function initVersions() {
  if (!tabsNav || !indexList) return;
  try {
    const response = await fetch("/api/versions");
    if (!response.ok) return;
    versionsData = await response.json();
    if (!Array.isArray(versionsData?.versions) || versionsData.versions.length < 2) return;
    renderVersions();
    tabsNav.addEventListener("click", (event) => {
      const anchor = event.target.closest("a[data-version]");
      if (!anchor || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
          || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const target = versionHref(anchor.dataset.version, versionsData.default || "legacy");
      if (location.pathname + location.search + location.hash !== target) {
        history.pushState(null, "", target);
      }
      renderVersions();
    });
    window.addEventListener("popstate", renderVersions);
    window.addEventListener("hashchange", renderVersions);
  } catch {
    // Keep static legacy links untouched if version metadata cannot be loaded.
  }
}

initVersions();
