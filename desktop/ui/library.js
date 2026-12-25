// The Library view: your songs, and one of them: how its takes rated, and how its lines go (src/zong/shelf.py).
"use strict";

const library = $("library-view");
const MEASURES = { overall: "Rating", pitch: "Pitch", timing: "Timing" };
let opened = null;  // the song shown, as Python sent it; null for the list of songs
let wanted = null;  // the title of the one asked for
let onReference = false;  // whether it's the page of its reference that's shown
let measure = "overall", byDate = true, search = "", songs = [];
const unfolded = new Set();  // the takes whose details are shown

function openLibrary() {
  if (wanted) send("song", { title: wanted }); else send("songs");
}

function openSong(title) {
  wanted = title;
  opened = null;
  onReference = false;
  unfolded.clear();
  library.replaceChildren(make("p", "Opening…", "dim"));
  send("song", { title });
}

function backToSongs() {
  wanted = opened = null;
  send("song", { title: null });  // stops rating the one left
  showSongs();
  send("songs");
}

heard.songs = (said) => {
  songs = said.songs;
  if (batch) { if (!library.querySelector(".batch")) showBatch(); return; }  // a name being typed isn't lost
  if (wanted && songs.some((song) => song.title === wanted)) return;  // one was opened meanwhile
  wanted = opened = null;
  showSongs();
};

heard.song = (said) => {
  if (said.title !== wanted) return;
  const playing = library.querySelector("audio");
  if (playing && !playing.paused) { later = said; return; }  // a take playing isn't cut off
  opened = said;
  showSong();
};
let later = null;
function catchUp() { if (later && later.title === wanted) { opened = later; later = null; showSong(); } }

function showSongs() {
  const head = make("header", undefined, "head"), list = make("div", undefined, "songs");
  const find = finder(search, (typed) => { search = typed; fill(); });
  const order = button(byDate ? "Latest first" : "A to Z", () => { byDate = !byDate; showSongs(); });
  order.title = "Change the order";
  head.classList.add("row");
  head.append(find, order, menu("Add…", () => [
    ["A song from YouTube", () => { adding.hidden = false; title.focus(); }],
    ["Recordings…", async () => add(await pick("Recordings to add", kinds, true))],
    ["A folder of recordings…", async () => add(await pick("A folder to pick the songs out of"))],
    ...(songs.length ? [["References for several songs", startBatch]] : [])], { right: true }));
  const adding = make("form", undefined, "adding");
  adding.hidden = true;
  const title = make("input"), artist = make("input");
  title.placeholder = "Song";
  artist.placeholder = "Who sings the original (optional)";
  for (const input of [title, artist]) input.setAttribute("aria-label", input.placeholder);
  adding.append(title, artist, make("button", "Add it", "main"), button("Cancel", () => { adding.hidden = true; }));
  adding.onsubmit = (event) => {
    event.preventDefault();
    if (title.value.trim()) send("add-song", { title: title.value.trim(), artist: artist.value.trim() || null });
  };
  const fill = () => {
    const found = songs.filter((song) => named(song.title, search));
    // Those to learn, with no takes yet, come first.
    if (byDate) found.sort((a, b) => !b.latest - !a.latest || (b.latest || "").localeCompare(a.latest || ""));
    list.replaceChildren(...found.map((song) => {
      const row = button("", () => openSong(song.title));
      row.append(make("strong", song.title), make("span", song.takes ? `${song.takes} take${song.takes === 1 ? "" : "s"}` : "to learn", "dim"),
                 make("span", typeof song.rating === "number" ? song.rating.toFixed(1) : "", "score"));
      return row;
    }));
    if (!found.length) list.append(make("p", songs.length ? "No song by that name." : "No songs yet: record a take, and "
      + "it's filed here under its song. Or add a song, to learn it first.", "dim"));
  };
  fill();
  library.replaceChildren(head, adding, list);
}

