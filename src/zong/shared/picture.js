// The picture of a song as it plays: its melody going by, with what you sang over it, and its words underneath.
"use strict";

const Picture = (() => {
  const $ = (id) => document.getElementById(id);
  const SPAN = 6, NOW_AT = 0.3;  // seconds of the song across the picture, and where "now" is in it
  const NOTE_REACH = 0.1;  // …or against a tab's note that starts or ends this close
  const TARGET_REACH = 0.25;  // a note of yours is set against the melody's nearest, this close in time
  const NOTES = ["A", "A♯", "B", "C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯"];

  // The picture, for singing along (sing.js) and for replaying a take (replay.js) alike. Each is a `view`: its song (the melody's notes or
  // contour, its lines), what was sung (trace: {t, pitch, off, sure}, in time order), and the notes the picture shows
  // (low, high, and the goal it's sliding to).

  // The picture starts around the middle of `pitches`, moved `up` semitones: as tall as most of them (all but the
  // lowest and highest tenths) and 4 semitones either side, but no more than 20 semitones, so that no more than two
  // of the melody's octaves show at once. It follows your voice from there.
  function fitPicture(view, pitches, up) {
    pitches = [...pitches].sort((a, b) => a - b);
    const part = (share) => (pitches.length ? pitches[Math.floor((pitches.length - 1) * share)] : 0);
    const span = Math.max(14, Math.min(20, Math.ceil(part(0.9) - part(0.1)) + 8));
    view.low = Math.round(part(0.5) + up - span / 2);
    view.high = view.low + span;
    view.goal = null;
  }

  // The first moment sung at `seconds` or after, among those of a trace.
  function firstFrom(trace, seconds) {
    let low = 0, high = trace.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (trace[middle].t < seconds) low = middle + 1; else high = middle;
    }
    return low;
  }

  // The picture follows your voice: when the notes just sung are all within EDGE semitones of its top or bottom, or
  // past it, it slides until they're that far inside (drawPicture() does the sliding). A single stray note doesn't
  // move it. Singing along, that's asked as each moment sung comes from the Mac, of the latest ones. Replaying a take,
  // they're all there from the start: it's asked as the take plays, of those sung just before `now`.
  const EDGE = 3, FOLLOWED = 8;
  function followVoice(view, now) {
    const end = now === undefined ? view.trace.length : firstFrom(view.trace, now + 0.001);
    const latest = view.trace.slice(Math.max(0, end - 3 * FOLLOWED), end).filter((point) => point.sure).slice(-FOLLOWED);
    if (latest.length < FOLLOWED || latest[FOLLOWED - 1].t - latest[0].t > 0.5) return;
    if (now !== undefined && now - latest[FOLLOWED - 1].t > 0.5) return;
    const span = view.high - view.low, low = view.goal === null ? view.low : view.goal;
    const lowest = Math.min(...latest.map((point) => point.pitch)), highest = Math.max(...latest.map((point) => point.pitch));
    if (lowest > low + span - EDGE) view.goal = highest + EDGE - span;
    else if (highest < low + EDGE) view.goal = lowest - EDGE;
  }

  // The picture moved up or down by `pixels`: dragged, or scrolled with a wheel or trackpad.
  function panPicture(view, canvas, pixels, from) {
    const span = view.high - view.low;
    const low = (from === undefined ? view.low : from) + pixels * span / canvas.clientHeight;
    view.low = Math.max(-60, Math.min(48 - span, low));  // from A−1 to A8
    view.high = view.low + span;
    view.goal = null;
  }

  // A view's picture can be dragged up and down, or scrolled over.
  function pannable(canvas, view) {
    let held = null;  // where the drag started, and where the picture was then
    canvas.addEventListener("pointerdown", (event) => {
      if (!view.song) return;
      held = { y: event.clientY, low: view.low };
      canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", (event) => { if (held) panPicture(view, canvas, event.clientY - held.y, held.low); });
    for (const end of ["pointerup", "pointercancel"]) canvas.addEventListener(end, () => { held = null; });
    canvas.addEventListener("wheel", (event) => {
      const page = canvas.closest(".view");
      if (!view.song || page && page.scrollHeight > page.clientHeight + 1) return;  // it's the page that scrolls, when it's longer than the window
      event.preventDefault();
      panPicture(view, canvas, -Math.max(-40, Math.min(40, event.deltaY * 0.3)));  // a wheel's notch: 2 or 3 semitones
    }, { passive: false });
  }

  // What a song's melody sings nearest a time, as sung; null if nothing within reach.
  function melodyNear(song, t) {
    if (song.notes) {  // the melody as a tab writes it: the note written then, or just before or after
      let nearest = null, gap = NOTE_REACH;
      for (const [start, end, pitch] of song.notes) {
        const away = Math.max(start - t, t - end, 0);
        if (away < gap) { nearest = pitch; gap = away; }
        if (start > t + NOTE_REACH) break;
      }
      return nearest;
    }
    const { hop, pitch } = song.contour, at = Math.round(t / hop), reach = Math.round(TARGET_REACH / hop);
    for (let d = 0; d <= reach; d++) {
      for (const i of [at - d, at + d]) {
        if (pitch[i] !== null && pitch[i] !== undefined) return pitch[i];
      }
    }
    return null;
  }

  // The melody is drawn in every octave, each in a colour of its own: the plainest where its singer sings it (replaying a
  // take: in the octave nearest your voice), then violet and purple going up, teal going down (and round again, four
  // octaves on). So when the melody leaps an octave, the colours change rows, in whichever octave you follow it; all
  // one colour, the picture would look the same. They keep clear of the green, yellow and red of what you sing. That
  // octave is the strongest, and its blocks outlined; the others are washed out. `over`: lighter, for the thin line
  // drawn over a tab's notes.
  const OCTAVE_HUES = [215, 258, 300, 172];  // the first is only seen four octaves away
  const octaveColor = (octave, over) => (!octave ? inkColor(over ? "--fg" : "--dim") : `hsl(${OCTAVE_HUES[((octave % 4) + 4) % 4]}, 50%, ${over ? 72 : 62}%)`);
  // What a moment sung is drawn in: green on the melody's note, yellow a semitone off, red further.
  const kind = (point) => (point.off === null ? "--fg" : Math.abs(point.off) < 0.5 ? "--ok"
    : Math.abs(point.off) < 1.5 ? "--near" : "--far");
  const inkColor = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  // A block of the picture, its corners rounded where the browser can.
  function block(ink, left, top, width, height, radius) {
    if (!ink.roundRect) { ink.fillRect(left, top, width, height); return; }
    ink.beginPath();
    ink.roundRect(left, top, width, height, Math.max(0, Math.min(radius, width / 2, height / 2)));
    ink.fill();
  }

  // A canvas ready to draw on, at the screen's own resolution: its ink, width and height, and whether its size changed.
  function ready(canvas) {
    const scale = window.devicePixelRatio || 1, width = canvas.clientWidth, height = canvas.clientHeight;
    const resized = canvas.width !== Math.round(width * scale) || canvas.height !== Math.round(height * scale);
    if (resized) {
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
    }
    const ink = canvas.getContext("2d");
    ink.setTransform(scale, 0, 0, scale, 0, 0);
    return { ink, width, height, resized };
  }

  // A view's picture, `now` seconds into what plays.
  function drawPicture(canvas, view, now) {
    const { ink, width, height } = ready(canvas);
    ink.clearRect(0, 0, width, height);
    if (view.goal !== null) {  // sliding to where your voice is
      const span = view.high - view.low, left = view.goal - view.low;
      view.low = Math.abs(left) < 0.05 ? view.goal : view.low + left * 0.12;
      view.high = view.low + span;
      if (view.low === view.goal) view.goal = null;
    }
    const { low, high, song, trace } = view, moved = view.moved || 0;  // replaying: the melody moved to your voice
    const x = (t) => (NOW_AT + (t - now) / SPAN) * width, step = height / (high - low);
    const y = (pitch) => height - (pitch - low) * step;
    // Each note is a row, those of the notes with a sharp shaded as a piano's black keys are.
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    ink.font = "11px -apple-system, sans-serif";
    ink.textBaseline = "middle";
    const names = [];  // written over the rest
    let named = Infinity;  // where the last name was written: they're kept apart
    for (let note = Math.ceil(low - 0.5); note < high + 0.5; note++) {  // the picture may sit between two notes
      const name = NOTES[((note % 12) + 12) % 12];
      if (name.length > 1) {  // darker than the others, on a light page or a dark one
        ink.globalAlpha = dark ? 0.28 : 0.035;
        ink.fillStyle = "#000";
        ink.fillRect(0, y(note + 0.5), width, step);
      }
      if ((name.length === 1 || step >= 13) && named - y(note) >= 12) {
        named = y(note);
        names.push([`${name}${Math.floor((note + 69) / 12) - 1}`, y(note)]);
      }
    }
    // The melody: each stretch sung without a break, as a band half a semitone thick, in every octave in the picture,
    // each octave in its colour (octaveColor()). One octave stands out; the others are fainter.
    // With a tab, its notes are the melody: each a block filling its row for as long as it's written. What the
    // singer sings is then a thin faint line over them, to see how they go about the notes.
    const from = now - NOW_AT * SPAN, to = now + (1 - NOW_AT) * SPAN;
    for (const [start, end, written] of song.notes || []) {
      if (end < from || start > to) continue;
      for (let octave = -5; octave <= 5; octave++) {
        const at = written + moved + 12 * octave;
        if (at < low - 1 || at > high + 1) continue;
        // The strongest octave is outlined, the others washed out: neither is solid, as your notes are.
        const left = x(start), wide = Math.max(x(end) - x(start) - 1, 2);
        ink.globalAlpha = octave ? 0.3 : 0.45;
        ink.fillStyle = ink.strokeStyle = octaveColor(octave);
        block(ink, left, y(at + 0.5) + 1, wide, step - 2, 4);
        if (!octave && ink.roundRect) {
          ink.globalAlpha = 0.95;
          ink.lineWidth = 1.5;
          ink.beginPath();
          ink.roundRect(left + 0.75, y(at + 0.5) + 1.75, Math.max(wide - 1.5, 1), step - 3.5, 3.5);
          ink.stroke();
        }
      }
    }
    const { hop, pitch } = song.contour;
    const first = Math.max(0, Math.floor(from / hop) - 1), last = Math.min(pitch.length - 1, Math.ceil(to / hop) + 1);
    ink.lineWidth = song.notes ? 1.5 : Math.max(5, step * 0.5);
    ink.lineCap = ink.lineJoin = "round";
    for (let octave = -5; octave <= 5; octave++) {
      ink.globalAlpha = song.notes ? (octave ? 0.3 : 0.7) : octave ? 0.3 : 0.6;
      ink.strokeStyle = octaveColor(octave, Boolean(song.notes));
      let drawing = false;
      ink.beginPath();
      for (let i = first; i <= last; i++) {
        const at = pitch[i] === null ? null : pitch[i] + moved + 12 * octave;
        if (at === null || at < low - 1 || at > high + 1) { drawing = false; continue; }
        const px = x(i * hop), py = y(at);
        if (drawing && Math.abs(pitch[i] - pitch[i - 1]) < 1.5) ink.lineTo(px, py);
        else { ink.moveTo(px, py); ink.lineTo(px + 0.01, py); }
        drawing = true;
      }
      ink.stroke();
    }
    // What was sung: each note you were on is a block filling its row for as long as you were on it, green on the
    // melody's note, yellow a semitone off, red further (fainter where the tracker is less sure it's your voice), and
    // through the blocks a thin line, your pitch itself: in the middle of a block, the note is in tune. Replaying a
    // take, what's still to come is there too, faintly.
    const begin = firstFrom(trace, from - 1), end = firstFrom(trace, to + 1);
    const joined = (a, b) => a && b && Math.abs(a.t - b.t) < 0.06;
    for (let i = begin; i < end;) {
      const start = trace[i], note = Math.round(start.pitch), ahead = start.t > now;
      let until = i;
      while (until + 1 < end && joined(trace[until], trace[until + 1]) && Math.round(trace[until + 1].pitch) === note
             && trace[until + 1].sure === start.sure && (trace[until + 1].t > now) === ahead
             && kind(trace[until + 1]) === kind(start)) until++;
      const left = x(start.t) - 0.5, right = x(trace[until].t) + 0.5;
      ink.globalAlpha = ahead ? 0.28 : start.sure ? 0.75 : 0.25;
      ink.fillStyle = inkColor(kind(start));
      block(ink, left, y(note + 0.5) + step * 0.2, Math.max(right - left, 1.5), step * 0.6, 3);  // the melody's shows around it
      i = until + 1;
    }
    ink.lineWidth = 1.2;
    ink.strokeStyle = inkColor("--fg");
    for (const ahead of [false, true]) {
      ink.globalAlpha = ahead ? 0.35 : 0.95;
      ink.beginPath();
      for (let i = begin; i < end; i++) {
        const point = trace[i], before = trace[i - 1];
        if ((point.t > now) !== ahead) continue;
        if (i > begin && joined(before, point) && Math.abs(point.pitch - before.pitch) < 2 && (before.t > now) === ahead) {
          ink.lineTo(x(point.t), y(point.pitch));
        } else { ink.moveTo(x(point.t) - 0.6, y(point.pitch)); ink.lineTo(x(point.t), y(point.pitch)); }
      }
      ink.stroke();
    }
    for (const [name, at] of names) {
      ink.globalAlpha = 0.8;
      ink.fillStyle = inkColor("--bg");
      block(ink, 1, at - 6.5, ink.measureText(name).width + 6, 13, 3);
      ink.globalAlpha = 1;
      ink.fillStyle = inkColor("--dim");
      ink.fillText(name, 4, at);
    }
    ink.globalAlpha = 1;
    ink.fillStyle = inkColor("--hot");
    ink.fillRect(NOW_AT * width, 0, 2.5, height);
  }

  // The note you're on at `now`: the middle of the latest moments surely sung, no more than `within` seconds ago.
  function voiceAt(view, now, within) {
    const end = firstFrom(view.trace, now + 0.001);
    const latest = view.trace.slice(Math.max(0, end - 3 * TUNED_OVER), end).filter(
      (point) => point.sure && now - point.t < within).slice(-TUNED_OVER);
    return latest.length < 3 ? null : latest.map((point) => point.pitch).sort((a, b) => a - b)[latest.length >> 1];
  }

  // How much of what was sung (the moments set against the melody) was on its note.
  function scoreText(judged) {
    const share = (within) => Math.round(100 * judged.filter((point) => Math.abs(point.off) < within).length / judged.length);
    return `${share(0.5)}% on the note, ${share(1.5)}% within a semitone`;
  }

  // Under the picture (of Sing: "s", or Replay: "r"): the note you're on, and how far from its middle you are, on a
  // line from half a semitone under to half a semitone over. Green within TUNED cents, yellow within twice that, red
  // further.
  const TUNED = 15, TUNED_OVER = 8;
  function showTuning(page, voice) {
    const needle = $(`${page}-needle`);
    needle.hidden = voice === null;
    if (voice === null) {
      $(`${page}-note`).textContent = $(`${page}-cents`).textContent = "";
      return;
    }
    const note = Math.round(voice), cents = Math.round(100 * (voice - note));
    $(`${page}-note`).textContent = `${NOTES[((note % 12) + 12) % 12]}${Math.floor((note + 69) / 12) - 1}`;
    $(`${page}-cents`).textContent = `${cents > 0 ? "+" : cents < 0 ? "−" : ""}${Math.abs(cents)}¢`;
    needle.style.left = `${50 + cents}%`;
    needle.style.background = Math.abs(cents) <= TUNED ? "var(--ok)" : Math.abs(cents) <= 2 * TUNED ? "var(--near)" : "var(--far)";
  }

  // The line being sung, the words sung so far set apart from those to come; under it, the next one. A word a tab
  // writes over several notes comes syllable by syllable: its fourth entry is [[letters sung so far, since when]…].
  function showLine(page, view, now) {
    const lines = view.song.lines;
    let current = -1;
    // A line comes up to a second early, but not before the one before it is sung to its end.
    for (let i = 0; i < lines.length && now >= Math.min(lines[i].start, Math.max(lines[i].start - 1,
                                                                               i ? lines[i - 1].end : -Infinity)); i++) {
      current = i;
    }
    if (current >= 0 && now > lines[current].end + 2 && current + 1 < lines.length) current += 0.5;  // between two lines
    const line = Number.isInteger(current) && current >= 0 ? lines[current] : null;
    const words = line ? line.words.filter((word) => word[1] <= now).length : 0;
    const parts = words ? line.words[words - 1][3] : null;
    const letters = parts ? Math.max(0, ...parts.filter((part) => part[1] <= now).map((part) => part[0])) : 0;
    const shown = `${current}:${words}:${letters}`;
    if (shown === view.shownLine) return;
    view.shownLine = shown;
    const [coming, after] = lines.slice(Math.floor(current) + 1);
    if (line) {
      // The line as written (or as heard), cut after as many of its words as have been sung.
      const spans = [...line.text.matchAll(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)];
      let cut = words >= spans.length ? line.text.length : words ? spans[words].index : 0;
      const last = spans[words - 1];
      if (parts && last && letters < parts[parts.length - 1][0]) {  // in the middle of a word: after that many letters
        let at = 0;
        for (let seen = 0; at < last[0].length && seen < letters; at++) if (/[\p{L}\p{N}]/u.test(last[0][at])) seen++;
        cut = last.index + at;
      }
      $(`${page}-line`).replaceChildren(line.text.slice(0, cut), make("span", line.text.slice(cut), "to-come"));
    } else $(`${page}-line`).replaceChildren(make("span", coming?.text || "", "to-come"));
    $(`${page}-next`).textContent = (line ? coming : after)?.text || "";
  }

  // What's around the picture, the same for both; `page` is "s" or "r".
  const markup = (page, { under, strip = "", beside = "", buttons, after }) => `
    <div class="sung-top"><div><div id="${page}-song" class="song-name"></div>${under}</div>
      <div class="tuner"><span id="${page}-note" class="note"></span><div class="meter"><div id="${page}-needle" class="needle"
        hidden></div></div><span id="${page}-cents" class="cents dim"></span></div></div>
    <div class="picture"><canvas id="${page}-roll" class="roll"></canvas></div>${strip}
    <div class="words"><div id="${page}-line" class="line"></div>
      <div id="${page}-next" class="next dim"></div>
      <div id="${page}-score" class="judged dim"></div></div>
    <div class="row playing">
      <button type="button" id="${page}-play" class="main">Play</button>${beside}
      <button type="button" id="${page}-back" class="skip on-left">−10 s</button>
      <button type="button" id="${page}-forward" class="skip on-right">+10 s</button>
      <button type="button" id="${page}-start" class="under again" aria-label="Back to the start"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 5.5v13M18.5 5.5l-9 6.5l9 6.5z"/></svg></button>
      <span class="grow"></span>${buttons}
    </div>${after}`;

  // Where a page is: "loading" (its places are drawn, empty: shared.css), "ready", or "failed", which says why where the
  // words go, and has "Try again" for "Play".
  function put(box, page, state, why = "") {
    box.dataset.state = state;
    box.setAttribute("aria-busy", String(state === "loading"));
    for (const button of box.querySelectorAll(".playing :is(.skip, .again, .main)")) button.disabled = state !== "ready";
    $(`${page}-play`).textContent = state === "failed" ? "Try again" : "Play";
    if (state === "failed") $(`${page}-play`).disabled = false;
    if (state === "ready") return;
    $(`${page}-line`).replaceChildren();
    $(`${page}-next`).textContent = why;
    $(`${page}-score`).textContent = "";
    $(`${page}-clock`).textContent = state === "loading" ? "0:00" : "";
    showTuning(page, null);
    const canvas = $(`${page}-roll`);
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
  }

  return { markup, put, fitPicture, firstFrom, followVoice, pannable, melodyNear, inkColor, kind, ready, drawPicture, voiceAt,
           scoreText, showTuning, showLine };
})();
