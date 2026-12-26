// Replaying a take over its song's melody: Zong lays the melody along the take (replay.py), each moment of the take given
// the moment of the original it sings, and sends what to draw with the take itself. The take plays here, and the picture
// is the one drawn when singing along, with all you sang there from the start.
"use strict";

/** Drawn in `box`. `leave`: what the button that says `leaving` does. */
function Replaying(box, mac, leave, leaving) {
  const $ = (id) => document.getElementById(id);
  const { fitPicture, followVoice, melodyNear, inkColor, kind, ready, drawPicture, voiceAt, scoreText, showTuning, showLine } = Picture;
  const NOTHING = () => ({
    asked: null, context: null, buffer: null, source: null, song: null, playing: false, startedAt: 0, offset: 0, seconds: 0, trace: [],
    goal: null, shownLine: "", moved: 0, whole: null, frame: 0, screen: null });
  const replay = NOTHING();

  box.classList.add("stage");
  box.innerHTML = Picture.markup("r", {
    under: `<span class="dim"><span id="r-take"></span><span class="between"> · </span><span id="r-clock"></span></span>`,
    strip: `<canvas id="r-whole" title="Click to jump"></canvas>`,
    buttons: `
    <button type="button" id="r-stop" class="under leave"></button>`,
    after: `
  <label id="r-sits" class="dim" hidden><input type="checkbox" id="r-moved"><span id="r-sits-text"></span></label>` });
  $("r-stop").textContent = leaving || "";
  $("r-stop").hidden = !leaving;

  /** Take `number` of the song `title`; without them, the one there is (`zong replay`). */
  async function start(title, number) {
    stop();
    const context = replay.context = new AudioContext();  // made in the tap itself, or a phone keeps it silent
    const left = () => replay.context !== context;
    replay.asked = [title, number];
    $("r-song").textContent = title || "";
    $("r-take").textContent = number ? `Take ${number}` : "";
    $("r-sits").hidden = true;
    $("r-whole").getContext("2d").clearRect(0, 0, $("r-whole").width, $("r-whole").height);
    Picture.put(box, "r", "loading");
    const query = title ? `?title=${encodeURIComponent(title)}&take=${number}` : "";
    let song, buffer;
    try {
      song = await mac.json(`replay/take${query}`);  // then the take itself, which the Mac has ready
      buffer = await context.decodeAudioData(await mac.sound(`replay/audio${query}`));
    } catch (error) {
      if (left()) return;
      stop();
      replay.asked = [title, number];
      return Picture.put(box, "r", "failed", mac.why(error, "Couldn't load the take"));
    }
    if (left()) return;
    const { hop, pitch } = song.sung, trace = [];
    pitch.forEach((sung, i) => { if (sung !== null) trace.push({ t: i * hop, pitch: sung, off: null, sure: true }); });
    Object.assign(replay, { song, buffer, trace, seconds: buffer.duration, screen: awake() });
    $("r-song").textContent = song.title;
    $("r-take").textContent = song.take.replace("recorded ", "").replace(/\d{4}-\d\d-\d\d \d\d:\d\d/, dated);
    $("r-moved").checked = false;
    $("r-sits").hidden = !song.sits;
    if (song.sits) {
      const cents = Math.round(Math.abs(song.lean) * 100), side = song.lean < 0 ? "lower" : "higher";
      $("r-sits-text").textContent = `Shift the melody to your voice (${cents}¢ ${side})`;
    }
    // The picture starts on what you sang (the melody is drawn in the octave nearest it).
    fitPicture(replay, trace.length ? trace.map((point) => point.pitch)
      : song.notes ? song.notes.map((note) => note[2]) : song.contour.pitch.filter((p) => p !== null), 0);
    Picture.put(box, "r", "ready");
    judge();
    replay.frame = requestAnimationFrame(draw);
  }

  function stop() {
    cancelAnimationFrame(replay.frame);
    pause();
    replay.context?.close().catch(() => {});
    replay.screen?.release();
    Object.assign(replay, NOTHING());
  }

  // How far each moment you sang is from the melody (moved to where your voice sits, if asked), in the octave of it
  // nearest; and how much of the whole take was on its note.
  function judge() {
    for (const point of replay.trace) {
      const melody = melodyNear(replay.song, point.t);
      point.off = melody === null ? null : ((point.pitch - melody - replay.moved + 6) % 12 + 12) % 12 - 6;
    }
    const judged = replay.trace.filter((point) => point.off !== null);
    $("r-score").textContent = judged.length < 100 ? "Not enough singing to compare with the melody."
                                                   : scoreText(judged);
    replay.whole = null;
  }

  // Where in the take you are: what your ears hear now.
  function position() {
    if (!replay.playing) return replay.offset;
    const out = replay.context.outputLatency || replay.context.baseLatency || 0;
    return Math.min(replay.seconds, Math.max(0, replay.context.currentTime - replay.startedAt - out) + replay.offset);
  }

  async function play(offset) {
    const context = replay.context;
    pause();
    await context.resume();
    if (replay.context !== context || replay.playing) return;
    offset = Math.max(0, Math.min(replay.seconds - 0.1, offset));
    const when = context.currentTime + 0.05;
    replay.source = context.createBufferSource();
    replay.source.buffer = replay.buffer;
    replay.source.connect(context.destination);
    replay.source.start(when, offset);
    Object.assign(replay, { playing: true, startedAt: when, offset });
    $("r-play").textContent = "Pause";
  }

  function pause() {
    if (!replay.playing) return;
    $("r-play").textContent = "Play";
    const at = position();
    try { replay.source.stop(); } catch (_) { /* not started */ }
    Object.assign(replay, { playing: false, offset: at, source: null });
  }

  // To another moment of the take: playing on from there, or waiting there.
  function goTo(seconds) {
    seconds = Math.max(0, Math.min(replay.seconds - 0.1, seconds));
    if (replay.playing) play(seconds); else replay.offset = seconds;
  }

  function draw() {
    if (!replay.buffer) return;
    replay.frame = requestAnimationFrame(draw);
    const now = position();
    if (replay.playing && now >= replay.seconds - 0.05) pause();
    if (replay.playing) followVoice(replay, now);
    drawPicture($("r-roll"), replay, now);
    drawWhole(now);
    showTuning("r", voiceAt(replay, now, 0.3));
    showLine("r", replay, now);
    $("r-clock").textContent = `${clock(now)} / ${clock(replay.seconds)}`;
  }

  // Under the picture, the whole take in a strip: each moment you sang in the colour it's drawn in above (the middle
  // one of what was sung then), and where you are in it. Clicked or dragged, it goes there.
  function drawWhole(now) {
    const canvas = $("r-whole"), { ink, width, height, resized } = ready(canvas);
    if (!replay.whole || resized) {
      const strip = replay.whole = document.createElement("canvas");
      strip.width = canvas.width;
      strip.height = canvas.height;
      const paint = strip.getContext("2d"), columns = strip.width;
      for (let column = 0, at = 0; column < columns; column++) {
        const until = (column + 1) * replay.seconds / columns, offs = [];
        let unjudged = 0;
        for (; at < replay.trace.length && replay.trace[at].t < until; at++) {
          if (replay.trace[at].off === null) unjudged++; else offs.push(Math.abs(replay.trace[at].off));
        }
        if (!offs.length && !unjudged) continue;
        offs.sort((a, b) => a - b);
        paint.globalAlpha = offs.length ? 0.85 : 0.25;
        paint.fillStyle = inkColor(offs.length ? kind({ off: offs[offs.length >> 1] }) : "--dim");
        paint.fillRect(column, 0, 1, strip.height);
      }
    }
    ink.clearRect(0, 0, width, height);
    ink.drawImage(replay.whole, 0, 0, width, height);
    ink.fillStyle = inkColor("--fg");
    ink.fillRect(Math.max(0, Math.min(width - 2, now / replay.seconds * width - 1)), 0, 2, height);
  }

  $("r-play").addEventListener("click", () => {
    if (box.dataset.state === "failed") start(...replay.asked);
    else if (replay.playing) pause();
    else play(replay.offset >= replay.seconds - 0.2 ? 0 : replay.offset);
  });
  $("r-start").addEventListener("click", () => goTo(0));
  $("r-back").addEventListener("click", () => goTo(position() - 10));
  $("r-forward").addEventListener("click", () => goTo(position() + 10));
  $("r-stop").addEventListener("click", () => leave());
  $("r-moved").addEventListener("change", (event) => {
    replay.moved = event.target.checked ? replay.song.lean : 0;
    judge();
  });
  document.addEventListener("keydown", (event) => {  // Space plays and pauses, ← and → go 5 s back and on
    if (!replay.buffer || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === " " && !["BUTTON", "INPUT", "SELECT"].includes(event.target.tagName)) {
      event.preventDefault();
      $("r-play").click();
    } else if (event.key === "ArrowLeft") goTo(position() - 5);
    else if (event.key === "ArrowRight") goTo(position() + 5);
  });
  Picture.pannable($("r-roll"), replay);
  {
    const whole = $("r-whole");
    let seeking = null;  // while the strip is dragged: whether the take was playing, to go on from where it's let go
    const seek = (event) => {
      const box = whole.getBoundingClientRect();
      goTo((event.clientX - box.left) / box.width * replay.seconds);
    };
    whole.addEventListener("pointerdown", (event) => {
      if (!replay.buffer) return;
      seeking = { playing: replay.playing };
      pause();
      whole.setPointerCapture(event.pointerId);
      seek(event);
    });
    whole.addEventListener("pointermove", (event) => { if (seeking) seek(event); });
    for (const end of ["pointerup", "pointercancel"]) {
      whole.addEventListener(end, () => {
        if (seeking && seeking.playing) play(replay.offset);
        seeking = null;
      });
    }
  }
  return { start, stop };
}