heard["added-song"] = ({ title, new: added, why }) => {
  if (why) return toast(why);
  openSong(title);
  if (!added) return toast(`You already have “${title}”.`);
  about.set(title, { doing: "Looking on YouTube…" });
  send("search", { title });
};

/** A song with no takes: what to do with it. */
function toLearn(title, reference) {
  const row = make("div", undefined, "row wrap learning");
  if (reference?.contour) {
    const sing = button("Sing along", () => show("sing", { song: title }));
    sing.className = "main";
    row.append(sing);
  }
  if (reference) row.append(toReference(title));
  return [make("p", reference ? "No takes yet: record one, and it's filed here by its lyrics."
    : "No takes yet. Pick its original below, to sing along to it, and for your takes to be rated against.", "dim"), row];
}

function removing(title, reference) {
  const row = make("div", undefined, "row removing");
  row.append(button("Remove this song", (event) => {
    const pressed = event.currentTarget;
    if (!reference || pressed.dataset.sure) { about.delete(title); looked.delete(title); wanted = opened = null; return send("remove-song", { title }); }
    pressed.dataset.sure = "yes";
    pressed.textContent = "Remove it, and its reference?";
  }));
  return row;
}

const count = (number, thing) => `${number} ${thing}${number === 1 ? "" : "s"}`;

function showSong() {
  if (onReference) return showReference();
  const { title, takes, lines: sung, reference, unrated } = opened, top = make("div", undefined, "titled");
  const back = button("All songs", backToSongs), latest = [...takes].reverse().find((take) => typeof take[measure] === "number");
  back.classList.add("back");
  top.append(titled(title));
  if (latest) top.append(make("span", latest[measure].toFixed(1), "figure"));
  const left = make("p", unrated ? `${count(unrated, "take")} ${unrated === 1 ? "isn't" : "aren't"} rated yet.` : "", "dim doing");
  const parts = [back, top, left];
  if (takes.length) {
    const row = make("div", undefined, "row"), measures = make("div", undefined, "segments");
    measures.setAttribute("role", "group");
    measures.setAttribute("aria-label", "What's shown");
    for (const [key, name] of Object.entries(MEASURES)) {
      const choice = button(name, () => { measure = key; showSong(); });
      choice.setAttribute("aria-pressed", key === measure);
      measures.append(choice);
    }
    row.append(measures);
    if (reference?.contour) row.append(button("Sing along", () => show("sing", { song: title })));
    row.append(toReference(title));
    parts.push(...charted(takes), row, takesShown(title, takes, reference), ...linesShown(sung));
  } else {
    parts.push(...toLearn(title, reference), ...(reference ? [] : [referring(title, null)]), removing(title, reference));
  }
  library.replaceChildren(...parts);
}

/** The button to its reference's page, which says what's going on there. */
function toReference(title) {
  const said = about.get(title), going = said?.doing ? `Reference: ${said.doing}` : said?.unlike !== undefined || said?.waiting !== undefined
    || said?.why || looked.has(title) ? "Reference: have a look" : "Reference";
  const made = button(going, () => { onReference = true; showSong(); library.scrollTop = 0; });
  made.classList.add("to-reference");
  return made;
}

function showReference() {
  const { title, reference } = opened, back = button(title, () => { onReference = false; showSong(); });
  back.classList.add("back");
  const against = make("p", !reference ? "Pitch is rated against the song's scale: it has no reference recording. With one, it's rated "
      + "against the melody, and you can sing along to it."
    : reference.outdated ? `Its reference, ${reference.shown}, has to be set again: it was analyzed by an older version.`
    : `Pitch is rated against this recording's melody (set ${reference.added}).`
      + (reference.tab ? " Singing along goes by its tab." : ""), "against dim");
  library.replaceChildren(back, titled("Reference"), against, referring(title, reference));
}

