// The window: shows what Zong's Python side says (src/zong/desktop.py lists it all), and tells it what to do.
"use strict";

const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;
const $ = (id) => document.getElementById(id);

let ready = false;
let recording = false;  // a take, from the Record view
let singingTake = false;  // or one of the song sung along to (views.js)
const taking = () => recording || singingTake;
let settingUp = false;  // you said to install everything: the models are downloaded without asking again
let kinds = [];  // of files that hold recordings
let filed = 0;  // how many of the takes shown are
let session = [], front = null, fronted = "";  // the takes since it was opened; the id of the one shown, and what of it is
let doing = "";  // what's going on
let recorded = false;  // whether a take was, that Python hasn't listed yet

const send = (what, more = {}) => invoke("send", { asked: { do: what, ...more } }).catch(say);

function say(text) { $("status").textContent = String(text); }

/** Says, at the bottom right, that something was done, or what went on. It leaves when it's clicked, or once there was time to read it. */
let toasting = 0;
function toast(text, wrong = false) {
  clearTimeout(toasting);
  $("toast").classList.toggle("shown", Boolean(text));
  if (!text) return;  // it leaves with its words
  $("toast").textContent = text;
  $("toast").classList.toggle("wrong", wrong);
  toasting = setTimeout(toast, Math.min(8000, 2500 + 50 * text.length));
}
/** The same for what couldn't be done. */
const refuse = (why) => toast(why, true);
$("toast").onclick = () => toast();

/** Asks for files of these kinds (extensions), or for a folder: their paths, none if it's cancelled. */
const pick = (title, extensions = [], several = false) =>
  invoke("pick", { title, extensions, several }).catch((why) => { refuse(String(why)); return []; });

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

// What's picked among a few words is underlined. The line slides there from the one before, its echoes behind it, as the phone's
// does over its icons. It's in the button itself, so it's under it wherever that goes.
const still = matchMedia("(prefers-reduced-motion: reduce)");
const SLIDE = "cubic-bezier(.3, .7, .2, 1)", BEHIND = [460, 340, 240];  // how long each takes, the red one last: it's in front

/** Where the line of these words is, even on its way: for `underline`, once they've changed. */
const underlined = (words) => [...words?.querySelectorAll(".picked-line > i") || []].map((line) => line.getBoundingClientRect());

/** Underlines the one that's picked, from where the line `was`. The words may be others than then, that say the same. */
function underline(words, was = []) {
  const on = words.querySelector("[aria-pressed=true], [aria-current]"), under = make("span", undefined, "picked-line");
  words.querySelector(".picked-line")?.remove();
  if (!on) return;
  under.append(...BEHIND.map(() => make("i")));
  on.append(under);
  if (still.matches || !was.length || !was[0].width) return;
  const { left, width } = under.getBoundingClientRect();
  if (Math.abs(was[2].left - left) < 1 && Math.abs(was[2].width - width) < 1) return;
  [...under.children].forEach((line, i) => line.animate(
    [{ left: `${was[i].left - left}px`, width: `${was[i].width}px` }, { left: "0px", width: `${width}px` }], { duration: BEHIND[i], easing: SLIDE }));
}

/** Words to pick one from: what they're for, what each says, which is picked, and what picking one does. */
function segments(label, options, now, pick, name = "segments") {
  const row = make("div", undefined, name);
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", label);
  for (const [key, text] of Object.entries(options)) {
    const choice = button(text, () => pick(key));
    choice.setAttribute("aria-pressed", key === now);
    row.append(choice);
  }
  underline(row);
  return row;
}

/** One that's pressed twice, for what can't be taken back at once: `sure` is what it says the second time. A double click is one
 * press, and it's as it was after a moment. */
function twice(text, sure, act) {
  let since = 0, calming = 0;
  const made = button(text, () => {
    if (since) return performance.now() - since > 500 ? act() : undefined;
    since = performance.now();
    made.textContent = sure;
    calming = setTimeout(calm, 5000);
  });
  const calm = () => { clearTimeout(calming); since = 0; made.textContent = text; };
  made.classList.add("destroys");
  return made;
}

