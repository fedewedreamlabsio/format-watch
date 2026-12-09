"use strict";

const grid = document.querySelector("#grid");
const query = document.querySelector("#query");
const statusLine = document.querySelector("#status");
let formats = [];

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
    link.append(byline, element("p", "", clip.note));
    item.append(link);
    return [item];
  });
}

function card(format) {
  const article = element("article", "format-card");
  const heading = element("h3", "", format.title);
  const meta = element("p", "counts");
  meta.append(element("strong", "", format.creators + " creators"), element("span", "", format.clipCount + " clips"));
  const summary = element("p", "description", format.description);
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
    format.title, format.description, ...format.clips.map((clip) => clip.creator + " " + clip.note),
  ].join(" ").toLocaleLowerCase().includes(text));
  statusLine.textContent = matches.length
    ? matches.length + (matches.length === 1 ? " format" : " formats")
    : "No formats match that search.";
  grid.replaceChildren(...matches.map(card));
}

async function start() {
  try {
    const response = await fetch("./formats.json");
    if (!response.ok) throw new Error("Study unavailable");
    const study = await response.json();
    formats = study.formats;
    render();
    query.addEventListener("input", render);
    document.querySelector("#outside-list").append(...clipList(study.outside));
    document.querySelector("#other-clips").hidden = false;
  } catch {
    statusLine.textContent = "The format study couldn’t load. Try refreshing the page.";
  }
}

start();
