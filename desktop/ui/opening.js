// The opening: a spark zings along a line, from left to right. The signal of the logo bursts out of it on its way, rings
// as a string does, and the name lands under it. Then the line goes up to be the one under the tabs. All of it plays
// over the window while Python starts, so nothing waits for it. A click or a key skips it; Settings turns the sound off.
"use strict";

const opening = { sound: null, SILENT: "zong-silent" };
const WOBBLE = 10;  // how many times a second it swings

/** The sound of it zinging past: "zzz" as it comes from the left, "o" as it goes by, `at` + PASS, and "ng" as it's gone
 * to the right. Its pitch drops as it passes, as a car's does. */
const PASS = 0.17;
function zong(audio, at, out) {
  const curve = (param, points) => {
    param.setValueAtTime(points[0][1], at);
    for (const [time, value] of points.slice(1)) param.exponentialRampToValueAtTime(value, at + time);
  };
  const filter = (type, q, points) => {
    const made = audio.createBiquadFilter();
    made.type = type;
    made.Q.value = q;
    curve(made.frequency, points);
    return made;
  };
  const level = (points) => { const made = audio.createGain(); curve(made.gain, points); return made; };
  const chain = (...nodes) => { nodes.reduce((from, to) => (from.connect(to), to)); };

  const side = audio.createStereoPanner();
  side.pan.setValueAtTime(-0.95, at);
  side.pan.linearRampToValueAtTime(-0.6, at + PASS - 0.07);
  side.pan.linearRampToValueAtTime(0.6, at + PASS + 0.08);
  side.pan.linearRampToValueAtTime(0.85, at + PASS + 0.35);
  side.connect(out);

  // What buzzes: two strings a little apart, through a mouth's two resonances.
  const near = level([[0, 0.01], [0.09, 0.16], [PASS, 1], [PASS + 0.09, 0.5], [PASS + 0.3, 0.12], [PASS + 0.7, 0.001]]);
  const ringing = audio.createGain(), wobble = audio.createOscillator(), depth = level([[0, 0.0001], [PASS, 0.4], [PASS + 0.5, 0.001]]);
  wobble.frequency.value = WOBBLE;  // it rings as the line does
  chain(wobble, depth, ringing.gain);
  wobble.start(at);
  wobble.stop(at + PASS + 0.75);
  chain(near, ringing, side);
  const mouth = [[2.5, 1, [[0, 520], [PASS - 0.04, 560], [PASS + 0.02, 1050], [PASS + 0.12, 860], [PASS + 0.3, 520]]],
                 [4, 0.9, [[0, 3600], [PASS - 0.04, 3300], [PASS + 0.02, 2100], [PASS + 0.12, 1750], [PASS + 0.3, 2300]]]];
  const strings = audio.createGain();
  for (const [q, loud, points] of mouth) {
    const made = audio.createGain();
    made.gain.value = loud;
    chain(strings, filter("bandpass", q, points), made, near);
  }
  for (const apart of [1, 1.007]) {
    const string = audio.createOscillator();
    string.type = "sawtooth";
    curve(string.frequency, [[0, 415], [PASS - 0.04, 440], [PASS + 0.05, 233], [PASS + 0.2, 220], [PASS + 0.7, 220]].map(
      ([time, note]) => [time, note * apart]));
    string.connect(strings);
    string.start(at);
    string.stop(at + PASS + 0.75);
  }

  // The "z", and the air it cuts.
  const air = audio.createBufferSource(), noise = audio.createBuffer(1, audio.sampleRate, audio.sampleRate);
  const samples = noise.getChannelData(0);
  for (let i = 0; i < samples.length; i++) samples[i] = 2 * Math.random() - 1;
  air.buffer = noise;
  chain(air, filter("bandpass", 1.4, [[0, 7500], [PASS, 6500], [PASS + 0.25, 2400]]),
    level([[0, 0.01], [PASS - 0.06, 0.22], [PASS - 0.01, 0.26], [PASS + 0.06, 0.08], [PASS + 0.3, 0.001]]), side);
  air.start(at);
  air.stop(at + 0.95);

  // What it leaves ringing: a chime, an A and its fifth.
  for (const [ratio, loud, lasts] of [[2, 0.2, 0.8], [3, 0.13, 0.75], [4, 0.13, 0.9], [8, 0.05, 0.6]]) {
    const ring = audio.createOscillator();
    ring.frequency.value = 220 * ratio;
    chain(ring, level([[0, 0.0001], [PASS, 0.0001], [PASS + 0.012, loud], [PASS + lasts, 0.0001]]), side);
    ring.start(at);
    ring.stop(at + PASS + lasts);
  }
}