const GONE = "Couldn't play that take. It may have been moved or deleted.";

/** What plays a recording, and shows where it is in it. `box` holds its play button, and shows whether it's playing. */
function playback(path, box, name, seconds) {
  const player = make("audio"), bar = make("div", undefined, "bar"), at = make("input"), now = make("span", "0:00");
  const all = make("span", seconds ? clock(seconds) : "", "dim"), press = box.querySelector(".play");
  Object.assign(at, { type: "range", min: 0, max: 1, step: "any", value: 0 });
  at.setAttribute("aria-label", `Position in ${name}`);
  const moved = () => { now.textContent = clock(player.currentTime); at.value = player.currentTime; at.style.setProperty("--at", at.value / at.max); };
  const playing = () => {
    box.classList.toggle("playing", !player.paused);
    press.setAttribute("aria-label", `${player.paused ? "Play" : "Pause"} ${name}`);
  };
  player.onloadedmetadata = () => {
    at.max = Number.isFinite(player.duration) ? player.duration : seconds || 1;  // some files don't say
    all.textContent = clock(at.max);
    moved();
  };
  player.ontimeupdate = moved;
  at.oninput = () => { player.currentTime = at.value; moved(); };
  player.onplay = () => { playing(); for (const other of document.querySelectorAll("audio")) if (other !== player) other.pause(); };
  player.onpause = playing;
  bar.append(now, at, all);
  player.preload = "metadata";
  player.src = window.__TAURI__.core.convertFileSrc(path);
  playing();
  return { player, bar };
}

/** A play button, not yet of anything. */
function playButton(pressed) {
  const play = button("", pressed);
  play.className = "play";
  return play;
}

/** Plays a take, unless it would be heard on the one being recorded. */
const hear = (player) => (taking() ? refuse(BUSY) : player.play().catch(() => { if (player.error) refuse(GONE); }));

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
    box.classList.toggle("up", press.getBoundingClientRect().bottom + list.offsetHeight + 12 > innerHeight);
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

/** Something to fill in, over the rest, until it's closed: with Esc, its cross, or a click beside it. */
function openDialog(name, ...parts) {
  const box = make("dialog"), top = make("header", undefined, "row"), close = closeButton(() => box.close());
  top.append(make("h2", name), close);
  box.setAttribute("aria-label", name);
  box.append(top, ...parts);
  box.onclose = () => box.remove();
  box.onpointerdown = ({ target, clientX: x, clientY: y }) => {
    const { left, right, top: over, bottom } = box.getBoundingClientRect();
    if (target === box && (x < left || x > right || y < over || y > bottom)) box.close();
  };
  document.body.append(box);
  box.showModal();
  return box;
}

function closeButton(pressed) {
  const close = button("×", pressed);
  close.className = "dismiss";
  close.setAttribute("aria-label", "Close");
  return close;
}

function showRecording(on) {
  recording = on;
  $("record").textContent = on ? "Stop" : "Record";
  $("sound").classList.toggle("resting", !on);
  if (!on && !singingTake) { levels.length = 0; showLevel(0); }
  if (on) { $("note").hidden = true; say(""); }
  showTaking();
  showMicrophone();
  showFront();
}

/** Whether a take is being recorded: it goes on in any view, with a strip under those but Record to stop it. */
function showTaking() {
  const strip = taking() && !(recording && view === "record");
  $("record").disabled = !ready || singingTake;
  if ($("strip").hidden === strip) $("strip").hidden = !strip;
  if (taking()) showLevel();
}

function beginTaking() {
  levels.length = 0;
  for (const playing of document.querySelectorAll("audio")) playing.pause();
  showLevel(0);
}

async function stopTaking() {
  if (!singingTake) return send("stop");
  await singing.finish();
  if (view !== "sing") singing.stop();  // it isn't there to go back to
}

