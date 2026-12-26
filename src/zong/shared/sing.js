// Singing along: the song's original plays here (in your headphones), its singer's melody scrolls by, and the
// microphone goes to Zong as fast as it answers, with the pitches it read: drawn over the melody, at the time in the song
// they were sung. The recording and the microphone share the page's audio clock.
"use strict";

/** Drawn in `box`. `leave`: what "Another song" does. With `recorder`, you can record yourself while you sing: it's told when
 * it `began()`, how loud it `heard(seconds, db)` you, and that it `ended()`, or `failed(why)`. `microphone()`: the one to record with, by its name,
 * if it isn't the one listened to: the Mac then does, and says itself how loud it is. */
function Singing(box, mac, mic, leave, leaving, recorder) {
  const $ = (id) => document.getElementById(id);
  const { fitPicture, followVoice, melodyNear, drawPicture, voiceAt, scoreText, showTuning, showLine } = Picture;
  const NOTHING = () => ({
    title: null, context: null, stream: null, another: null, session: false, pieces: [], anchors: [], sent: 0, song: null, buffers: {},
    gains: {}, sources: [], playing: false, startedAt: 0, offset: 0, seconds: 0, trace: [], screen: null, frame: 0, shownLine: -2,
    scoredAt: 0, goal: null, recording: false, elsewhere: false, answered: 0, loud: { energy: 0, count: 0, all: 0 } });  // a view of the picture (see picture.js)
  const singing = NOTHING();
  let shift = keptNumber("zong-sync", 0);
  let turn = {};  // whose song it is: another's, once it's left

  box.classList.add("stage");
  box.innerHTML = Picture.markup("s", {
    under: `<span id="s-clock" class="dim"></span>`,
    beside: recorder ? `<button type="button" id="s-record" class="main">Record</button>` : "",
    buttons: `${recorder ? `<div id="s-take" class="row" role="status"></div>` : ""}
    <button type="button" id="s-stop" class="under leave">${leaving}</button>
    <button type="button" id="s-more" class="under more phone-only" aria-expanded="false" aria-controls="s-sound">Sound</button>`,
    after: `
  <div id="s-sound" class="sound">
    <div class="sliders">
      <label for="s-band" class="dim">Band</label><input type="range" id="s-band" min="0" max="1" step="0.05">
      <label for="s-voice" class="dim">Singer</label><input type="range" id="s-voice" min="0" max="1" step="0.05">
    </div>
    <div class="row" id="s-under"><span id="s-mic"></span>${recorder ? `<span id="s-take-mic"></span>` : ""}
      <div id="s-sync" class="dim"><span>Shift your notes</span>
        <button type="button" id="s-earlier">Earlier</button><span id="s-shift"></span><button type="button" id="s-later">Later</button>
      </div></div>
  </div>
  <p class="dim" id="s-wait"></p>` });

  // Zong is told of starts and stops one after the other, so that leaving a song never stops the next one.
  let last = Promise.resolve();
  const inTurn = (path, asked) => (last = last.catch(() => {}).then(() => mac.post(path, asked)));

  async function start(title) {
    stop();
    showPlaying();
    const mine = turn = {}, left = () => mine !== turn;
    singing.title = title;
    $("s-song").textContent = title;
    $("s-wait").textContent = "";
    Picture.put(box, "s", "loading");
    const asked = `title=${encodeURIComponent(title)}`;
    const coming = Promise.all([mac.json(`sing/song?${asked}`), mac.sound(`sing/audio?${asked}&part=band`),
                                mac.sound(`sing/audio?${asked}&part=voice`)]);
    coming.catch(() => {});  // said below, once the microphone has answered
    let stream;
    try { stream = await mic.open(); } catch (error) {
      if (!left()) Picture.put(box, "s", "failed", mac.whyNoMicrophone(error, "try again."));
      return;
    }
    if (left()) return mic.release(stream);
    const context = new AudioContext();
    Object.assign(singing, { stream, context, session: true });
    try {
      const session = inTurn("sing/start", { song: title, rate: context.sampleRate });
      session.catch(() => {});
      await context.resume();
      const [song, ...parts] = await coming;
      const [band, voice] = await Promise.all(parts.map((part) => context.decodeAudioData(part)));
      await session;
      if (left()) return;
      singing.another = await tap(context, stream, (samples, time) => {
        singing.pieces.push({ samples, time });
        if (singing.recording && !singing.elsewhere) measure(samples);
      });
      if (left()) return;
      Object.assign(singing, { song, buffers: { band, voice }, seconds: Math.min(band.duration, voice.duration) });
    } catch (error) {
      if (left()) return;
      stop();
      singing.title = title;
      return Picture.put(box, "s", "failed", mac.why(error, "Couldn't load the song"));
    }
    for (const part of ["band", "voice"]) {
      singing.gains[part] = context.createGain();
      singing.gains[part].connect(context.destination);
      singing.gains[part].gain.value = $(`s-${part}`).value;
    }
    singing.screen = awake();
    // The picture starts on the melody in the octave your voice usually sits in.
    const { song } = singing;
    fitPicture(singing, song.notes ? song.notes.map((note) => note[2]) : song.contour.pitch.filter((p) => p !== null), 12 * song.octaves);
    $("s-song").textContent = song.title;
    Picture.put(box, "s", "ready");
    send(context);
    singing.frame = requestAnimationFrame(draw);
  }

  function stop() {
    turn = {};
    const cut = singing.recording;  // the Mac keeps what it was sent
    cancelAnimationFrame(singing.frame);
    if (singing.stream) mic.release(singing.stream);
    singing.context?.close().catch(() => {});
    singing.screen?.release();
    if (singing.session) inTurn("sing/stop").catch(() => {});
    Object.assign(singing, NOTHING());
    if (cut) ended();
  }

  /** Sings it from the top, keeping it as a take. */
  async function record() {
    const { context } = singing, microphone = recorder.microphone(), button = $("s-record");
    pause();
    button.disabled = true;
    try { await inTurn("sing/record", { microphone }); } catch (error) {
      if (singing.context === context) recorder.failed(mac.why(error, "Couldn't record"));
      return;
    } finally { button.disabled = false; }
    if (singing.context !== context) return;
    Object.assign(singing, { recording: true, elsewhere: Boolean(microphone), loud: NOTHING().loud });
    box.classList.add("recording");
    recorder.began();
    playFrom(0);
  }

  /** Ends the take, once the Mac has all of it. */
  async function finish() {
    if (!singing.recording) return;
    const { context } = singing;
    singing.recording = false;
    pause();
    rewind();
    ended();
    const all = singing.sent + singing.pieces.reduce((n, piece) => n + piece.samples.length, 0) - 0.05 * context.sampleRate;
    for (let waited = 0; singing.context === context && singing.answered < all && waited < 200; waited++) await sleep(10);
    if (singing.context === context) inTurn("sing/recorded").catch((error) => recorder.failed(mac.why(error, "Couldn't keep the take")));
  }

  function rewind() {
    pause();
    singing.offset = 0;
    showPlaying();
  }

  function showPlaying() {
    $("s-play").textContent = singing.playing ? "Pause" : "Play";
    box.classList.toggle("begun", singing.playing || singing.offset > 0);
  }

  function ended() {
    box.classList.remove("recording");
    recorder.ended();
  }

  function measure(samples) {
    const { loud, context } = singing;
    for (const x of samples) loud.energy += x * x;
    loud.count += samples.length;
    loud.all += samples.length;
    if (loud.count < context.sampleRate / 20) return;
    recorder.heard(loud.all / context.sampleRate, 10 * Math.log10(loud.energy / loud.count + 1e-12));
    loud.energy = loud.count = 0;
  }

  /** Goes on with the microphone just picked, the song still playing. */
  async function relisten() {
    const { context } = singing;
    if (!singing.another) return;
    let found;
    try { found = await mic.open(); } catch (_) { return; }  // the one listened to stays
    if (singing.context !== context) return mic.release(found);
    singing.another(found);
    mic.release(singing.stream);
    singing.stream = found;
  }

  // How long the recording takes to reach your ears, and your voice to reach the page, as the browser tells it; and
  // what you've added to it (headphones, Bluetooth ones most of all, are later than the browser knows).
  function delay() {
    const { context, stream } = singing, settings = stream.getAudioTracks()[0].getSettings?.() || {};
    const out = context.outputLatency || context.baseLatency || 0;
    return { out, total: out + (settings.latency || 0) + shift / 1000 };
  }

  // Where in the song you are: what your ears hear now.
  function position() {
    if (!singing.playing) return singing.offset;
    return Math.min(singing.seconds, Math.max(0, singing.context.currentTime - singing.startedAt - delay().out) + singing.offset);
  }

  function playFrom(offset) {
    const { context } = singing;
    pause();
    offset = Math.max(0, Math.min(singing.seconds - 0.1, offset));
    singing.trace = singing.trace.filter((point) => point.t < offset);  // sung again from there
    const when = context.currentTime + 0.1;
    singing.sources = ["band", "voice"].map((part) => {
      const source = context.createBufferSource();
      source.buffer = singing.buffers[part];
      source.connect(singing.gains[part]);
      source.start(when, offset);
      return source;
    });
    const [playing] = singing.sources;
    playing.onended = () => { if (singing.sources[0] === playing) { if (singing.recording) finish(); else rewind(); } };  // sung to the end
    Object.assign(singing, { playing: true, startedAt: when, offset });
    showPlaying();
  }

  function pause() {
    if (!singing.playing) return;
    const at = position();
    for (const source of singing.sources) { try { source.stop(); } catch (_) { /* not started */ } }
    Object.assign(singing, { playing: false, offset: at, sources: [] });
    showPlaying();
  }

  // A pitch read by the Mac, `seconds` after the first sample sent: drawn at the time in the song it was sung at, at
  // the pitch it was sung at. How far off it is, is from the melody in the octave nearest it: the melody is drawn in
  // every octave, so a note is seen where it is, and a fifth off is a fifth off whichever octave you sing in.
  function sung(seconds, pitch, sure) {
    if (pitch === null || !singing.playing) return;
    const sample = seconds * singing.context.sampleRate;
    let anchor = singing.anchors[0];
    for (const candidate of singing.anchors) { if (candidate.at <= sample) anchor = candidate; else break; }
    const heard = anchor.time + (sample - anchor.at) / singing.context.sampleRate;
    const t = heard - singing.startedAt - delay().total + singing.offset;
    if (heard < singing.startedAt || t < singing.offset) return;  // sung before the recording (re)started
    const melody = melodyNear(singing.song, t), off = melody === null ? null : ((pitch - melody + 6) % 12 + 12) % 12 - 6;
    const point = { t, pitch, off, sure: sure >= singing.song.sure };
    singing.trace.push(point);
    if (point.sure) followVoice(singing);
  }

  // Sends what's been heard since the last piece, as soon as the Mac has answered for the one before.
  async function send(context) {
    while (singing.context === context) {
      // No more than 5 s at once: a window out of sight only gets to send now and then.
      let room = 5 * context.sampleRate;
      const pieces = singing.pieces.filter((piece) => (room -= piece.samples.length) > 0), count = pieces.reduce((n, piece) => n + piece.samples.length, 0);
      if (count < 0.05 * context.sampleRate) { await sleep(10); continue; }
      singing.pieces = singing.pieces.slice(pieces.length);
      const pcm = new Int16Array(count);
      let at = 0;
      for (const piece of pieces) {
        singing.anchors.push({ at: singing.sent + at, time: piece.time });
        for (const x of piece.samples) pcm[at++] = Math.max(-32768, Math.min(32767, Math.round(x * 32768)));
      }
      singing.sent += count;
      singing.anchors = singing.anchors.slice(-2000);
      let answer = null, status = 0;
      try {
        const response = await mac.ask("sing/audio", { method: "POST", body: pcm.buffer, headers: { "Content-Type": "application/octet-stream" } });
        status = response.status;
        answer = await response.json().catch(() => null);
      } catch (_) { /* the Mac is out of reach */ }
      if (singing.context !== context) return;
      singing.answered = singing.sent;
      if (status === 200 && answer) {
        $("s-wait").textContent = "";
        for (const [seconds, pitch, sure] of answer.read) sung(seconds, pitch, sure);
      } else if (status === 409) {
        const { title } = singing;
        stop();
        singing.title = title;
        return Picture.put(box, "s", "failed", "Stopped while the page was in the background.");
      } else {
        $("s-wait").textContent = mac.goneMeanwhile;
        await sleep(1000);
      }
    }
  }

  function draw() {
    if (!singing.song) return;
    singing.frame = requestAnimationFrame(draw);
    const now = position();
    if (singing.playing && !singing.recording && now >= singing.seconds - 0.05) pause();
    drawPicture($("s-roll"), singing, now);
    showTuning("s", voiceAt(singing, now, 0.6));
    showLine("s", singing, now);
    $("s-clock").textContent = `${clock(now)} / ${clock(singing.seconds)}`;
    if (performance.now() - singing.scoredAt > 500) {
      singing.scoredAt = performance.now();
      const judged = singing.trace.filter((point) => point.sure && point.off !== null);
      $("s-score").textContent = judged.length < 100 ? "" : scoreText(judged);
    }
  }

  function showShift() { $("s-shift").textContent = shift ? `${Math.abs(shift)} ms ${shift > 0 ? "earlier" : "later"}` : "0 ms"; }

  $("s-play").addEventListener("click", () => {
    if (box.dataset.state === "failed") start(singing.title);
    else if (singing.playing) pause();
    else playFrom(singing.offset >= singing.seconds - 0.2 ? 0 : singing.offset);
  });
  $("s-start").addEventListener("click", () => { rewind(); singing.trace = []; });  // as if it hadn't been played
  $("s-back").addEventListener("click", () => playFrom(position() - 10));
  $("s-forward").addEventListener("click", () => playFrom(position() + 10));
  $("s-record")?.addEventListener("click", record);
  $("s-stop").addEventListener("click", leave);
  $("s-more").addEventListener("click", () => {
    $("s-more").setAttribute("aria-expanded", String($("s-sound").classList.toggle("open")));
  });
  for (const [part, usual] of [["band", 0.8], ["voice", 0.5]]) {
    const slider = $(`s-${part}`), fill = () => slider.style.setProperty("--at", (slider.value - slider.min) / (slider.max - slider.min));
    slider.value = keptNumber(`zong-${part}`, usual);
    fill();
    slider.addEventListener("input", () => {
      fill();
      if (singing.gains[part]) singing.gains[part].gain.value = slider.value;
      keep(`zong-${part}`, slider.value);
    });
  }
  Picture.pannable($("s-roll"), singing);
  // Drawn late: they're moved earlier, by taking the recording to reach your ears later still.
  for (const [id, by] of [["s-earlier", 20], ["s-later", -20]]) {
    $(id).addEventListener("click", () => {
      shift = Math.max(-200, Math.min(600, shift + by));
      keep("zong-sync", shift);
      showShift();
    });
  }
  showShift();
  return { start, stop, finish, relisten, title: () => singing.title };
}
