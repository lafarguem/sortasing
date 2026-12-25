// The opening: the Z of the logo zings in from the left, and an image of it stays wherever it's been. They fade, but for
// the last three, which close up on it: the logo's echo. Then it's off to the right. All of it plays over the window while
// Python starts, so nothing waits for it. A click or a key skips it; Settings turns the sound off.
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
  side.pan.setValueAtTime(-0.95, at);  // where the line's end is, as it slashes: right, back left, then away
  for (const [time, where] of [[PASS - 0.05, 0.4], [PASS + 0.05, -0.5], [PASS + 0.17, 0.9]]) side.pan.linearRampToValueAtTime(where, at + time);
  side.connect(out);

  // What buzzes: two strings a little apart, through a mouth's two resonances.
  const near = level([[0, 0.01], [0.09, 0.16], [PASS, 1], [PASS + 0.09, 0.5], [PASS + 0.3, 0.12], [PASS + 0.7, 0.001]]);
  const ringing = audio.createGain(), wobble = audio.createOscillator(), depth = level([[0, 0.0001], [PASS, 0.4], [PASS + 0.5, 0.001]]);
  wobble.frequency.value = WOBBLE;  // it rings, as a string does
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

const eased = (x) => { const u = Math.min(1, Math.max(0, x)); return u * u * (3 - 2 * u); };
const mix = (from, to, share) => from + (to - from) * share;
/** Goes to 1, `swing`ing past it as it settles. */
const settled = (time, speed, swing) => (time <= 0 ? 0 : 1 - Math.exp(-speed * time) * Math.cos(swing * time));

const LEAVES = 0.64, LANDS = 0.86;  // seconds
const ECHO = [[-62, 0.24], [-30, 0.53], [2, 1]];  // the logo's, the furthest first: where, from its middle, and how red

/** The logo's Z, as icon.svg has it (490 units by 480), its middle at x, y: a bar, a slant that's a wave, a bar. `wave`:
 * how much of one; `stretch`: how far it's drawn out sideways. */
function letter(pen, x, y, scale, wave, stretch, lean) {
  const w = 490, h = 480, thick = 116, x1 = (w - thick) / 2, y1 = (h - thick) / 2, long = Math.hypot(2 * x1, 2 * y1);
  pen.save();
  pen.transform(scale * stretch, 0, -lean * scale, scale, x, y);
  pen.beginPath();
  pen.roundRect(-w / 2, -h / 2, w - thick / 2, thick, [10, 0, 0, 10]);
  pen.roundRect((thick - w) / 2, h / 2 - thick, w - thick / 2, thick, [0, 10, 10, 0]);
  pen.fill();
  pen.beginPath();
  for (let i = 0; i <= 60; i++) {
    const along = i / 60, off = -88 * wave * Math.sin(2 * Math.PI * along) / long;
    pen.lineTo(x1 - 2 * x1 * along - y1 * off, 2 * y1 * along - y1 - x1 * off);
  }
  pen.lineWidth = thick;
  pen.lineCap = pen.lineJoin = "round";
  pen.stroke();
  pen.restore();
}

/** Draws it as it is `t` seconds in. */
function draw(pen, wide, high, t, colors) {
  const leaving = eased((t - LEAVES - 0.08) / (LANDS - LEAVES - 0.08)), middle = wide / 2, y = high / 2;
  const unit = Math.min(0.62, wide / 1000, high / 900), scale = unit * 0.86;
  pen.clearRect(0, 0, wide, high);
  pen.globalAlpha = 1 - leaving;
  pen.fillStyle = colors.bg;
  pen.fillRect(0, 0, wide, high);

  const from = -300 * scale, stop = middle + 50 * unit, away = wide + 420 * scale;
  const place = (time) => (time <= 0.02 ? from
    : mix(from, stop, settled(time - 0.02, 15, 13)) + (away - stop) * Math.max(0, (time - LEAVES) / 0.13) ** 2.2);
  const passes = (x, start) => { let time = start; while (place(time) < x && time < start + 0.4) time += 0.002; return time; };
  const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)), under = rgb(colors.bg), red = rgb(colors.hot);
  const image = (x, share, lean) => {  // faded by its color: were it see-through, its strokes would show
    if (share < 0.01) return;
    pen.fillStyle = pen.strokeStyle = `rgb(${red.map((part, i) => Math.round(mix(under[i], part, share))).join()})`;
    letter(pen, x, y, scale, 1, 1, lean);
  };

  // Its images, the oldest first. As it leaves, the echo is only images again, which fade.
  const gone = Math.max(0, (t - LEAVES) / 0.13), COUNT = 8;
  for (let i = 0; i < COUNT; i++) {
    const x = mix(from, stop, (i + 0.9) / (COUNT + 0.35)), since = t - passes(x, 0.02), left = COUNT - 1 - i;
    if (since < 0) break;
    if (left >= ECHO.length) image(mix(x, stop, 0.12 * eased(since / 0.2)), (i % 2 ? 0.45 : 0.2) * Math.exp(-11 * since), 0.3);
    else {
      const [off, share] = ECHO[ECHO.length - 1 - left];
      image(mix(x, middle + off * unit, settled(since - 0.05 - 0.02 * left, 17, 11)), share * Math.exp(-2.2 * gone * (1 + 0.35 * left)),
            0.3 * Math.exp(-14 * since));
    }
  }
  for (let i = 1; gone > 0 && i <= 4; i++) {
    const x = mix(stop, away, i / 5), since = t - passes(x, LEAVES);
    if (since >= 0) image(x, (i % 2 ? 0.8 : 0.42) * Math.exp(-13 * since), 0.3);
  }

  // The Z itself: it leans and stretches by its speed, and its slant quivers as it stops.
  const speed = (place(t) - place(t - 0.008)) / 0.008 / wide, still = t - 0.2;
  const wave = still > 0 ? 1 + 0.7 * Math.exp(-9 * still) * Math.sin(18 * Math.PI * still) : 1;
  if (t > 0.02 && place(t) < away) {
    pen.fillStyle = pen.strokeStyle = colors.fg;
    pen.shadowColor = colors.hot;
    for (const glow of [Math.min(40, Math.abs(speed) * 8), 0]) {  // the glow first, so that it isn't on the Z
      pen.shadowBlur = glow;
      letter(pen, place(t), y, scale, wave, 1 + Math.min(0.35, Math.abs(speed) * 0.04), Math.max(-0.3, Math.min(0.35, speed * 0.05)));
    }
  }
  pen.globalAlpha = 1;
}

function play() {
  const canvas = document.getElementById("opening"), pen = canvas.getContext("2d");
  const style = getComputedStyle(document.documentElement), color = (name) => style.getPropertyValue(name).trim();
  const colors = { bg: color("--bg"), fg: color("--fg"), hot: "#ff4b33" };
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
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
    draw(pen, wide, high, still ? LEAVES - 0.05 : t, colors);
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
    zong(audio, audio.currentTime, out);
    setTimeout(hush, 1300);
  } catch (_) { /* it opens without a sound */ }
}
play();