// How long the take being recorded is, and how loud it has been, the latest on the right.
const levels = [], LOUDEST = 400;
function showLevel(seconds, db) {
  if (seconds !== undefined) $("clock").textContent = $("strip-clock").textContent = clock(seconds);
  if (db !== undefined) levels.push(Math.max(0, Math.min(1, (db + 55) / 50)));
  if (levels.length > LOUDEST) levels.shift();
  for (const canvas of [$("wave"), $("strip-wave")]) if (canvas.clientWidth) drawWave(canvas);
}
new ResizeObserver(() => showLevel()).observe($("wave"));  // as it comes in sight, too
function drawWave(canvas) {
  const wide = canvas.clientWidth, high = canvas.clientHeight, pen = canvas.getContext("2d"), room = Math.floor(wide / 6);
  const first = Math.max(0, levels.length - room), { color, borderColor } = getComputedStyle(canvas);
  canvas.width = Math.round(wide * devicePixelRatio);
  canvas.height = Math.round(high * devicePixelRatio);
  pen.scale(devicePixelRatio, devicePixelRatio);
  for (let i = 0; i < room; i++) {
    const level = levels[first + i], tall = level === undefined ? 3 : Math.max(3, level ** 1.5 * high);
    pen.fillStyle = level === undefined ? borderColor : color;
    pen.beginPath();
    pen.roundRect(i * 6, (high - tall) / 2, 3, tall, 1.5);
    pen.fill();
  }
}

// The microphone takes are recorded with. Singing along and the tuner have their own (views.js).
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
  const pickOne = (name) => () => { mics.chosen = name; send("microphone", { name }); showMicrophone(); showListenings(); };
  picking = menu(shown, () => [[USUAL, pickOne(null), !mics.chosen, mics.usual],
    ...mics.microphones.map(({ name, note }) => [name, pickOne(name), name === mics.chosen, note])],
    { label: "Microphone", opened: () => send("microphones") });
  $("mic").replaceChildren(picking);
}

