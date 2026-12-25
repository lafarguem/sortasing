// Tuning a guitar: the latest the microphone heard goes to Zong, over and over, and each answer says which string of the
// tuning it's taken for, and how far from it: shown on a line from 50 cents flat to 50 sharp. Zong keeps nothing between
// two of them (tuner.py).
"use strict";

/** Drawn in `box`. `changed`: told when the tunings there are, or the one picked, are to be shown again. */
function Tuning(box, mac, mic, changed) {
  const $ = (id) => document.getElementById(id);
  const TUNED_KEPT = 1000;  // a reading stays this long (ms) once the string has died away, faded
  const tunedColors = { "on-it": "var(--ok)", near: "var(--near)", far: "var(--far)" };
  const tuning = { context: null, stream: null, heard: null, filled: 0, tunings: [], limits: null, chosen: 0, only: null,
                   reading: null, readAt: 0, screen: null };

  box.classList.add("stage");
  box.innerHTML = `
  <div class="plucked"><div id="t-note"></div><div id="t-state"></div></div>
  <div id="t-meter"><div id="t-needle" hidden></div></div>
  <div id="t-ends"><span>Flat</span><span>Sharp</span></div>
  <div id="t-strings"></div>
  <p class="dim" id="t-wait"></p>`;

  /** Gets the tunings, which never change: asked for ahead, they're there when it's opened. */
  async function prepare() {
    if (tuning.limits) return;
    const limits = await mac.json("tune");
    const named = kept("zong-tuning");
    Object.assign(tuning, { limits, tunings: limits.tunings, chosen: Math.max(0, limits.tunings.findIndex((known) => known.name === named)) });
    showStrings();
    changed();
  }

  async function start() {
    stop();
    const context = tuning.context = new AudioContext();  // made in the tap itself, or a phone keeps it silent
    const left = () => tuning.context !== context, failed = (why) => { if (left()) return; stop(); $("t-state").textContent = ""; $("t-wait").textContent = why; };
    $("t-wait").textContent = "";
    showTuned(null);
    let stream;
    try { stream = await mic.open(); } catch (error) { return failed(mac.whyNoMicrophone(error, "open Tune again.")); }
    if (left()) return mic.release(stream);
    tuning.stream = stream;
    try {
      await Promise.all([context.resume(), prepare()]);
      if (left()) return;
      tuning.heard = new Float32Array(Math.ceil(tuning.limits.seconds * context.sampleRate));
      await tap(context, stream, hear);
    } catch (error) { return failed(mac.why(error, "Couldn't start the tuner")); }
    if (left()) return;
    tuning.screen = awake();
    send(context);
  }

  function stop() {
    if (tuning.stream) mic.release(tuning.stream);
    tuning.context?.close().catch(() => {});
    tuning.screen?.release();
    Object.assign(tuning, { context: null, stream: null, heard: null, filled: 0, only: null, reading: null, readAt: 0, screen: null });
  }

  function hear(samples) {  // the latest the microphone heard, the oldest of it let go
    const { heard } = tuning;
    if (!heard) return;
    if (samples.length >= heard.length) heard.set(samples.subarray(samples.length - heard.length));
    else {
      heard.copyWithin(0, samples.length);
      heard.set(samples, heard.length - samples.length);
    }
    tuning.filled = Math.min(heard.length, tuning.filled + samples.length);
  }

  function pick(i) {
    Object.assign(tuning, { chosen: i, only: null, reading: null });
    keep("zong-tuning", tuning.tunings[i].name);
    showStrings();
    changed();
  }

  // The tuning's strings, from the lowest: tapping one keeps to it, tapping it again goes back to whichever is nearest.
  function showStrings() {
    const strings = tuning.tunings[tuning.chosen].strings.map((string, i) => {
      const choice = make("button", string);
      choice.type = "button";
      choice.addEventListener("click", () => {
        Object.assign(tuning, { only: tuning.only === i ? null : i, reading: null });
        showTuned(null);
      });
      return choice;
    });
    $("t-strings").replaceChildren(...strings);
    showTuned(null);
  }

  // Sends the latest heard, as soon as the Mac has answered for what was sent before.
  async function send(context) {
    while (tuning.context === context) {
      if (tuning.filled < tuning.heard.length) { await sleep(30); continue; }
      const pcm = Int16Array.from(tuning.heard, (x) => Math.max(-32768, Math.min(32767, Math.round(x * 32768))));
      const chosen = tuning.chosen, only = tuning.only;
      const query = `rate=${Math.round(context.sampleRate)}&tuning=${encodeURIComponent(tuning.tunings[chosen].name)}` +
        (only === null ? "" : `&string=${only}`);
      let answer = null;
      try {
        const response = await mac.ask(`tune/audio?${query}`, { method: "POST", body: pcm.buffer, headers: { "Content-Type": "application/octet-stream" } });
        if (response.ok) answer = await response.json();
      } catch (_) { /* the Mac is out of reach */ }
      if (tuning.context !== context) return;
      if (!answer) {
        $("t-wait").textContent = mac.goneMeanwhile;
        await sleep(1000);
        continue;
      }
      $("t-wait").textContent = "";
      if (tuning.chosen === chosen && tuning.only === only) showTuned(answer.reading);  // else: asked of another string
      await sleep(40);
    }
  }

  // The string you're on, and how far from its note: green within a few cents, yellow a little further, red beyond.
  function showTuned(reading) {
    const now = performance.now();
    if (reading) Object.assign(tuning, { reading, readAt: now });
    else if (now - tuning.readAt > TUNED_KEPT) tuning.reading = null;
    const shown = tuning.reading, strings = tuning.tunings[tuning.chosen]?.strings;
    const style = !shown ? "" : Math.abs(shown.cents) <= tuning.limits.inTune ? "on-it"
      : Math.abs(shown.cents) <= tuning.limits.near ? "near" : "far";
    [...$("t-strings").children].forEach((choice, i) => {
      choice.className = [tuning.only === i ? "only" : "", shown && shown.string === i ? style : ""].join(" ").trim();
    });
    const note = $("t-note"), needle = $("t-needle"), said = $("t-state");
    needle.hidden = !shown;
    for (const part of [note, needle, said]) part.classList.toggle("faded", Boolean(shown) && !reading);
    if (!shown) {
      note.textContent = tuning.only === null ? "" : strings[tuning.only];
      note.className = "dim";
      said.className = "dim";
      said.textContent = tuning.only === null ? "Pluck a string…" : `Pluck the ${strings[tuning.only]} string…`;
      return;
    }
    note.textContent = strings[shown.string];
    note.className = said.className = `${style}${reading ? "" : " faded"}`;
    needle.style.left = `${50 + Math.max(-50, Math.min(50, shown.cents))}%`;
    needle.style.background = tunedColors[style];
    said.textContent = Math.abs(shown.cents) < 50 ? shown.advice : `${shown.advice}: you're on ${shown.heard}`;
  }

  return { prepare, start, stop, pick, relisten: () => { if (tuning.context) start(); },
           names: () => tuning.tunings.map((known) => known.name), chosen: () => tuning.chosen };
}