/** How the takes rated, first to latest: a line, with each take to point at. The takes listed below say the same. */
function charted(takes) {
  const points = takes.filter((take) => take[measure] !== null && take[measure] !== undefined);
  if (points.length < 2) return [];
  const scores = points.map((take) => take[measure]), lowest = Math.min(...scores), highest = Math.max(...scores);
  const middle = (lowest + highest) / 2, reach = Math.max(1.5, (highest - lowest) / 2);  // what's between them fills it, but a small change stays small
  const W = 764, H = 150, left = 8, right = 8, top = 26, bottom = 14;
  const x = (i) => left + (W - left - right) * i / (points.length - 1);
  const y = (score) => top + (H - top - bottom) * (0.5 - (score - middle) / (2 * reach));
  const svg = drawn("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", tabindex: 0,
    "aria-label": `${MEASURES[measure]} of ${points.length} takes, from ${points[0][measure].toFixed(1)} to `
      + `${points[points.length - 1][measure].toFixed(1)} out of 10` });
  svg.append(drawn("path", { class: "line", d: points.map((take, i) => `${i ? "L" : "M"}${x(i)} ${y(take[measure])}`).join("") }));
  const last = points.length - 1, best = points.reduce((b, take, i) => (take[measure] >= points[b][measure] ? i : b), 0);
  if (points.length <= 40) points.forEach((take, i) => svg.append(drawn("circle", { cx: x(i), cy: y(take[measure]), r: 4, class: "dot" })));
  svg.append(drawn("circle", { cx: x(last), cy: y(points[last][measure]), r: 6, class: "last" }));
  const named = (i, text, anchor) => svg.append(drawn("text", { x: anchor === "start" ? 2 : x(i), y: y(points[i][measure]) - 12, "text-anchor": anchor }, text));
  if (best !== 0 && x(best) > 90) named(0, points[0][measure].toFixed(1), "start");
  if (best !== last) named(best, `best ${points[best][measure].toFixed(1)}`, best ? "middle" : "start");
  const cross = drawn("line", { y1: top, y2: H - bottom, class: "cross", visibility: "hidden" });
  const ring = drawn("circle", { r: 6, class: "dot", visibility: "hidden" });
  svg.append(cross, ring);
  const tip = make("div", undefined, "tip"), box = make("div", undefined, "charted");
  tip.hidden = true;
  let at = last;
  const point = (i) => {
    at = Math.max(0, Math.min(last, i));
    const take = points[at];
    for (const [name, value] of Object.entries({ x1: x(at), x2: x(at), visibility: "visible" })) cross.setAttribute(name, value);
    for (const [name, value] of Object.entries({ cx: x(at), cy: y(take[measure]), visibility: "visible" })) ring.setAttribute(name, value);
    tip.replaceChildren(make("strong", `Take ${take.number}`), make("div", take.recorded, "dim"),
      ...Object.entries(MEASURES).filter(([key]) => take[key] !== null).map(([key, name]) => make("div", `${name} ${take[key].toFixed(1)}`)));
    tip.hidden = false;
    const share = x(at) / W;
    tip.style.left = `${share * 100}%`;
    tip.style.transform = `translateX(${share > .5 ? "calc(-100% - 12px)" : "12px"})`;
  };
  const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); ring.setAttribute("visibility", "hidden"); };
  svg.addEventListener("pointermove", (event) => {
    const frame = svg.getBoundingClientRect();
    point(Math.round(((event.clientX - frame.left) / frame.width * W - left) / (W - left - right) * last));
  });
  svg.addEventListener("pointerleave", leave);
  svg.addEventListener("focus", () => point(at));
  svg.addEventListener("blur", leave);
  svg.addEventListener("click", () => unfold(points[at].number, true));
  svg.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (step) { event.preventDefault(); point(at + step); }
    if (event.key === "Enter") unfold(points[at].number, true);
  });
  box.append(svg, tip);
  return [box];
}

function drawn(tag, attributes, text) {
  const made = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
  if (text !== undefined) made.textContent = text;
  return made;
}