function question(take) {
  const box = make("div", undefined, "choices"), list = make("div", undefined, "songs");
  const answer = (given) => { send("answer", { take: take.id, answer: given }); goOn(take); };
  take.options.forEach((name, i) => {
    const row = button("", () => answer({ option: i }));
    row.append(make("strong", name));
    list.append(row);
  });
  const form = make("form"), name = make("input"), row = make("div", undefined, "row wrap");
  name.placeholder = take.options.length ? "Another song" : "Song name";
  name.setAttribute("aria-label", name.placeholder);
  name.maxLength = 200;
  form.append(name, make("button", "Save", "main"));
  form.onsubmit = (e) => { e.preventDefault(); if (name.value.trim()) answer({ name: name.value.trim() }); };
  row.append(button("Leave unsorted", () => answer({ unsorted: true })));
  if (take.optional) row.append(button("Skip and don't ask again", () => answer({ skip: true })));
  else row.append(take.name ? button("Don't add it", () => answer({ delete: true })) : twice("Delete", "Really delete?", () => answer({ delete: true })));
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

/** How far along a take being filed is. */
function progressOf(take) {
  const bar = make("progress");
  bar.dataset.take = take.id;
  if (take.progress !== undefined) bar.value = take.progress;
  return bar;
}

/** To the next take there's something to say about, if there's one: what's said of this one is done. */
function goOn(take) {
  const next = session.find((one) => one.id !== take.id && asks(one));
  if (next) turnTo(next.id);
}

let sungTo = null;  // the song sung along to that the take on the page was opened from: going back is to there

/** Shows a take just sung along, from there. */
function openSung(take) {
  front = take.id;
  show("record");
  $("record-view").scrollTop = 0;
  sungTo = take.song;
}

/** Shows one of the new takes on the whole page, or their list again. */
function turnTo(id) {
  sungTo = null;
  front = id;
  showFront();
  $("record-view").scrollTop = 0;
}

/** Hearing a take, whatever became of it. What plays it stays the same as long as its recording does: it isn't cut off. */
let listened = null;  // {id, path, player, box}
function listenTo(take) {
  if (listened?.id === take.id && listened.path === take.path) return listened.box;
  const box = make("div", undefined, "listen");
  box.append(playButton(() => { if (player.paused) hear(player); else player.pause(); }));
  const { player, bar } = playback(take.path, box, "the take", take.seconds);
  box.append(bar, player);
  player.addEventListener("pause", () => setTimeout(showFront, 0));  // what there's to say of it may have waited
  listened = { id: take.id, path: take.path, player, box };
  return box;
}

/** A take on a page of its own: hearing it, and what became of it, or what there is to say about it. */
function shownTake(take) {
  const started = new Date(take.started), result = take.result, row = make("div", undefined, "row wrap");
  const back = button("Back", () => (sungTo && !taking() ? show("sing", { song: sungTo }) : turnTo(null))), parts = [back];
  back.classList.add("back");
  parts.push(make("p", `${take.name ? `${take.name} · ${started.toLocaleDateString()}`
    : dated(take.started)} · ${clock(take.seconds)}`, "dim"));
  if (take.status === "filed") {
    const top = make("div", undefined, "titled");
    top.append(titled(result.song));
    if (typeof result.overall === "number") top.append(make("span", result.overall.toFixed(1), "figure"));
    parts.push(top, listenTo(take));
    if (result.take) parts.push(make("p", `Take ${result.take} of ${result.of}`, "said"));
    if (result.rating && detailed(result.rating)) parts.push(make("p", detailed(result.rating)));
    for (const note of result.notes) parts.push(make("p", note, "dim"));
    parts.push(...lines(WORK_ON, result.furthest, "far"), ...lines(SPOT_ON, result.closest, "close"));
  } else if (take.status === "question") parts.push(titled("Which song is this?"), listenTo(take), question(take));
  else if (take.status === "short") {
    parts.push(titled("Keep this take?"), listenTo(take));
    const answer = (what) => () => { send(what, { take: take.id }); goOn(take); }, keep = button("Keep", answer("keep"));
    keep.className = "main";
    const drop = button("Delete", answer("discard"));
    drop.classList.add("destroys");
    row.append(keep, drop);
  } else {
    parts.push(titled(take.song || STATES[take.status] || STATES.waiting), listenTo(take));
    if (take.song) parts.push(make("p", STATES[take.status] || STATES.waiting));
    if (take.status === "failed") parts.push(make("p", take.error, "failed"));
    if (take.status === "filing") parts.push(make("p", doing, "dim doing"), progressOf(take));
  }
  if (!asks(take)) {
    const unfiled = take.status === "kept" || take.status === "failed" && !take.name;
    if (unfiled) {
      const file = button(take.status === "failed" ? "Try again" : "File it", () => send("keep", { take: take.id }));
      file.className = "main";
      row.append(file);
    }
    const again = button("Record again", () => { hush(); if (taking()) refuse(BUSY); else send("record"); });
    if (!unfiled) again.className = "main";
    row.append(again);
  }
  const unsorted = take.status === "filed" && !result.take;
  if (take.status === "filed" && result.take) row.append(button("Open the song", () => { show("library"); openSong(result.song); }));
  if (take.status === "filed") {
    row.append(twice("Delete", "Really delete?", () => send("delete-take", { title: unsorted ? null : result.song, file: take.path.split("/").pop() })));
  } else if (!asks(take)) {
    const discard = () => send("discard", { take: take.id });
    row.append(take.name ? button("Don't add it", discard) : twice("Delete", "Really delete?", discard));
  }
  return row.children.length ? [...parts, row] : parts;
}

function showTakes(takes) {
  const known = new Set(session.map((take) => take.id)), fresh = takes.filter((take) => !known.has(take.id));
  const asked = new Set(session.filter(asks).map((take) => take.id)), asking = takes.filter(asks);
  if (view !== "record" && view !== "sing" && asking.some((take) => !asked.has(take.id))) toast("A take has a question for you, in Record.");
  document.querySelector("#tabs [data-tab=record]").classList.toggle("asking", asking.length > 0);
  session = takes;
  if (recorded && fresh.length) { front = fresh.at(-1).id; recorded = false; }  // the one just recorded: any other is only listed
  else if (!takes.some((take) => take.id === front)) front = null;
  showFront();
}

/** Says what's going on, unless the take shown does. */
function sayDoing() {
  if (ready && !recording) say($("front").querySelector(".doing") ? "" : doing);
}

function showFront() {
  const take = ready && !recording ? session.find((one) => one.id === front) : undefined, shown = take ? JSON.stringify({ ...take, progress: undefined }) : "";
  $("stage").hidden = Boolean(take);
  $("front").hidden = !take;
  const playing = take && listened?.id === take.id && listened.path !== take.path && !listened.player.paused;  // its file moved, as it was filed
  if (shown !== fronted && !playing) {  // so a name being typed isn't lost
    $("front").replaceChildren(...(take ? shownTake(take) : []));
    fronted = shown;
  }
  if (!take) listened = null;
  if (doing) sayDoing();
  const listed = take || recording ? [] : [...session].reverse().sort((a, b) => asks(b) - asks(a));  // those asking, then the latest
  const list = make("div", undefined, "songs small");
  for (const one of listed) {
    const row = button("", () => turnTo(one.id)), result = one.result;
    row.classList.toggle("asking", asks(one));
    row.classList.toggle("unfiled", one.status === "failed");
    row.append(make("strong", one.status === "filed" ? result.song : one.song || one.name || STATES[one.status] || STATES.waiting),
      make("span", one.status !== "filed" && (one.song || one.name) ? STATES[one.status] || STATES.waiting
        : dated(one.started), "dim"));
    if (typeof result?.overall === "number") row.append(make("span", result.overall.toFixed(1), "score"));
    if (one.status === "filing") row.append(progressOf(one));
    list.append(row);
  }
  $("takes").replaceChildren(...(listed.length ? [make("h2", "New takes"), list] : take || recording ? [] : recentSongs()));
}

/** The songs sung last, when there are no new takes. */
function recentSongs() {
  const recent = (songs || []).filter((song) => song.latest).sort((a, b) => b.latest.localeCompare(a.latest)).slice(0, 3);
  const list = make("div", undefined, "songs small");
  list.append(...recent.map((song) => songRow(song, () => { show("library"); openSong(song.title); })));
  return recent.length ? [make("h2", "Recent songs"), list] : [];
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
    if (taking()) stopTaking();  // it's kept, to be filed once they're there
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
    showListenings();
  },
  setup({ why }) { ready = false; showRecording(false); setup(true); say(why); },
  microphones(said) {
    mics = said;
    const list = picking?.querySelector(".list");
    if (list && !list.hidden) picking.refill(); else showMicrophone();
    if (pickingTake && !pickingTake.querySelector(".list").hidden) pickingTake.refill(); else showTakeMic();
  },
  "sung-lost"() { singing.finish(); },
  recording() { front = null; beginTaking(); showRecording(true); if (view !== "record") show("record"); },
  level({ seconds, db }) {
    if (singingTake) return showLevel(seconds, db);  // it's sung along, and recorded with another microphone
    if (!recording) return;
    showLevel(seconds, db);
    if (db > -1) loudAt = seconds;
    if ((seconds - loudAt < 2) !== tooLoud) showMicrophone(tooLoud = !tooLoud);
  },
  recorded() { loudAt = -9; tooLoud = false; recorded = true; showRecording(false); },
  takes({ takes }) {
    showTakes(takes);
    showSung();
    const now = takes.filter((take) => take.status === "filed").length;
    if (now !== filed && view === "library") openLibrary();
    filed = now;
  },
  update({ version }) {
    $("update").firstElementChild.textContent = `Zong ${version} is out.`;
    $("update").lastElementChild.onclick = () => invoke("open_release").catch((why) => refuse(String(why)));
    $("update").hidden = false;
  },
  waiting({ count }) {
    $("waiting").hidden = !count;
    $("waiting").textContent = `File ${count} take${count === 1 ? "" : "s"} recorded earlier`;
  },
  progress({ take, share }) {
    const one = session.find((other) => other.id === take);
    if (one) one.progress = share;
    for (const bar of document.querySelectorAll("progress[data-take]")) if (bar.dataset.take === take) bar.value = share;
  },
  step(said) {
    doing = said.doing || "";
    for (const place of document.querySelectorAll(".doing")) place.textContent = doing;
    sayDoing();
  },
  done({ text }) { toast(text); },
  note({ text }) { tell(text, toast); },
  error({ text }) { tell(text, refuse); },
  server(where) { serverIs(where); tuning.prepare().catch(() => {}); },  // it's tried again when Tune is opened
  restart() { say("Opening your library…"); show("record"); invoke("restart"); },
  stopped({ why, asked }) {
    ready = false;
    singing.stop();
    views[view].leave?.();
    awaitServer();
    about.clear();
    looked.clear();
    if (asked) { session = []; front = null; showRecording(false); start(); return; }
    showRecording(false);
    say(`Zong stopped unexpectedly.\n${why}`);
    offer("Restart", start);
  },
};

