"use strict";

const grid = document.querySelector("#grid");
const query = document.querySelector("#query");
const statusLine = document.querySelector("#status");
let formats = [];
const publishedData = "https://raw.githubusercontent.com/fedewedreamlabsio/format-watch/main/docs/formats.json";

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function sourceUrl(value) {
  try {
    const url = new URL(value);
    if (url.origin === "https://www.tiktok.com" && /^\/@[A-Za-z0-9._]+\/video\/[0-9]+$/.test(url.pathname)) {
      return url.href;
    }
  } catch {
    return null;
  }
  return null;
}

function displayDate(value) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(value));
}

function clipList(clips) {
  return clips.flatMap((clip) => {
    const url = sourceUrl(clip.url);
    if (!url) return [];
    const item = element("li");
    const link = element("a", "clip");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const byline = element("div", "clip-byline");
    byline.append(element("strong", "", "@" + clip.creator), element("span", "evidence", clip.evidence));
    link.append(byline);
    if (clip.note) link.append(element("p", "", clip.note));
    for (const quote of clip.quotes || []) {
      const line = element("p", "clip-quote");
      line.append(element("q", "", quote));
      link.append(line);
    }
    item.append(link);
    return [item];
  });
}

function card(format) {
  const article = element("article", "format-card");
  const heading = element("h3", "", format.title);
  const meta = element("p", "counts");
  meta.append(element("strong", "", format.creators + " creators"), element("span", "", format.clipCount + " clips"));
  const summary = element("p", "description", format.description || (
    format.recentCreators
      ? format.recentCreators + (format.recentCreators === 1 ? " creator" : " creators") + " in the latest seven-day scan"
      : "Last seen " + displayDate(format.lastSeen)
  ));
  const examples = element("ul", "clips");
  examples.append(...clipList(format.clips.slice(0, 2)));
  article.append(meta, heading, summary, examples);
  if (format.clips.length > 2) {
    const more = element("details", "more");
    const list = element("ul", "clips");
    list.append(...clipList(format.clips.slice(2)));
    more.append(element("summary", "", "See " + (format.clips.length - 2) + " more clips"), list);
    article.append(more);
  }
  return article;
}

function render() {
  const text = query.value.trim().toLocaleLowerCase();
  const matches = formats.filter((format) => [
    format.title, format.description, ...format.clips.map((clip) => [clip.creator, clip.note, ...(clip.quotes || [])].join(" ")),
  ].join(" ").toLocaleLowerCase().includes(text));
  statusLine.textContent = matches.length
    ? matches.length + (matches.length === 1 ? " format" : " formats")
    : "No formats match that search.";
  grid.replaceChildren(...matches.map(card));
}

async function start() {
  try {
    let response;
    if (location.hostname === "format-watch.cosmokappa.chatgpt.site") {
      try {
        response = await fetch(publishedData, { signal: AbortSignal.timeout(6000) });
      } catch {
        // The published Site includes a recent local copy of the library.
      }
    }
    if (!response?.ok) response = await fetch("./formats.json");
    if (!response.ok) throw new Error("Library unavailable");
    const study = await response.json();
    const latest = study.latestRun;
    formats = study.formats;
    document.querySelector("#period").textContent = latest
      ? "Indie builders · Updated " + displayDate(latest.updatedAt)
      : "Indie builders · " + study.period;
    document.querySelector("#post-count").textContent = latest?.relevantPosts ?? study.reviewedPosts;
    document.querySelector("#creator-count").textContent = latest?.relevantCreators ?? study.reviewedCreators;
    document.querySelector("#format-count").textContent = formats.length;
    document.querySelector("#coverage").textContent = latest
      ? latest.keywords + " of 12 keywords covered · " + latest.analyzedPosts + " posts analyzed in the latest scan"
      : "Creator counts and clips from the original seven-day study.";
    render();
    query.addEventListener("input", render);
    document.querySelector("#outside-list").append(...clipList(study.outside));
    document.querySelector("#other-clips").hidden = false;
  } catch {
    statusLine.textContent = "The format library couldn’t load. Try refreshing the page.";
  }
}

start();
