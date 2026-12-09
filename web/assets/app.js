"use strict";

const grid = document.querySelector("#format-grid");
const scope = document.querySelector("#feed-scope");
const statusLine = document.querySelector("#feed-status");
const sourceButtons = [...document.querySelectorAll("[data-mode]")];
const filters = document.querySelector(".filters");
const search = document.querySelector("#format-search");
const sort = document.querySelector("#format-sort");
const empty = document.querySelector("#empty-state");
const emptyAction = document.querySelector("#empty-action");
const detail = document.querySelector("#format-dialog");
const method = document.querySelector("#method-dialog");
const artKeys = new Set(["desk", "comparison", "tripod", "editing", "rig"]);
const numbers = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

let feed;
let requestNumber = 0;
let activeMode = new URLSearchParams(location.search).get("feed");
if (activeMode !== "live" && activeMode !== "sample") activeMode = "auto";

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

function button(label, className, action) {
  const element = node("button", className, label);
  element.type = "button";
  element.addEventListener("click", action);
  return element;
}

function formatTime(stamp) {
  return dateFormat.format(new Date(stamp));
}

function stat(label, value) {
  const item = node("div", "stat");
  item.append(node("dt", "", label), node("dd", "", value));
  return item;
}

function setEmpty(title, description, label, action) {
  empty.hidden = false;
  document.querySelector("#empty-title").textContent = title;
  document.querySelector("#empty-description").textContent = description;
  emptyAction.hidden = !label;
  emptyAction.textContent = label || "";
  emptyAction.onclick = action || null;
}

function selectMode(mode) {
  const url = new URL(location.href);
  url.searchParams.set("feed", mode);
  history.replaceState(null, "", url);
  search.value = "";
  loadFeed(mode);
}

function displayStatus(data) {
  const collection = data.collection;
  statusLine.classList.toggle("live-status", data.mode === "live" && collection.status === "ready");
  if (data.mode === "sample") {
    statusLine.textContent = collection.trackedVideos
      ? "Sample data · Live tracking " + numbers.format(collection.trackedVideos) + " videos"
      : "Sample data · Illustrative scores";
  } else if (collection.status === "stale") {
    statusLine.textContent = "Last collected " + formatTime(data.asOf);
  } else if (data.asOf) {
    statusLine.textContent = "Updated " + formatTime(data.asOf);
  } else {
    statusLine.textContent = "Live collection";
  }
}

function liveEmpty(collection) {
  if (collection.status === "needs_key") {
    setEmpty("Live collection is disconnected", "You can explore the format breakdowns in the sample feed.",
      "View sample formats", () => selectMode("sample"));
    return;
  }
  if (collection.issue && !collection.trackedVideos) {
    setEmpty("TikTok data is delayed", "The feed will publish formats once collection resumes and there are enough measurements.",
      "View sample formats", () => selectMode("sample"));
    return;
  }
  const tracking = collection.trackedVideos
    ? "Tracking " + numbers.format(collection.trackedVideos) + " videos from " +
      numbers.format(collection.trackedCreators) + " creators. "
    : "";
  const next = collection.nextRefreshAt && new Date(collection.nextRefreshAt) > new Date()
    ? " Next refresh " + formatTime(collection.nextRefreshAt) + "."
    : "";
  setEmpty("Live formats are warming up",
    tracking + "A format appears once at least three creators have comparable view measurements." + next,
    "View sample formats", () => selectMode("sample"));
}

function render() {
  if (!feed) return;
  scope.textContent = feed.niche + " · " + feed.windowDays + "-day window";
  for (const control of sourceButtons) {
    control.setAttribute("aria-pressed", String(control.dataset.mode === feed.mode));
  }
  displayStatus(feed);
  grid.replaceChildren();
  empty.hidden = true;
  filters.hidden = !feed.formats.length;
  if (!feed.formats.length) {
    liveEmpty(feed.collection);
    return;
  }
  const searchTerm = search.value.trim().toLocaleLowerCase();
  const field = sort.value;
  const results = feed.formats
    .filter((format) => [format.title, format.summary, format.hook, ...format.steps]
      .join(" ").toLocaleLowerCase().includes(searchTerm))
    .sort((a, b) => b[field] - a[field] || b.score - a.score);
  if (!results.length) {
    setEmpty("No matching formats", "Try a different search or clear the current one.",
      "Clear search", () => { search.value = ""; render(); search.focus(); });
    return;
  }
  grid.append(...results.map(makeCard));
}

function makeCard(format) {
  const card = node("article", "format-card");
  const art = artKeys.has(format.art) ? format.art : "editing";
  const image = node("div", "card-image art art-" + art);
  const score = node("span", "score-tag");
  score.append(node("strong", "", numbers.format(format.score)), node("span", "", "/ 100"));
  score.setAttribute("aria-label", "Format score " + format.score + " out of 100");
  image.append(score);

  const body = node("div", "card-body");
  body.append(node("h3", "", format.title), node("p", "card-summary", format.summary));
  const stats = node("dl", "card-stats");
  stats.append(stat("Median views/hr", compact.format(format.viewsPerHour)),
    stat("Creators", numbers.format(format.creators)));
  const open = button("Break down format", "card-action", () => showFormat(format));
  open.setAttribute("aria-label", "Break down " + format.title);
  const arrow = node("span", "external-arrow");
  arrow.setAttribute("aria-hidden", "true");
  open.append(arrow);
  body.append(stats, open);
  card.append(image, body);
  return card;
}