/** Fades it out: skipped, or a take is about to be recorded, which it mustn't be heard on. */
function hush() {
  if (!opening.sound) return;
  const { audio, out } = opening.sound;
  opening.sound = null;
  out.gain.setTargetAtTime(0, audio.currentTime, 0.02);
  setTimeout(() => audio.close(), 150);
}

/** The logo's line: flat, but for the signal in its middle. `u` is how far from it. (The icon's, icon.svg, is calmer.) */
const signal = (u) => Math.exp(-((u * 1.55) ** 2)) * Math.cos(u * 7.6);
const eased = (x) => { const u = Math.min(1, Math.max(0, x)); return u * u * (3 - 2 * u); };
/** Goes to 1, a little past it first. */
const sprung = (x) => (x <= 0 ? 0 : 1 - Math.exp(-9 * x) * Math.cos(15 * x));

const PASSES = 0.2, SPEED = 2.9, LEAVES = 0.85, LANDS = 1.1;  // seconds, but for the speed: windows a second

/** Draws it as it is `t` seconds in. */
function draw(pen, wide, high, t, colors, tabs, sparks) {
  const leaving = eased((t - LEAVES) / (LANDS - LEAVES)), middle = wide / 2;
  const height = Math.min(130, high * 0.2), reach = Math.min(150, wide * 0.2);
  const base = high * 0.44, y0 = base + (tabs - base) * leaving, tall = height * (1 - leaving);
  const passed = (x) => t - PASSES - (x - middle) / (SPEED * wide);  // for how long
  const at = (x) => {
    const since = passed(x);
    if (since <= 0) return y0;
    const rings = 1 + 1.1 * Math.exp(-8.5 * since) * Math.cos(2 * Math.PI * WOBBLE * since + 2.6);
    return y0 - tall * signal((x - middle) / reach) * rings * Math.min(1, since * 45);
  };

  pen.clearRect(0, 0, wide, high);
  pen.globalAlpha = 1 - leaving;
  pen.fillStyle = colors.bg;
  pen.fillRect(0, 0, wide, high);

  // The line: as wide as the window while it's drawn, then as the logo, then as the window again.
  const spark = middle + (t - PASSES) * SPEED * wide;
  const half = middle + (reach * 1.62 - middle) * eased((t - 0.36) / 0.24) * (1 - leaving);
  const from = middle - half, to = Math.min(middle + half, spark);
  pen.lineCap = pen.lineJoin = "round";
  const trace = (start, end) => {
    pen.beginPath();
    for (let x = start; x < end; x += 0.75) pen.lineTo(x, at(x));
    pen.lineTo(end, at(end));
    pen.stroke();
  };
  if (to > from) {
    const paint = pen.createLinearGradient(middle - reach, 0, middle + reach, 0);
    for (const [stop, color] of [[0.15, colors.fg], [0.5, colors.hot], [0.85, colors.fg]]) paint.addColorStop(stop, color);
    pen.strokeStyle = paint;
    const flash = Math.exp(-7 * Math.max(0, t - PASSES)) * (t > PASSES ? 1 : 0);
    pen.lineWidth = 12 - 11 * leaving;
    pen.shadowColor = colors.hot;
    pen.shadowBlur = (14 + 50 * flash) * (1 - leaving);
    pen.globalAlpha = 1 - 0.86 * leaving;  // the line under the tabs is faint
    trace(from, to);
    pen.shadowBlur = 0;
  }
  pen.globalAlpha = 1;

  // The spark, and what it leaves in the air.
  if (spark < wide * 1.5) {
    const tail = spark - wide * 0.3, trail = pen.createLinearGradient(tail, 0, spark, 0);
    trail.addColorStop(0, "rgba(255, 74, 52, 0)");
    trail.addColorStop(0.8, "rgba(255, 74, 52, .9)");
    trail.addColorStop(1, "#ffe9d6");
    pen.strokeStyle = trail;
    pen.lineWidth = 14;
    pen.shadowColor = "#ff7a4a";
    pen.shadowBlur = 34;
    if (spark > 0) trace(Math.max(0, tail), Math.min(wide + 20, spark));
    pen.fillStyle = "#fff6ea";
    pen.beginPath();
    pen.arc(spark, y0, 11, 0, 7);
    pen.fill();
    pen.shadowBlur = 0;
  }
  for (const { x, vx, vy, lasts, size } of sparks) {
    const since = passed(middle + x * reach);
    if (since < 0 || since > lasts) continue;
    const slowed = (1 - Math.exp(-4 * since)) / 4, left = 1 - since / lasts;
    pen.globalAlpha = left;
    pen.fillStyle = left > 0.6 ? "#ffd9b8" : colors.hot;
    pen.beginPath();
    pen.arc(middle + x * reach + vx * slowed, y0 + vy * slowed + 700 * since * since, size * left, 0, 7);
    pen.fill();
  }

  // The name, a letter after the other.
  pen.font = "800 46px -apple-system, sans-serif";
  pen.textAlign = "center";
  pen.fillStyle = colors.fg;
  const letters = [..."ZONG"], widths = letters.map((letter) => pen.measureText(letter).width + 9);
  let x = middle - widths.reduce((sum, width) => sum + width, 0) / 2;
  letters.forEach((letter, i) => {
    const since = t - PASSES - 0.03 - 0.032 * i, size = sprung(since * 1.9);
    if (since > 0) {
      pen.save();
      pen.globalAlpha = Math.min(1, since * 20) * (1 - eased((t - LEAVES) / 0.13));
      pen.translate(x + widths[i] / 2, base + height + 70 + 26 * (1 - size));
      pen.rotate(0.35 * (1 - size));
      pen.scale(0.4 + 0.6 * size, 0.4 + 0.6 * size);
      pen.fillText(letter, 0, 0);
      pen.restore();
    }
    x += widths[i];
  });
  pen.globalAlpha = 1;
}