/** Record has a place of its own for what's to be read at leisure: elsewhere, `aside` says it. */
function tell(text, aside) {
  $("note").textContent = text;
  $("note").hidden = false;
  if (view !== "record") aside(text);
}

// Where Sing, Replay and Tune ask for what they show (views.js): known once Python says so.
let server, serverIs;
function awaitServer() { server = new Promise((resolve) => { serverIs = resolve; }); }
awaitServer();

// The views. Each draws itself as it's opened, with what's known: what isn't yet has its place drawn, and comes into it.
const views = {
  record: { open: () => showFront() },
  library: { open: () => openLibrary() },
  sing: { open: ({ song }) => showSing(song), leave: () => { if (!singingTake) singing.stop(); } },
  replay: { open: ({ song, take }) => replaying.start(song, take), leave: () => replaying.stop() },
  tune: { open: () => tuning.start(), leave: () => tuning.stop() },
  phone: { open: () => send("phone") },
  settings: { open: () => send("settings") },
};
let view = "record";
const BUSY = "Stop recording first.";

function show(name, asked = {}) {
  if (taking() && (name === "replay" || asked.song)) return refuse(BUSY);  // it would be heard on the take
  views[view].leave?.();
  sungTo = null;
  view = name;
  toast();
  const tabs = $("tabs"), was = underlined(tabs), under = name === "replay" || name === "sing" ? "library" : name;  // both are opened from a song
  for (const tab of document.querySelectorAll("#tabs button")) {
    if (tab.dataset.tab === under) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current");
  }
  underline(tabs, was);
  for (const known of Object.keys(views)) $(`${known}-view`).hidden = known !== name;
  for (const playing of document.querySelectorAll("audio")) playing.pause();
  views[name].open(asked);
  showTaking();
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
    if (name === "record" && (view === "record" || take && ["filed", "skipped", "failed"].includes(take.status))) front = null;  // it's been seen
    if (name === "library" && view === "library" && !batch) backToSongs(); else show(name);
  };
}

async function start() {
  $("again").hidden = true;
  setup(false);
  say("Starting…");
  try { await invoke("start"); } catch (e) { say(e); offer("Restart", start); }
}

underline($("tabs"));
$("record").onclick = () => { hush(); send(recording ? "stop" : "record"); };
$("strip-stop").onclick = stopTaking;
$("strip-open").onclick = () => show(singingTake ? "sing" : "record");
$("waiting").onclick = () => { $("waiting").hidden = true; send("file-waiting"); };
window.addEventListener("load", () => {  // the other views' scripts too
  listen("zong", ({ payload }) => heard[payload.event]?.(payload)).then(start);
});