function unfold(number, scroll) {
  const row = library.querySelector(`[data-take="${number}"]`);
  if (!row) return;
  row.open = true;
  if (scroll) row.scrollIntoView({ block: "center" });
}

function takesShown(title, takes, reference) {
  const list = make("div", undefined, "takes");
  for (const take of [...takes].reverse()) {
    const row = make("details"), top = make("summary"), play = make("button", undefined, "play");
    row.dataset.take = take.number;
    play.type = "button";
    play.setAttribute("aria-label", `Play take ${take.number}`);
    play.onclick = (event) => {
      event.preventDefault();  // it doesn't fold the take
      const go = () => { const player = row.querySelector("audio"); if (player.paused) player.play().catch(() => {}); else player.pause(); };
      if (!row.open) { row.open = true; opening(); }
      go();
    };
    const opening = () => { if (row.children.length === 1) row.append(takeDetails(title, take, reference, row)); };
    top.append(play, make("span", `Take ${take.number}`), make("span", take.recorded, "dim"),
               make("span", typeof take[measure] === "number" ? take[measure].toFixed(1) : "–", "score"));
    row.append(top);
    row.addEventListener("toggle", () => {
      if (!row.open) { unfolded.delete(take.number); row.querySelector("audio")?.pause(); return; }
      unfolded.add(take.number);
      opening();
    });
    if (unfolded.has(take.number)) row.open = true;
    list.append(row);
  }
  return list;
}

function takeDetails(title, take, reference, row) {
  const player = make("audio"), bar = make("div", undefined, "bar"), at = make("input"), now = make("span", "0:00"), all = make("span", "", "dim");
  Object.assign(at, { type: "range", min: 0, max: 1, step: "any", value: 0 });
  at.setAttribute("aria-label", "Where in the take");
  const moved = () => { now.textContent = clock(player.currentTime); at.value = player.currentTime; at.style.setProperty("--at", at.value / at.max); };
  player.onloadedmetadata = () => { at.max = player.duration; all.textContent = clock(player.duration); moved(); };
  player.ontimeupdate = moved;
  at.oninput = () => { player.currentTime = at.value; moved(); };
  bar.append(now, at, all);
  player.preload = "metadata";
  player.src = window.__TAURI__.core.convertFileSrc(take.path);
  const playing = () => {
    row.classList.toggle("playing", !player.paused);
    row.querySelector(".play").setAttribute("aria-label", `${player.paused ? "Play" : "Pause"} take ${take.number}`);
  };
  player.onplay = () => { playing(); for (const other of library.querySelectorAll("audio")) if (other !== player) other.pause(); };
  player.onerror = () => toast("That take can't be played: is it still in your library?");
  player.onpause = () => { playing(); setTimeout(catchUp, 0); };
  const body = make("div", undefined, "take-body");
  const parts = [player, bar, make("p", take.rating ? detailed(take.rating) : take.rated ? "" : "Not rated yet.")];
  for (const note of take.notes) parts.push(make("p", note, "dim"));
  const go = (list) => {  // to hear a line
    [...list.querySelectorAll("li")].forEach((item) => {
      const [minutes, seconds] = item.firstChild.textContent.split(" ")[0].split(":").map(Number);
      item.title = "Hear it";
      item.classList.add("heard");
      item.onclick = () => { player.currentTime = Math.max(0, minutes * 60 + seconds - 1); player.play(); };
    });
  };
  for (const part of [...lines(WORK_ON, take.furthest, "far"), ...lines(SPOT_ON, take.closest, "close")]) {
    if (part.tagName === "UL") go(part);
    parts.push(part);
  }
  if (reference && reference.replayed) {
    parts.push(button("Replay it over the melody", () => show("replay", { song: title, take: take.number })));
  }
  body.append(...parts);
  return body;
}