function play() {
  const canvas = document.getElementById("opening"), pen = canvas.getContext("2d");
  const style = getComputedStyle(document.documentElement), color = (name) => style.getPropertyValue(name).trim();
  const colors = { bg: color("--bg"), fg: color("--fg"), hot: "#ff4a34" };
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const sparks = Array.from({ length: 46 }, () => ({ x: (Math.random() - 0.5) * 1.5, vx: 400 + 1700 * Math.random(),
    vy: 2100 * (Math.random() - 0.62), lasts: 0.2 + 0.4 * Math.random(), size: 1.5 + 3 * Math.random() }));
  let began = null;
  const frame = (now) => {
    if (!canvas.isConnected) return;
    began ??= now;
    const wide = innerWidth, high = innerHeight, t = (now - began) / 1000;
    if (canvas.width !== Math.round(wide * devicePixelRatio) || canvas.height !== Math.round(high * devicePixelRatio)) {
      canvas.width = Math.round(wide * devicePixelRatio);
      canvas.height = Math.round(high * devicePixelRatio);
    }
    pen.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
    if (t >= LANDS) { canvas.remove(); return; }
    canvas.classList.add("drawn");  // it has the background from here on
    draw(pen, wide, high, still ? Math.max(LEAVES - 0.05, t) : t, colors, document.getElementById("tabs").getBoundingClientRect().bottom,
         still ? [] : sparks);
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
  setTimeout(() => canvas.remove(), 1000 * LANDS + 400);  // frames stop while the window is covered

  const skip = () => { hush(); canvas.remove(); };
  canvas.addEventListener("pointerdown", skip);
  addEventListener("keydown", () => { if (canvas.isConnected) skip(); }, { once: true });
  if (localStorage.getItem(opening.SILENT)) return;
  try {
    const audio = new AudioContext(), out = audio.createGain();
    out.gain.value = 0.6;
    out.connect(audio.destination);
    opening.sound = { audio, out };
    zong(audio, audio.currentTime + PASSES - PASS, out);
    setTimeout(hush, 1300);
  } catch (_) { /* it opens without a sound */ }
}
play();
