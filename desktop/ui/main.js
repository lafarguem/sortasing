// The window: shows what Zong's Python side says (src/zong/desktop.py lists it all), and tells it what to do.
"use strict";

const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;
const $ = (id) => document.getElementById(id);

let ready = false, recording = false;
let settingUp = false;  // you said to install everything: the models are downloaded without asking again
let kinds = [];  // of files that hold recordings
let filed = 0;  // how many of the takes shown are
let session = [], front = null, fronted = "";  // the takes since it was opened; the id of the one shown, and what of it is
let doing = "";  // what's going on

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

/** Whether a song's title has what's typed in it, whatever the case and accents. */
const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const named = (title, typed) => plain(title).includes(plain(typed.trim()));

function finder(typed, found) {
  const find = make("input");
  Object.assign(find, { type: "search", placeholder: "Find a song", value: typed });
  find.setAttribute("aria-label", "Find a song");
  find.oninput = () => found(find.value);
  return find;
}

function button(text, pressed) {
  const made = make("button", text);
  made.type = "button";
  made.onclick = pressed;
  return made;
}

/** A button that opens a list to pick from. `options` gives them: what each says, what picking it does, whether it's the
 * one now (undefined where there's no such thing), and what's added to it. */
function menu(text, options, { label, right, opened } = {}) {
  const box = make("div", undefined, "menu"), list = make("div", undefined, "list");
  const press = button(text, () => (list.hidden ? open() : close()));
  const away = (event) => { if (!box.contains(event.target)) close(); };
  const close = () => { list.hidden = true; press.setAttribute("aria-expanded", false); document.removeEventListener("pointerdown", away); };
  const fill = () => list.replaceChildren(...options().map(([name, act, now, more]) => {
    const one = button(name, () => { close(); press.focus(); act(); });
    one.setAttribute("role", now === undefined ? "menuitem" : "menuitemradio");
    if (now !== undefined) one.setAttribute("aria-checked", now);
    if (more) one.append(" ", make("span", more, "dim"));
    return one;
  }));
  const open = () => {
    fill();
    list.hidden = false;
    press.setAttribute("aria-expanded", true);
    document.addEventListener("pointerdown", away);
    (list.querySelector("[aria-checked=true]") || list.firstChild)?.focus();
    opened?.();
  };
  press.setAttribute("aria-haspopup", "menu");
  press.setAttribute("aria-expanded", false);
  if (label) press.setAttribute("aria-label", `${label}: ${text}`);
  list.setAttribute("role", "menu");
  list.hidden = true;
  box.classList.toggle("right", Boolean(right));
  box.classList.toggle("pick", Boolean(label));
  box.refill = () => { if (!list.hidden) fill(); };
  box.addEventListener("keydown", (event) => {
    if (list.hidden) return;
    const all = [...list.children], step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) all[(all.indexOf(document.activeElement) + step + all.length) % all.length].focus();
    else if (event.key === "Escape") { close(); press.focus(); } else return;
    event.preventDefault();
  });
  box.append(press, list);
  return box;
}

function showRecording(on) {
  recording = on;
  $("record").textContent = on ? "Stop" : "Record";
  $("record").disabled = !ready;
  $("sound").hidden = !on;
  if (on) { $("clock").textContent = "0:00"; $("note").hidden = true; levels.length = 0; say(""); drawWave(); }
  showMicrophone();
  showFront();
}

// How loud the take being recorded has been, the latest on the right.
const levels = [];
function drawWave(db) {
  const canvas = $("wave"), wide = canvas.clientWidth, high = canvas.clientHeight, pen = canvas.getContext("2d");
  if (db !== undefined) levels.push(Math.max(0, Math.min(1, (db + 55) / 50)));
  const room = Math.floor(wide / 6);
  if (levels.length > room) levels.splice(0, levels.length - room);
  canvas.width = Math.round(wide * devicePixelRatio);
  canvas.height = Math.round(high * devicePixelRatio);
  pen.scale(devicePixelRatio, devicePixelRatio);
  const color = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  for (let i = 0; i < room; i++) {
    const level = levels[i], tall = level === undefined ? 3 : Math.max(3, level ** 1.5 * high);
    pen.fillStyle = color(level === undefined ? "--line" : "--hot");
    pen.beginPath();
    pen.roundRect(i * 6, (high - tall) / 2, 3, tall, 1.5);
    pen.fill();
  }
}

// The microphone takes are recorded with. Singing along and the tuner have their own (phone.html).
let mics = { microphones: [], chosen: null, usual: null }, picking = null;
const USUAL = "Default microphone";

