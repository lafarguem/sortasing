// What the window (desktop/ui) and the phone's page (phone.html) share. Each file here is a plain script: the window loads
// them, and page.py puts them in the page.
"use strict";

function make(tag, text, name) {
  const made = document.createElement(tag);
  if (text !== undefined) made.textContent = text;
  if (name) made.className = name;
  return made;
}

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** What's kept in the browser, which may not let it be. */
const kept = (name) => { try { return localStorage.getItem(name); } catch (_) { return null; } };
const keep = (name, value) => { try { localStorage.setItem(name, String(value)); } catch (_) { /* not kept */ } };
const keptNumber = (name, otherwise) => { const value = parseFloat(kept(name)); return Number.isFinite(value) ? value : otherwise; };

/** Lines where some are to come: drawn, empty, until they do (shared.css). */
function bones(count, name = "") {
  return Array.from({ length: count }, () => { const bone = make("div", undefined, `bone ${name}`); bone.setAttribute("aria-hidden", "true"); return bone; });
}

/** Zong on the Mac, asked over HTTP (phone.py). `at()`: its address and the key it wants, or a promise of them. `gone` and
 * `goneMeanwhile`: what to say when it doesn't answer. */
function Mac({ at, gone, goneMeanwhile, allow }) {
  const ask = async (path, more = {}) => {
    const { url, key } = await at();
    return fetch(url + path, { cache: "no-store", ...more, headers: { ...(key ? { "X-Zong-Key": key } : {}), ...more.headers } });
  };
  const get = async (path, more) => {
    const response = await ask(path, more);
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || `the Mac answered ${response.status}`);
    return response;
  };
  return {
    ask, get, goneMeanwhile,
    json: async (path) => (await get(path)).json(),
    sound: async (path) => (await get(path)).arrayBuffer(),
    post: (path, asked) => get(path, { method: "POST", ...(asked && { body: JSON.stringify(asked), headers: { "Content-Type": "application/json" } }) }),
    why: (error, what) => (error instanceof TypeError ? gone : `${what}: ${error.message}.`),
    whyNoMicrophone: (error, then) => (error.name === "NotAllowedError" ? `${allow}, then ${then}` : `Can't use the microphone: ${error.message}`),
  };
}

/** Keeps the screen on until it's let go. */
function awake() {
  let lock = null, over = false;
  try {  // not waited for: a browser can leave it unanswered
    navigator.wakeLock.request("screen").then((got) => { if (over) got.release().catch(() => {}); else lock = got; }, () => {});
  } catch (_) { /* the screen may sleep */ }
  return { release() { over = true; lock?.release().catch(() => {}); } };
}

/** When a take was recorded, as it's written on this device: the time, after the day if it isn't today, and the year if it isn't this one. */
function dated(recorded) {
  const at = new Date(String(recorded).replace(" ", "T")), now = new Date();
  if (Number.isNaN(at.getTime())) return recorded;
  const year = at.getFullYear() === now.getFullYear() ? {} : { year: "numeric" };
  const day = at.toDateString() === now.toDateString() ? {} : { day: "numeric", month: "short", ...year };
  return at.toLocaleString([], { ...day, hour: "numeric", minute: "2-digit" });
}