function linesShown(sung) {
  if (!sung.length) return [];
  const table = make("table"), head = make("tr");
  for (const name of ["Line", "Off", "Sits", "Takes"]) head.append(make("th", name));
  table.append(head);
  for (const line of sung) {
    const row = make("tr", undefined, line.kind);
    const mark = { off: "Often off", close: "Among the closest" }[line.kind];
    const text = make("td", line.text);
    if (mark) text.append(" ", make("span", mark, "mark"));
    row.append(text, make("td", line.off), make("td", line.lean), make("td", line.takes));
    table.append(row);
  }
  return [make("h2", "Line by line"), make("p", "Over your latest takes, each line against where the rest of its take sits "
    + "(100¢ is a semitone).", "dim"), table];
}

// A song's reference: the recording it's rated against. Python says how setting it goes, for each song.
const about = new Map();  // title -> what it last said
const looked = new Map();  // title -> the videos found for it

heard.reference = (said) => { about.set(said.title, said); refer(said.title); };
heard.videos = (said) => { about.delete(said.title); looked.set(said.title, said); refer(said.title); };

function refer(title) {
  if (batch) {
    if (library.querySelector(".batch") && (batch.stage === "go" || batch.titles[batch.at] === title)) showBatch();
    return;
  }
  const shown = library.querySelector(".referring");
  const going = library.querySelector(".to-reference");
  if (shown && opened && opened.title === title) shown.replaceWith(referring(title, opened.reference));
  else if (going && opened?.title === title) going.replaceWith(toReference(title));
  else if (about.get(title)?.said || about.get(title)?.why) toast(`${title}: ${about.get(title).said || about.get(title).why}`);
}

const main = (text, pressed) => { const made = button(text, pressed); made.className = "main"; return made; };

/** A line of settings: its name, what it is, and what can be done about it. */
function option(name, value, ...actions) {
  const line = make("div", undefined, "opt"), row = make("div", undefined, "row wrap"), said = make("span", undefined, "value");
  said.append(value);
  row.append(...actions);
  line.append(make("span", name, "dim"), said, row);
  return line;
}

function referring(title, reference) {
  const box = make("div", undefined, "referring"), said = about.get(title), found = looked.get(title);
  const ask = (what, more = {}) => {
    if (what === "reference" && !reference && opened && !opened.takes.length) more = { ...more, tab: true };  // a new song
    about.set(title, { doing: "Waiting for its turn…" });
    looked.delete(title);
    send(what, { title, ...more });
    refer(title);
  };
  if (said?.doing) {
    box.append(make("p", said.doing, "dim"), make("progress"));
    return box;
  }
  if (said?.waiting !== undefined) {
    if (said.waiting) box.append(make("p", said.waiting, "failed"));
    box.append(make("p", "Waiting for a tab: on songsterr.com, open the song's tab and click the To Zong bookmark. "
      + "The page that opened in your browser shows how to add it, the first time.", "dim"),
      button("Stop waiting", () => send("stop-waiting", { title })));
    return box;
  }
  if (said?.unlike !== undefined) {
    const row = make("div", undefined, "row");
    row.append(main("Use it anyway", () => ask("keep-reference")),
               button("Don't", () => { about.delete(title); send("drop-reference", { title }); refer(title); }));
    box.append(make("p", said.unlike ? `Its lyrics sound like “${said.unlike}”, not “${title}”.`
                    : `Its lyrics hardly match your takes of “${title}”.`), row);
    return box;
  }
  if (said?.why || said?.said) box.append(make("p", said.why || said.said, said.why ? "failed" : "dim"));
  if (found) { box.append(...videos(title, found, ask)); return box; }

  const file = async () => {
    const [picked] = await pick(`A recording of “${title}”`, kinds);
    if (picked) ask("reference", { file: picked });
  };
  if (!reference) {
    const row = make("div", undefined, "row wrap");
    row.append(main("Find the original on YouTube", () => ask("search")), button("Use a recording…", file));
    box.append(row);
    return box;
  }
  const again = reference.outdated && reference.again ? [button("Set it again", () => ask("reference", reference.again))] : [];
  box.append(option("Recording", reference.shown, ...again, button("YouTube", () => ask("search")), button("A file…", file)));
  if (reference.contour) {
    box.append(option("Tab", reference.tab ? "It has one" : "None: singing along goes by the singer's melody",
      menu(reference.tab ? "Another" : "Get one", () => [["The one Songsterr has", () => ask("tab")],
        ["Pick one on Songsterr…", () => ask("wait-tab")],
        ["A Guitar Pro file…", async () => {
          const [picked] = await pick(`A Guitar Pro tab of “${title}”`, ["gp"]);
          if (picked) ask("tab", { file: picked });
        }]], { right: true }),
      ...(reference.tab ? [button("Forget", () => send("remove-tab", { title }))] : [])));
  }
  if (reference.tab) {
    const others = reference.tracks.length > 1 ? [menu("Change", () => reference.tracks.map((name) =>
      [name, () => ask("tab", { track: name }), name === reference.tab]), { right: true })] : [];
    box.append(option("Track to sing", reference.tab, ...others));
  }
  box.append(button("Remove the reference", (event) => {  // twice, as it can take a minute to set again
    const pressed = event.currentTarget;
    if (pressed.dataset.sure) return send("remove-reference", { title });
    pressed.dataset.sure = "yes";
    pressed.textContent = "Remove it?";
  }));
  return box;
}