function showMicrophone(clipping = false) {
  const { microphones, chosen, usual } = mics;
  const here = !chosen || !microphones.length || microphones.some(({ name }) => name.toLowerCase().includes(chosen.toLowerCase()));
  const shown = !chosen ? usual || USUAL : here ? chosen : `${chosen} (not connected)`;
  if (recording) {
    $("mic").replaceChildren(make("span", clipping ? "Too loud: turn the microphone down or move back" : here ? shown : usual || USUAL,
                                  clipping ? "failed" : "dim"));
    return;
  }
  const pickOne = (name) => () => { mics.chosen = name; send("microphone", { name }); showMicrophone(); };
  picking = menu(shown, () => [[USUAL, pickOne(null), !mics.chosen, mics.usual],
    ...mics.microphones.map(({ name, note }) => [name, pickOne(name), name === mics.chosen, note])],
    { label: "Microphone", opened: () => send("microphones") });
  $("mic").replaceChildren(picking);
}

function question(take) {
  const box = make("div", undefined, "choices"), list = make("div", undefined, "songs");
  const answer = (given) => send("answer", { take: take.id, answer: given });
  take.options.forEach((name, i) => {
    const row = button("", () => answer({ option: i }));
    row.append(make("strong", name));
    list.append(row);
  });
  const form = make("form"), name = make("input"), row = make("div", undefined, "row wrap");
  name.placeholder = take.options.length ? "Another song" : "Song name";
  name.setAttribute("aria-label", name.placeholder);
  name.maxLength = 200;
  form.append(name, make("button", "File", "main"));
  form.onsubmit = (e) => { e.preventDefault(); if (name.value.trim()) answer({ name: name.value.trim() }); };
  row.append(button("Leave unsorted", () => answer({ unsorted: true })));
  if (take.optional) row.append(button("Skip and don't ask again", () => answer({ skip: true })));
  box.append(list, form, row);
  return box;
}

function lines(heading, found, name) {
  if (!found.length) return [];
  const list = make("ul", undefined, "heard-lines");
  for (const line of found) {
    const item = make("li", `${line.time}  “${line.text}” `);
    item.append(make("span", line.off, name));
    list.append(item);
  }
  return [make("h2", heading), list];
}

const WORK_ON = "Furthest from the melody", SPOT_ON = "Closest to the melody";
const titled = (text) => make("h1", text, text.length > 22 ? "long" : "");
/** "Rated 7.5/10 · pitch …", without the rating, which is shown on its own. */
const detailed = (rating) => { const rest = rating.replace(/^Rated [\d.]+\/10( · )?/, ""); return rest && rest[0].toUpperCase() + rest.slice(1); };
const asks = (take) => take.status === "question" || take.status === "short";
const STATES = { filing: "Filing…", skipped: "Skipped", waiting: "Waiting to be filed", kept: "Waiting to be filed", failed: "Not filed",
                 short: "Keep it?", question: "Which song?", unsure: "Not sure which song" };

/** The take that fills the view: what became of it, or what there is to say about it. */
function shownTake(take) {
  const started = new Date(take.started), result = take.result, parts = [], row = make("div", undefined, "row wrap");
  parts.push(make("p", `${take.name ? `${take.name} · ${started.toLocaleDateString()}`
    : started.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · ${clock(take.seconds)}`, "dim"));
  if (take.status === "filed") {
    const top = make("div", undefined, "titled");
    top.append(titled(result.song));
    if (typeof result.overall === "number") top.append(make("span", result.overall.toFixed(1), "figure"));
    parts.push(top);
    if (result.take) parts.push(make("p", `Take ${result.take} of ${result.of}`, "said"));
    if (result.rating && detailed(result.rating)) parts.push(make("p", detailed(result.rating)));
    for (const note of result.notes) parts.push(make("p", note, "dim"));
    parts.push(...lines(WORK_ON, result.furthest, "far"), ...lines(SPOT_ON, result.closest, "close"));
  } else if (take.status === "question") parts.push(titled("Which song is this?"), question(take));
  else if (take.status === "short") {
    parts.push(titled("Keep this take?"), make("p", `Only ${Math.round(take.seconds)} seconds of playing.`));
    const keep = button("Keep", () => send("keep", { take: take.id }));
    keep.className = "main";
    row.append(keep, button("Discard", () => send("discard", { take: take.id })));
  } else {
    parts.push(titled(STATES[take.status] || STATES.waiting));
    if (take.status === "failed") parts.push(make("p", take.error, "failed"));
    if (take.status === "filing") parts.push(make("p", doing, "dim doing"));
  }
  const again = button(asks(take) ? "Record another" : "Record again", () => { hush(); send("record"); });
  if (!asks(take)) again.className = "main";
  (parts.at(-1).querySelector(".row") || row).append(again);  // a question has its own
  if (take.status === "filed" && result.take) row.append(button("Open the song", () => { show("library"); openSong(result.song); }));
  return row.children.length ? [...parts, row] : parts;
}