function detailBlock(title) {
  const block = node("section", "detail-block");
  block.append(node("h3", "", title));
  return block;
}

function showFormat(format) {
  document.querySelector("#detail-source").textContent = feed.mode === "sample"
    ? "Sample format" : feed.niche + " · " + feed.windowDays + "-day window";
  const content = document.querySelector("#format-detail");
  const title = node("h2", "", format.title);
  title.id = "detail-title";
  const intro = node("p", "detail-intro", format.summary);
  const hook = node("blockquote", "hook", "“" + format.hook + "”");
  const structure = detailBlock("The structure");
  const steps = node("ol", "steps");
  for (const step of format.steps) steps.append(node("li", "", step));
  structure.append(steps);

  const evidence = detailBlock(feed.mode === "sample" ? "Sample evidence" : "Why it ranks");
  const stats = node("dl", "detail-stats");
  stats.append(stat("Median views/hr", numbers.format(format.viewsPerHour)), stat("Creators", numbers.format(format.creators)),
    stat("Shares per view", format.shareRate === null ? "—" : percent.format(format.shareRate)));
  evidence.append(stats);
  if (feed.mode === "live") {
    evidence.append(node("p", "evidence-note", numbers.format(format.measuredCreators) + " creators with comparable measurements. " +
      numbers.format(format.newCreators) + " first observed using this format in the past three days."));
  }
  const signals = node("div", "signals");
  for (const [label, key] of [["View growth", "momentum"], ["Creator adoption", "adoption"], ["Sharing", "sharing"]]) {
    const value = format.signals[key];
    if (value === null) continue;
    const track = node("div", "signal");
    const bar = node("progress", "", value + "%");
    bar.max = 100;
    bar.value = value;
    bar.setAttribute("aria-label", label);
    track.append(node("span", "", label), bar, node("span", "signal-value", value + "%"));
    signals.append(track);
  }
  evidence.append(signals);

  const prompt = detailBlock("Make it yours");
  const copyStatus = node("span", "copy-status");
  copyStatus.setAttribute("role", "status");
  const copy = button("Copy prompt", "secondary-button", async () => {
    try {
      await navigator.clipboard.writeText(format.prompt);
      copyStatus.textContent = "Copied";
    } catch {
      copyStatus.textContent = "Select the prompt to copy it.";
    }
  });
  const copyActions = node("div", "copy-actions");
  copyActions.append(copy, copyStatus);
  prompt.append(node("p", "prompt", format.prompt), copyActions);

  const examples = detailBlock(feed.mode === "sample" ? "Find examples on TikTok" : "Example videos");
  const list = node("ul", "examples");
  for (const example of format.examples) {
    const link = safeTikTokLink(example.url);
    if (!link) continue;
    const item = node("li");
    const caption = example.caption || "Open video";
    const anchor = node("a", "example-link");
    anchor.href = link;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    const text = node("div", "example-text");
    text.append(node("strong", "", caption));
    const meta = feed.mode === "sample"
      ? "TikTok search"
      : example.creator + " · " + compact.format(example.viewsPerHour) + " views/hr · " + example.evidence;
    text.append(node("span", "", meta));
    const arrow = node("span", "example-arrow external-arrow");
    arrow.setAttribute("aria-hidden", "true");
    anchor.append(text, arrow);
    item.append(anchor);
    list.append(item);
  }
  examples.append(list);
  content.replaceChildren(title, intro, hook, structure, evidence, prompt, examples);
  detail.showModal();
  detail.scrollTop = 0;
}

function safeTikTokLink(value) {
  try {
    const parsed = new URL(value);
    if (parsed.origin !== "https://www.tiktok.com") return null;
    if (parsed.pathname === "/search" || /^\/@[A-Za-z0-9_.]+\/video\/[0-9]+$/.test(parsed.pathname)) {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

async function loadFeed(mode) {
  activeMode = mode;
  const id = ++requestNumber;
  grid.setAttribute("aria-busy", "true");
  try {
    const response = await fetch("/api/feed?mode=" + mode);
    if (!response.ok) throw new Error("Feed request failed");
    const payload = await response.json();
    if (id !== requestNumber) return;
    feed = payload;
    render();
  } catch {
    if (id !== requestNumber) return;
    statusLine.textContent = "Feed unavailable";
    grid.replaceChildren();
    filters.hidden = true;
    setEmpty("The feed couldn’t load", "Try again to load the cached formats.", "Try again", () => loadFeed(mode));
  } finally {
    if (id === requestNumber) grid.setAttribute("aria-busy", "false");
  }
}

for (const control of sourceButtons) {
  control.addEventListener("click", () => selectMode(control.dataset.mode));
}
for (const control of document.querySelectorAll("[data-method]")) {
  control.addEventListener("click", () => method.showModal());
}
for (const dialog of [detail, method]) {
  dialog.addEventListener("click", (event) => {
    const bounds = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom)) dialog.close();
  });
}
search.addEventListener("input", render);
sort.addEventListener("change", render);
loadFeed(activeMode);