function videos(title, { artist, videos: found }, ask) {
  const list = make("div", undefined, "songs small");
  for (const video of found) {
    const row = button("", () => ask("reference", { link: video.link, artist })), text = make("span");
    text.append(make("strong", video.title), make("div", [video.channel, video.length, video.about].filter(Boolean).join(" · "),
                                                  "dim about"));
    row.append(text);
    list.append(row);
  }
  const line = (label, name, act, text) => {
    const form = make("form"), input = make("input");
    input.placeholder = label;
    input.setAttribute("aria-label", label);
    form.append(input, make("button", name));
    form.onsubmit = (event) => { event.preventDefault(); if (input.value.trim()) act(input.value.trim()); };
    if (text) input.value = text;
    return form;
  };
  return [make("p", found.length ? "Which one is the original? A live or acoustic version has another melody."
               : "YouTube found nothing.", "dim"), list,
    line("Who sings the original", "Search again", (name) => ask("search", { artist: name }), artist),
    line("Or paste a link", "Use it", (link) => ask("reference", { link })),
    button("Cancel", () => { looked.delete(title); refer(title); })];
}

// The references of several songs in one go: which songs, then the original of each, then they're all set in turn.
let batch = null;  // {stage: "choose", "pick" or "go", titles, at: the one asked about, picks: title -> what's asked}

function startBatch() {
  batch = { stage: "choose", titles: songs.filter((song) => !song.reference).map((song) => song.title), at: 0, picks: new Map() };
  showBatch();
}

function leaveBatch() {
  for (const title of batch.stage === "go" ? [] : batch.titles) looked.delete(title);
  batch = null;
  send("songs");
  showSongs();
}

/** Looks for the originals of the song asked about, and of the next, so that it's there by then. */
function lookAhead() {
  for (const title of batch.titles.slice(batch.at, batch.at + 2)) {
    if (looked.has(title) || about.get(title)?.doing) continue;
    about.set(title, { doing: "Looking on YouTube…" });
    send("search", { title });
  }
}

function picked(asked) {
  const title = batch.titles[batch.at];
  if (asked) batch.picks.set(title, asked);
  looked.delete(title);
  about.delete(title);
  batch.at += 1;
  if (batch.at < batch.titles.length) lookAhead(); else setPicked();
  showBatch();
}

function setPicked() {
  for (const title of batch.titles) { looked.delete(title); about.delete(title); }
  batch.titles = [...batch.picks.keys()];
  batch.stage = "go";
  for (const [title, asked] of batch.picks) {
    about.set(title, { doing: "Waiting for its turn…" });
    send("reference", { title, ...asked, tab: true });
  }
}