function showTakes(takes) {
  const known = new Set(session.map((take) => take.id)), fresh = takes.filter((take) => !known.has(take.id));
  const now = takes.find((take) => take.id === front), asking = takes.find(asks);
  session = takes;
  if (!now || !asks(now)) {
    if (asking) front = asking.id; else if (fresh.length) front = fresh[fresh.length - 1].id; else if (!now) front = null;
  }
  showFront();
}

function showFront() {
  const take = ready && !recording ? session.find((one) => one.id === front) : undefined, shown = take ? JSON.stringify(take) : "";
  $("stage").hidden = Boolean(take);
  $("front").hidden = !take;
  if (shown !== fronted) $("front").replaceChildren(...(take ? shownTake(take) : []));  // so a name being typed isn't lost
  fronted = shown;
  const others = recording ? [] : session.filter((one) => one !== take).reverse();  // the latest first
  const list = make("div", undefined, "songs small");
  for (const one of others) {
    const row = button("", () => { front = one.id; showFront(); $("record-view").scrollTop = 0; }), result = one.result;
    row.append(make("strong", one.status === "filed" ? result.song : one.name || STATES[one.status] || STATES.waiting),
      make("span", one.status !== "filed" && one.name ? STATES[one.status] || STATES.waiting
        : new Date(one.started).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }), "dim"));
    if (typeof result?.overall === "number") row.append(make("span", result.overall.toFixed(1), "score"));
    list.append(row);
  }
  $("takes").replaceChildren(...(others.length ? [make("h2", take ? "Other takes" : "This session"), list] : []));
}

/** Whether there's something to do before it can record. */
const setup = (on) => $("record-view").classList.toggle("setup", on);

/** The one thing to do before it can record: `text` on its button. */
function offer(text, act) {
  setup(true);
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
  setup(true);
  say("Installing…");
  progress();
  invoke("install").catch(failed);
}

function failed(why) {
  progress(null);
  say(`The setup didn't finish.\n${why}`);
  offer("Try again", install);
}

function download() {
  setup(true);
  say("Downloading the models…");
  progress();
  send("download");
}

let loudAt = -9, tooLoud = false;  // when it last clipped, in seconds of the take
const heard = {
  install({ first }) {
    if (!first) return install();  // an update needs it
    say("One-time setup: about 3 GB to download.");
    offer("Install", () => { settingUp = true; install(); });
  },
  installing({ doing }) { say(doing); },
  installed() { progress(null); start(); },
  "install-failed"({ why }) { failed(why); },
  models({ names, bytes }) {
    ready = false;
    showRecording(false);
    if (settingUp) { settingUp = false; return download(); }
    say(`One-time download: ${names.join(", ")} (${(bytes / 1e9).toFixed(1)} GB).`);
    offer("Download", download);
  },
  downloading({ done }) {
    if (done === null) { progress(null); say(""); return offer("Try again", download); }
    say(`Downloading the models… ${Math.floor(done * 100)}%`);
    progress(done);
  },
  ready({ microphone, recordings }) {
    ready = true;
    kinds = recordings;
    progress(null);
    setup(false);
    say("");
    mics.chosen = microphone;
    showRecording(recording);
    send("microphones");
    if (!toSing) send("page", { tab: "sing", ahead: true });
  },
  setup({ why }) { ready = false; showRecording(false); setup(true); say(why); },
  microphones(said) {
    mics = said;
    const list = picking?.querySelector(".list");
    if (list && !list.hidden) picking.refill(); else showMicrophone();
  },
  recording() { front = null; showRecording(true); if (view !== "record") show("record"); },
  level({ seconds, db }) {
    if (!recording) return;
    $("clock").textContent = clock(seconds);
    drawWave(db);
    if (db > -1) loudAt = seconds;
    if ((seconds - loudAt < 2) !== tooLoud) showMicrophone(tooLoud = !tooLoud);
  },
  recorded() { loudAt = -9; tooLoud = false; showRecording(false); },
  takes({ takes }) {
    showTakes(takes);
    const now = takes.filter((take) => take.status === "filed").length;
    if (now > filed && view === "library") openLibrary();
    filed = now;
  },
  update({ version }) {
    $("update").firstElementChild.textContent = `Zong ${version} is out.`;
    $("update").lastElementChild.onclick = () => invoke("open_release").catch((why) => toast(String(why)));
    $("update").hidden = false;
  },
  waiting({ count }) {
    $("waiting").hidden = !count;
    $("waiting").textContent = `File ${count} take${count === 1 ? "" : "s"} recorded earlier`;
  },
  step(said) {
    doing = said.doing || "";
    const places = document.querySelectorAll(".doing");
    for (const place of places) place.textContent = doing;
    if (ready && !recording) say($("front").querySelector(".doing") ? "" : doing);
  },
  note({ text }) { tell(text); },
  error({ text }) { tell(text); },
  page({ url, ahead }) { if (ahead) loadAhead(url); else showPage(url); },
  restart() { say("Opening your library…"); show("record"); invoke("restart"); },
  stopped({ why, asked }) {
    ready = false;
    about.clear();
    looked.clear();
    if (asked) { session = []; front = null; showRecording(false); start(); return; }
    showRecording(false);
    say(`Zong stopped unexpectedly.\n${why}`);
    offer("Restart", start);
  },
};

