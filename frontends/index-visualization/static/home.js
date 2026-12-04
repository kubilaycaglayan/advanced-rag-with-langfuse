// Bookmarks created before the explorer moved used fragments on the home URL.
const params = new URLSearchParams(location.hash.slice(1));
if (["card", "passage", "pane"].some((key) => params.has(key))) {
  location.replace("/entity-cards" + location.hash);
}