function showBatch() {
  const box = make("div", undefined, "batch referring"), back = button(batch.stage === "go" ? "All songs" : "Cancel", leaveBatch);
  back.classList.add("back");
  box.append(back, titled("Set references"), ...{ choose: batchChoice, pick: batchPick, go: batchProgress }[batch.stage]());
  library.replaceChildren(box);
}

function batchChoice() {
  const rows = [], none = make("p", "No song by that name.", "dim");
  const find = finder("", (typed) => {
    for (const [title, row] of rows) row.hidden = !named(title, typed);
    none.hidden = rows.some(([, row]) => !row.hidden);
  });
  none.hidden = true;
  const list = make("div", undefined, "checks"), start = button("", () => {
    batch.titles = songs.map((song) => song.title).filter((title) => batch.titles.includes(title));
    batch.stage = "pick";
    lookAhead();
    showBatch();
  });
  start.className = "main";
  const recount = () => { start.disabled = !batch.titles.length; start.textContent = `Pick ${batch.titles.length} original${batch.titles.length === 1 ? "" : "s"}`; };
  for (const song of songs) {
    const label = make("label"), box = make("input");
    box.type = "checkbox";
    box.checked = batch.titles.includes(song.title);
    box.onchange = () => {
      batch.titles = batch.titles.filter((title) => title !== song.title).concat(box.checked ? [song.title] : []);
      recount();
    };
    label.append(box, ` ${song.title} `, make("span", song.reference ? "has one: it would be replaced" : "", "dim"));
    rows.push([song.title, label]);
  }
  list.append(find, ...rows.map(([, row]) => row), none);
  recount();
  return [make("p", "You pick the original of each song on YouTube. Then each is downloaded and followed, with its lyrics "
    + "and Songsterr's tab, about a minute a song, without asking again.", "dim"), list, start];
}

function batchPick() {
  const title = batch.titles[batch.at], found = looked.get(title), said = about.get(title);
  const parts = [make("h2", `${title} (${batch.at + 1} of ${batch.titles.length})`)];
  const ask = (what, more) => {
    if (what === "reference") return picked(more);
    looked.delete(title);
    about.set(title, { doing: "Looking on YouTube…" });
    send(what, { title, ...more });
    showBatch();
  };
  if (found) parts.push(...videos(title, found, ask).slice(0, -1));  // without its Cancel
  else if (said?.why) parts.push(make("p", said.why, "failed"), button("Try again", () => ask("search", {})));
  else parts.push(make("p", said?.doing || "Looking on YouTube…", "dim"), make("progress"));
  const row = make("div", undefined, "row");
  row.append(button("Skip this song", () => picked(null)));
  if (batch.picks.size) row.append(button(`Set the ${batch.picks.size} picked so far`, () => { setPicked(); showBatch(); }));
  return [...parts, row];
}

function batchProgress() {
  if (!batch.titles.length) return [make("p", "No original was picked: nothing was changed.", "dim")];
  const over = batch.titles.filter((title) => !about.get(title)?.doing), done = over.filter((title) => about.get(title)?.said);
  const list = make("div", undefined, "songs small");
  for (const title of batch.titles) {
    const said = about.get(title) || {}, row = button("", () => { batch = null; openSong(title); }), text = make("span");
    text.append(make("strong", title), make("div", said.doing || said.said || said.why
      || (said.unlike === undefined ? "" : "Its lyrics don't match your takes. Open it to decide."),
      said.why || said.unlike !== undefined ? "failed" : "dim"));
    row.append(text);
    list.append(row);
  }
  return [make("p", over.length < batch.titles.length ? `${over.length} of ${batch.titles.length} done. You can go on using `
    + "Zong, but keep it open." : `${done.length} of ${batch.titles.length} songs have their new reference.`, "dim"), list];
}