function tell(text) {
  $("note").textContent = text;
  $("note").hidden = false;
  if (view !== "record") toast(text);
}

// The views. Sing, Replay and Tune are the phone's page (src/zong/phone.html), which Python serves to this window:
// it's taken away when another view is picked, which stops what it plays and listens to. Sing's is loaded ahead, so
// that it's there at once: it listens to nothing until a song is picked.
let view = "record";
let page = null;  // the one shown
let toSing = null;  // the one loaded ahead

function show(name, asked = {}) {
  if (recording && name !== "record") return toast("Stop recording first.");
  view = name;
  toast("");
  const under = name === "replay" ? "library" : name;  // a take is replayed from its song
  for (const tab of document.querySelectorAll("#tabs button")) {
    if (tab.dataset.tab === under) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current");
  }
  const paged = ["sing", "replay", "tune"].includes(name);
  for (const known of ["record", "library", "phone", "settings"]) $(`${known}-view`).hidden = known !== name;
  $("page-view").classList.toggle("away", !paged);
  if (page && page.title === "sing" && !page.dataset.used && !toSing) {  // no song was picked: it's kept for the next time
    toSing = page;
    toSing.classList.add("ahead");
  } else page?.remove();
  page = null;
  for (const playing of document.querySelectorAll("audio")) playing.pause();
  if (name === "sing" && !asked.song && toSing) {
    page = toSing;
    toSing = null;
    page.classList.remove("ahead");
    page.contentWindow.postMessage({ shown: true, mic: mics.chosen }, "*");
  } else if (paged) send("page", { tab: name, ...asked });
  if (!toSing && ready && name !== "sing") send("page", { tab: "sing", ahead: true });
  if (name === "record") showFront();
  if (name === "library") openLibrary();
  if (name === "phone") send("phone");
  if (name === "settings") send("settings");
}

function showPage(url) {
  if (new URL(url).searchParams.get("tab") !== view) return;  // another was picked meanwhile
  page?.remove();
  page = framed(url, view, 30);
}

function loadAhead(url) {
  if (toSing) return;
  toSing = framed(url, "sing", 400);  // seen once it has its songs, if it's opened before
  toSing.classList.add("ahead");
}

function framed(url, title, wait) {
  const frame = make("iframe");
  frame.title = title;
  frame.allow = "microphone; autoplay";
  frame.className = "loading";  // WebKit shows a page white until it's drawn
  frame.onload = () => setTimeout(() => frame.classList.remove("loading"), wait);
  frame.src = url;
  $("page-view").append(frame);
  return frame;
}

/** Files recordings you already have: the Record view shows how it goes, and asks which songs they are. */
function add(paths) {
  if (!paths.length || !ready) return;
  show("record");
  send("add", { paths });
}

listen("tauri://drag-drop", ({ payload }) => add(payload.paths || []));

for (const tab of document.querySelectorAll("#tabs button")) {
  tab.onclick = () => {
    const name = tab.dataset.tab, take = session.find((one) => one.id === front);
    if (name === "record" && take && ["filed", "skipped", "failed"].includes(take.status)) front = null;  // it's been seen
    if (name === "library" && view === "library" && !batch) backToSongs(); else show(name);
  };
}

window.addEventListener("message", (event) => {
  if (event.data === "back" && page && event.source === page.contentWindow) show("library");  // done with the take it replays
  const drawn = event.data === "drawn" && [page, toSing].find((frame) => frame && event.source === frame.contentWindow);
  if (drawn) drawn.classList.remove("loading");
  if (event.data === "singing") {
    if (page && event.source === page.contentWindow) page.dataset.used = "yes";
    else if (toSing && event.source === toSing.contentWindow) { toSing.remove(); toSing = null; }  // left as it was picked
  }
});

async function start() {
  $("again").hidden = true;
  setup(false);
  say("Starting…");
  try { await invoke("start"); } catch (e) { say(e); offer("Restart", start); }
}

$("record").onclick = () => { hush(); send(recording ? "stop" : "record"); };
$("waiting").onclick = () => { $("waiting").hidden = true; send("file-waiting"); };
window.addEventListener("load", () => {  // the other views' scripts too
  listen("zong", ({ payload }) => heard[payload.event]?.(payload)).then(start);
});
