// The window: shows what Sortasing's Python side says (src/sortasing/desktop.py lists it all), and tells it what to do.
"use strict";

const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;
const $ = (id) => document.getElementById(id);

let ready = false, recording = false, home = "";
let settingUp = false;  // you said to install everything: the models are downloaded without asking again
let kinds = [];  // of files that hold recordings
let filed = 0;  // how many of the takes shown are
const cards = new Map();  // take id -> [what it shows, its element]: one that hasn't changed is left as it is

const send = (what, more = {}) => invoke("send", { asked: { do: what, ...more } }).catch(say);

function say(text) { $("status").textContent = String(text); }

function clock(seconds) {
  return `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
}

/** What went on, or wrong, said at the bottom of any view but Record, which has its own place for it. */
let toasting = 0;
function toast(text) {
  $("toast").textContent = text || "";
  $("toast").hidden = !text;
  clearTimeout(toasting);
  if (text) toasting = setTimeout(() => toast(""), 8000);
}

/** Asks for files of these kinds (extensions), or for a folder: their paths, none if it's cancelled. */
const pick = (title, extensions = [], several = false) =>
  invoke("pick", { title, extensions, several }).catch((why) => { toast(String(why)); return []; });

function make(tag, text, name) {
  const made = document.createElement(tag);
  if (text !== undefined) made.textContent = text;
  if (name) made.className = name;
  return made;
}

function button(text, pressed) {
  const made = make("button", text);
  made.type = "button";
  made.onclick = pressed;
  return made;
}

function showRecording(on) {
  recording = on;
  $("record").textContent = on ? "Stop" : "Record";
  $("record").classList.toggle("on", on);
  $("record").disabled = !ready;
  $("level").style.width = 0;
  if (on) { $("clock").textContent = "0:00"; $("note").hidden = true; }
}

function question(take) {
  const box = make("div", undefined, "choices");
  const answer = (given) => send("answer", { take: take.id, answer: given });
  take.options.forEach((name, i) => box.append(button(name, () => answer({ option: i }))));
  const form = make("form"), name = make("input");
  name.placeholder = take.options.length ? "Another song" : "The song's name";
  name.setAttribute("aria-label", name.placeholder);
  name.maxLength = 200;
  form.append(name, make("button", "File"));
  form.onsubmit = (e) => { e.preventDefault(); if (name.value.trim()) answer({ name: name.value.trim() }); };
  box.append(form, button("Leave it in Unsorted", () => answer({ unsorted: true })));
  if (take.optional) box.append(button("Skip it, and don't ask again", () => answer({ skip: true })));
  return box;
}

function lines(heading, found, name) {
  if (!found.length) return [];
  const list = make("ul");
  for (const line of found) {
    const item = make("li", `${line.time}  “${line.text}” `);
    item.append(make("span", line.off, name));
    list.append(item);
  }
  return [make("p", heading, "dim"), list];
}

function card(take) {
  const made = make("article", undefined, "take"), head = make("header");
  const started = new Date(take.started);
  head.append(make("span", take.name ? `${take.name} · ${started.toLocaleDateString()}`
                : started.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })),
              make("span", clock(take.seconds)));
  made.append(head);
  if (take.status === "filed") {
    const result = take.result;
    made.append(make("h2", result.song + (result.take ? ` · take ${result.take} of ${result.of}` : "")));
    if (result.rating) made.append(make("p", result.rating));
    for (const note of result.notes) made.append(make("p", note, "dim"));
    made.append(...lines("Furthest from the melody", result.furthest, "far"),
                ...lines("Closest to the melody", result.closest, "close"));
  } else if (take.status === "question") {
    made.append(make("h2", "Which song is this?"), question(take));
  } else if (take.status === "short") {
    const row = make("div", undefined, "row");
    row.append(button("Keep", () => send("keep", { take: take.id })),
               button("Discard", () => send("discard", { take: take.id })));
    made.append(make("h2", `Only ${Math.round(take.seconds)} s of playing. Keep this take?`), row);
  } else if (take.status === "failed") {
    made.append(make("p", `Couldn't file it: ${take.error}`));
  } else {
    made.append(make("p", { filing: "Filing…", skipped: "Skipped", unsure: "Not sure which song this is: you'll be asked "
      + "once the others are filed" }[take.status] || "Waiting to be filed", "dim"));
  }
  return made;
}

function showTakes(takes) {
  for (const id of [...cards.keys()]) {
    if (!takes.some((take) => take.id === id)) { cards.get(id)[1].remove(); cards.delete(id); }
  }
  for (const take of takes) {  // the latest goes on top
    const shown = JSON.stringify(take), before = cards.get(take.id);
    if (before && before[0] === shown) continue;  // so a name being typed isn't lost
    const made = card(take);
    if (before) before[1].replaceWith(made); else $("takes").prepend(made);
    cards.set(take.id, [shown, made]);
  }
}

/** The one thing to do before it can record: `text` on its button. */
function offer(text, act) {
  $("again").textContent = text;
  $("again").hidden = false;
  $("again").onclick = () => { $("again").hidden = true; $("note").hidden = true; act(); };
}

/** How far something is, from 0 to 1; undefined when there's no telling, null when it's over. */
function progress(done) {
  $("progress").hidden = done === null;
  if (done === undefined) $("progress").removeAttribute("value"); else $("progress").value = done ?? 0;
}

function install() {
  say("Installing…");
  progress();
  invoke("install").catch(failed);
}

