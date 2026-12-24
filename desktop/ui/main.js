// The window: shows what Woodshed's Python side says (src/woodshed/desktop.py lists it all), and tells it what to do.
"use strict";

const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;
const $ = (id) => document.getElementById(id);

let ready = false, recording = false, home = "";
const cards = new Map();  // take id -> [what it shows, its element]: one that hasn't changed is left as it is

const send = (what, more = {}) => invoke("send", { asked: { do: what, ...more } }).catch(say);

function say(text) { $("status").textContent = String(text); }

function clock(seconds) {
  return `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
}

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
  head.append(make("span", new Date(take.started).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })),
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
    made.append(make("p", take.status === "filing" ? "Filing…" : "Waiting to be filed", "dim"));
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

const heard = {
  ready({ library, microphone }) {
    ready = true;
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
  takes({ takes }) { showTakes(takes); },
  waiting({ count }) {
    $("waiting").hidden = !count;
    $("waiting").textContent = `File ${count} take${count === 1 ? "" : "s"} recorded earlier`;
  },
  step({ doing }) { if (!recording) say(doing || home); },
  note({ text }) { $("note").textContent = text; $("note").hidden = false; },
  error({ text }) { $("note").textContent = text; $("note").hidden = false; },
  stopped({ why }) {
    ready = false;
    showRecording(false);
    say(`Woodshed stopped unexpectedly.\n${why}`);
    $("again").hidden = false;
  },
};

async function start() {
  $("again").hidden = true;
  say("Starting…");
  try { await invoke("start"); } catch (e) { say(e); $("again").hidden = false; }
}

$("record").onclick = () => send(recording ? "stop" : "record");
$("waiting").onclick = () => { $("waiting").hidden = true; send("file-waiting"); };
$("again").onclick = start;
listen("woodshed", ({ payload }) => heard[payload.event]?.(payload)).then(start);