function failed(why) {
  progress(null);
  say(`Couldn't install what Sortasing needs.\n${why}`);
  offer("Try again", install);
}

function download() {
  say("Downloading the models…");
  progress();
  send("download");
}

const heard = {
  install({ first }) {
    if (!first) return install();  // an update needs it
    say("Sortasing works on this Mac, without sending your takes anywhere. First, it has to install what it needs: "
        + "about 3 GB, once.");
    offer("Install", () => { settingUp = true; install(); });
  },
  installing({ doing }) { say(doing); },
  installed() { progress(null); start(); },
  "install-failed"({ why }) { failed(why); },
  models({ names, bytes }) {
    ready = false;
    showRecording(false);
    if (settingUp) { settingUp = false; return download(); }
    say(`To recognize and rate your takes, Sortasing needs to download ${names.join(", ")}: `
        + `${(bytes / 1e9).toFixed(1)} GB, once.`);
    offer("Download", download);
  },
  downloading({ done }) {
    if (done === null) { progress(null); say(""); return offer("Try again", download); }
    say(`Downloading the models… ${Math.floor(done * 100)}%`);
    progress(done);
  },
  ready({ library, microphone, recordings }) {
    ready = true;
    kinds = recordings;
    progress(null);
    home = `Recording from ${microphone || "your default microphone"}, into ${library}`;
    say(home);
    showRecording(false);
  },
  setup({ why }) { ready = false; showRecording(false); say(why); },
  recording() { showRecording(true); say("Recording"); },
  level({ seconds, db }) {
    $("clock").textContent = clock(seconds);
    $("level").style.width = `${Math.max(0, Math.min(1, (db + 60) / 60)) * 100}%`;
    $("level").className = db > -1 ? "clipping" : db > -9 ? "loud" : "";
  },
  recorded() { showRecording(false); say(home); },
  takes({ takes }) {
    showTakes(takes);
    const now = takes.filter((take) => take.status === "filed").length;
    if (now > filed && view === "library") openLibrary();
    filed = now;
  },
  update({ version }) {
    $("update").firstElementChild.textContent = `Sortasing ${version} is out.`;
    $("update").lastElementChild.onclick = () => invoke("open_release").catch((why) => toast(String(why)));
    $("update").hidden = false;
  },
  waiting({ count }) {
    $("waiting").hidden = !count;
    $("waiting").textContent = `File ${count} take${count === 1 ? "" : "s"} recorded earlier`;
  },
  step({ doing }) {
    if (!recording) say(doing || home);
    if ($("doing")) $("doing").textContent = doing || "";
  },
  note({ text }) { tell(text); },
  error({ text }) { tell(text); },
  page({ url }) { showPage(url); },
  restart() { say("Opening your library…"); show("record"); invoke("restart"); },
  stopped({ why, asked }) {
    ready = false;
    about.clear();
    looked.clear();
    if (asked) { $("takes").replaceChildren(); cards.clear(); start(); return; }
    showRecording(false);
    say(`Sortasing stopped unexpectedly.\n${why}`);
    offer("Start again", start);
  },
};

function tell(text) {
  $("note").textContent = text;
  $("note").hidden = false;
  if (view !== "record") toast(text);
}

// The views. Sing, Replay and Tune are the phone's page (src/sortasing/phone.html), which Python serves to this window:
// it's taken away when another view is picked, which stops what it plays and listens to.
let view = "record";

function show(name, asked = {}) {
  if (recording && name !== "record") return toast("Stop recording first.");
  view = name;
  toast("");
  for (const tab of document.querySelectorAll("#tabs button")) {
    if (tab.dataset.tab === name) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current");
  }
  const paged = ["sing", "replay", "tune"].includes(name);
  for (const known of ["record", "library", "phone", "settings"]) $(`${known}-view`).hidden = known !== name;
  $("page-view").hidden = !paged;
  $("page-view").replaceChildren();
  for (const playing of document.querySelectorAll("audio")) playing.pause();
  if (paged) send("page", { tab: name, ...asked });
  if (name === "library") openLibrary();
  if (name === "phone") send("phone");
  if (name === "settings") send("settings");
}

function showPage(url) {
  if ($("page-view").hidden || new URL(url).searchParams.get("tab") !== view) return;  // another was picked meanwhile
  const frame = make("iframe");
  frame.title = view;
  frame.allow = "microphone; autoplay";
  frame.className = "loading";  // WebKit shows a page white until it's drawn
  frame.onload = () => setTimeout(() => frame.classList.remove("loading"), 30);
  frame.src = url;
  $("page-view").replaceChildren(frame);
}

/** Files recordings you already have: the Record view shows how it goes, and asks which songs they are. */
function add(paths) {
  if (!paths.length || !ready) return;
  show("record");
  send("add", { paths });
}

listen("tauri://drag-drop", ({ payload }) => add(payload.paths || []));

for (const tab of document.querySelectorAll("#tabs button")) tab.onclick = () => show(tab.dataset.tab);

async function start() {
  $("again").hidden = true;
  say("Starting…");
  try { await invoke("start"); } catch (e) { say(e); offer("Start again", start); }
}

$("record").onclick = () => send(recording ? "stop" : "record");
$("waiting").onclick = () => { $("waiting").hidden = true; send("file-waiting"); };
window.addEventListener("load", () => {  // the other views' scripts too
  listen("sortasing", ({ payload }) => heard[payload.event]?.(payload)).then(start);
});
