// The Library view: your songs, and one of them: how its takes rated, and how its lines go (src/zong/shelf.py).
"use strict";

const library = $("library-view");
const MEASURES = { overall: "Rating", pitch: "Pitch", timing: "Timing" };
const KINDS = { all: "All", alone: "On your own", along: "◇ Sung along" };
let opened = null;  // the song shown, as Python sent it; null for the list of songs
let wanted = null;  // the title of the one asked for
let onOriginal = false;  // whether it's the page of its original that's shown
let measure = "overall", kind = "all", byDate = true, search = "";
let songs = null;  // every song, as Python last sent them

function openLibrary() {
  if (wanted) send("song", { title: wanted }); else { if (!library.children.length) showSongs(); send("songs"); }
}

function openSong(title) {
  wanted = title;
  opened = null;
  onOriginal = false;
  closeTake();
  showOpening(songs?.find((song) => song.title === title) || { title, takes: 0 });
  library.scrollTop = 0;
  send("song", { title });
}

/** A song as it will be, with what the list says of it. */
const HEAD = 90, LARGEST = 58, NARROWEST = 300;  // the height a song's name has, how large it gets, and the least width it has
const ruler = document.createElement("canvas").getContext("2d");
/** How wide a text is in heavy type, for each pixel of its size. */
function widthOf(text) {
  ruler.font = `800 100px ${getComputedStyle(document.documentElement).getPropertyValue("--heavy")}`;
  return ruler.measureText(text).width / 100 - .045 * text.length;
}

/** `text` on `count` lines at most, as even as they get. */
function broken(text, count) {
  const words = text.split(/\s+/);
  for (let widest = Math.max(...words.map(widthOf)); ; widest += .1) {
    const lines = [];
    for (const word of words) {
      const longer = lines.length ? `${lines.at(-1)} ${word}` : word;
      if (lines.length && widthOf(longer) <= widest + .001) lines[lines.length - 1] = longer; else lines.push(word);
    }
    if (lines.length <= count) return { lines, wide: Math.max(...lines.map(widthOf)), most: Math.min(LARGEST, HEAD / count / 1.05) };
  }
}

/** A song's name, whole, and its rating. The name is on as many lines however wide the page is: its size follows. */
function headed(title, rating) {
  const top = make("div", undefined, "titled song"), name = make("div", undefined, "name"), heading = make("h1");
  const size = ({ wide, most }) => Math.min(most, NARROWEST / wide);
  const { lines, wide, most } = [1, 2, 3, 4].map((count) => broken(title, count)).reduce((best, one) => (size(one) > 1.25 * size(best) ? one : best));  // one more line only if it's clearly larger
  heading.append(...lines.flatMap((line) => [make("span", line), " "]));
  name.style.setProperty("--wide", wide.toFixed(2));
  name.style.setProperty("--most", `${most.toFixed(1)}px`);
  name.append(heading);
  top.append(name);
  if (typeof rating === "number") {
    top.append(make("span", rating.toFixed(1), "figure"));
    top.style.setProperty("--figure", widthOf(rating.toFixed(1)).toFixed(2));
  }
  return top;
}

/** Which take the large number is of: the latest of those the graph shows. */
function whichTake(takes, take) {
  const after = takes.slice(takes.indexOf(take) + 1);
  if (!after.length) return "Latest take";
  if (after.some((one) => one.sung_along === take.sung_along)) return `Take ${take.number}`;  // a later one isn't rated yet
  return take.sung_along ? "Latest sung along" : "Latest take on your own";
}

function showOpening({ title, takes, rating }) {
  if (kind !== "all") rating = null;  // the list says how the latest rated, of either kind
  const back = button("All songs", backToSongs);
  back.classList.add("back");
  library.replaceChildren(back, headed(title, takes && measure === "overall" ? rating : null), ...(takes && measure === "overall" && typeof rating === "number" ? [make("p", "\u00a0", "dim which")] : []), make("p", "", "dim"), ...(takes > 1 ? bones(1, "chart-bone") : []), ...bones(Math.min(takes, 8), "take-bone"));
}

function backToSongs() {
  wanted = opened = null;
  closeTake();
  send("song", { title: null });  // stops rating the one left
  showSongs();
  send("songs");
}

heard.songs = (said) => {
  songs = said.songs;
  if (view === "record") showFront();  // the recent ones are there
  if (batch) { if (!library.querySelector(".batch")) showBatch(); return; }  // a name being typed isn't lost
  if (wanted && songs.some((song) => song.title === wanted)) return;  // one was opened meanwhile
  wanted = opened = null;
  if (listed?.isConnected) fillSongs(); else showSongs();
};

heard.song = (said) => {
  if (said.title !== wanted) return;
  if (player() && !player().paused) { later = said; return; }  // a take playing isn't cut off
  opened = said;
  showSong();
};
let later = null;
function catchUp() { if (later && later.title === wanted) { opened = later; later = null; showSong(); } }

let listed = null;  // where the list of songs is
/** A song in a list: how many takes it has, and how the latest rated. */
function songRow(song, pressed) {
  const row = button("", pressed);
  row.append(make("strong", song.title), make("span", song.takes ? `${song.takes} take${song.takes === 1 ? "" : "s"}` : "to learn", "dim"),
             make("span", typeof song.rating === "number" ? song.rating.toFixed(1) : "", "score"));
  return row;
}

function showSongs() {
  const head = make("header", undefined, "head");
  const find = finder(search, (typed) => { search = typed; fillSongs(); });
  const order = button(byDate ? "Latest first" : "A to Z", () => { byDate = !byDate; showSongs(); });
  order.title = "Change the order";
  head.classList.add("row");
  head.append(find, order, menu("Add…", () => [
    ["Song from YouTube…", addSong],
    ["Recordings…", async () => add(await pick("Choose recordings", kinds, true))],
    ["Folder of recordings…", async () => add(await pick("Choose a folder of recordings"))],
    ...(songs?.length ? [["Originals for several songs", startBatch]] : [])], { right: true }));
  listed = make("div", undefined, "songs");
  fillSongs();
  library.replaceChildren(head, listed);
}

function addSong() {
  const form = make("form"), title = make("input"), artist = make("input");
  title.placeholder = "Song";
  title.autofocus = true;
  artist.placeholder = "Original artist (optional)";
  for (const input of [title, artist]) input.setAttribute("aria-label", input.placeholder);
  form.append(title, artist, make("button", "Add", "main"));
  const dialog = openDialog("Add a song", form);
  form.onsubmit = (event) => {
    event.preventDefault();
    if (!title.value.trim()) return;
    send("add-song", { title: title.value.trim(), artist: artist.value.trim() || null });
    dialog.close();
  };
}

function fillSongs() {
  if (!songs) return listed.replaceChildren(...bones(6, "song"));
  const found = songs.filter((song) => named(song.title, search));
  // Those to learn, with no takes yet, come first.
  if (byDate) found.sort((a, b) => !b.latest - !a.latest || (b.latest || "").localeCompare(a.latest || ""));
  listed.replaceChildren(...found.map((song) => songRow(song, () => openSong(song.title))));
  if (!found.length) listed.append(make("p", songs.length ? "No matches." : "No songs yet.", "dim"));
}

heard["added-song"] = ({ title, new: added, why }) => {
  if (why) return refuse(why);
  openSong(title);
  if (!added) return toast(`You already have “${title}”.`);
  about.set(title, { doing: "Looking on YouTube…" });
  send("search", { title });
};

function toSing(title) {
  const made = button("Sing along", () => show("sing", { song: title })), icon = drawn("svg", { viewBox: "0 0 24 24", "aria-hidden": true });
  icon.append(drawn("path", { d: "M12 2.4a3.4 3.4 0 0 1 3.4 3.4v4.8a3.4 3.4 0 0 1 -6.8 0v-4.8a3.4 3.4 0 0 1 3.4 -3.4zM4.8 11a7.2 7.2 0 0 0 14.4 0M12 18.2v3.4" }));
  made.prepend(icon);
  made.className = "main plays";
  return made;
}

/** A song with no takes: what to do with it. */
function toLearn(title, original) {
  const row = make("div", undefined, "row wrap learning");
  if (original?.contour) {
    row.append(toSing(title));
  }
  if (original) row.append(toOriginal(title, original));
  return [make("p", "No takes yet.", "dim"), row];
}

function removing(title, original) {
  const row = make("div", undefined, "row removing");
  const remove = () => { about.delete(title); looked.delete(title); wanted = opened = null; closeTake(); send("remove-song", { title }); };
  row.append(original ? twice("Remove song", "Remove the song and its original?", remove) : button("Remove song", remove));
  return row;
}

const count = (number, thing) => `${number} ${thing}${number === 1 ? "" : "s"}`;

function showSong() {
  if (onOriginal) return showOriginal();
  const { title, takes, lines: sung, original, unrated } = opened;
  const back = button("All songs", backToSongs), latest = ofKind(takes).at(-1);
  back.classList.add("back");
  const left = make("p", unrated ? `${count(unrated, "take")} ${unrated === 1 ? "isn't" : "aren't"} rated yet.` : "", "dim doing");
  const parts = [back, headed(title, latest?.[measure]), ...(latest ? [make("p", whichTake(takes, latest), "dim which")] : []), left];
  if (takes.length) {
    const row = make("div", undefined, "row");
    row.append(segments("Show", MEASURES, measure, (key) => repicked(() => { measure = key; })));
    if (original?.contour) row.append(toSing(title));
    row.append(toOriginal(title, original));
    parts.push(...charted(takes), row, takesShown(takes), ...linesShown(sung));
  } else {
    parts.push(...toLearn(title, original), ...(original ? [] : [referring(title, null)]), removing(title, original));
  }
  library.replaceChildren(...parts);
  showTake();
}

/** Shows the song again once something else is picked: what's under the words slides, the graph goes from one to the other, and
 * the keyboard stays where it was. */
function repicked(change) {
  const groups = () => [...library.querySelectorAll(".segments, .kinds")];
  const was = new Map(groups().map((group) => [group.className, underlined(group)]));
  const on = document.activeElement?.closest(".segments, .kinds")?.className;
  charting = graph;
  change();
  showSong();
  charting = null;
  for (const group of groups()) underline(group, was.get(group.className));
  if (on) library.querySelector(`.${on} [aria-pressed=true]`)?.focus({ preventScroll: true });
}

/** The button to its original's page, which says what's going on there. */
function toOriginal(title, original) {
  const said = about.get(title), going = said?.doing ? `Original: ${said.doing}` : said?.unlike !== undefined || said?.waiting !== undefined
    || said?.why || looked.has(title) ? "Check the original" : original ? "Original" : "Add the original";
  const made = button(going, () => { onOriginal = true; showSong(); library.scrollTop = 0; });
  made.classList.add("to-original");
  return made;
}

function showOriginal() {
  closeTake();
  const { title, original } = opened, back = button(title, () => { onOriginal = false; showSong(); });
  back.classList.add("back");
  library.replaceChildren(back, titled("Original"),
    ...(original?.outdated ? [make("p", "This original was set in an older version of Zong. Set it again to use it.", "failed")] : []), referring(title, original));
}

/** Whether some were rated of each kind, sung alone and along: then either can be shown without the other. */
const mixed = (takes) => new Set(takes.filter((take) => typeof take[measure] === "number").map((take) => take.sung_along)).size > 1;

/** The takes rated, of the kind picked. */
const ofKind = (takes) => takes.filter((take) => typeof take[measure] === "number" && (kind === "all" || !mixed(takes) || take.sung_along === (kind === "along")));

/** Under the chart: which takes it shows. */
const kindsShown = () => segments("Takes on the graph", KINDS, kind, (key) => repicked(() => { kind = key; }), "kinds");

let graph = null;  // where the graph has each take: a map from its file to [x, y]
let charting = null;  // the same for the one it's to come from, as another is picked

/** Where the graph `drawn` has a take, or would, on its line, had it shown it: between those before and after it that it has. */
function placed(takes, drawn) {
  const has = takes.map((take) => drawn.get(take.file));
  return new Map(takes.map((take, i) => {
    let before = i, after = i;
    while (before >= 0 && !has[before]) before--;
    while (after < takes.length && !has[after]) after++;
    const a = has[before] || has[after], b = has[after] || a, share = after > before ? (i - before) / (after - before) : 0;
    return [take.file, [a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share]];
  }));
}

/** How the takes rated, first to latest: a line, with each take to point at, a diamond if it was sung along. The takes listed
 * below say the same. */
function charted(takes) {
  const both = mixed(takes), points = ofKind(takes);
  graph = null;
  if (points.length < 2 && !both) return [];
  const scores = points.map((take) => take[measure]), lowest = Math.min(...scores), highest = Math.max(...scores);
  const middle = (lowest + highest) / 2, reach = Math.max(1.5, (highest - lowest) / 2);  // what's between them fills it, but a small change stays small
  const box = make("div", undefined, "charted"), from = charting;
  let drawnAt = 0;
  new ResizeObserver(([{ contentRect: { width } }]) => {
    if (!width || width === drawnAt) return;
    if (from?.size && !drawnAt && !still.matches) come(width); else draw(width);
    drawnAt = width;
  }).observe(box);
  return [box, ...(both ? [kindsShown()] : [])];

  /** The graph there was becomes this one: a take on both goes from one place to the other, and one on either only leaves the line,
   * or joins it. */
  function come(W) {
    draw(W);
    const svg = box.querySelector("svg"), to = graph, all = takes.filter((take) => from.has(take.file) || to.has(take.file));
    const [a, b] = [placed(all, from), placed(all, to)], line = svg.querySelector(".line"), whole = line.getAttribute("d"), began = performance.now();
    const marks = [...svg.querySelectorAll("[data-file]")], words = [...svg.querySelectorAll("text")];
    for (const word of words) word.animate([{ opacity: 0 }, { opacity: 0, offset: .5 }, { opacity: 1 }], CHANGE);
    for (const mark of marks) if (!from.has(mark.dataset.file)) mark.animate([{ opacity: 0 }, { opacity: 1 }], CHANGE);
    const step = (now) => {
      if (!svg.isConnected) return;  // it's been drawn again
      const share = Math.max(0, Math.min(1, (now - began) / CHANGE)), eased = 1 - (1 - share) ** 3;
      const at = new Map(all.map(({ file }) => [file, a.get(file).map((value, i) => value + (b.get(file)[i] - value) * eased)]));
      line.setAttribute("d", share < 1 ? all.map(({ file }, i) => `${i ? "L" : "M"}${at.get(file).join(" ")}`).join("") : whole);
      for (const mark of marks) {
        const [here, there] = [at.get(mark.dataset.file), to.get(mark.dataset.file)];
        mark.setAttribute("transform", `translate(${here[0] - there[0]} ${here[1] - there[1]})`);
      }
      graph = share < 1 ? new Map([...at].filter(([file]) => to.has(file))) : to;  // it can be left on its way
      if (share < 1) requestAnimationFrame(step);
    };
    step(began);
  }

  function draw(W) {
    const H = 150, left = 8, right = 8, top = 26, bottom = 14;
    const x = (i) => (points.length > 1 ? left + (W - left - right) * i / (points.length - 1) : W / 2);
    const y = (score) => top + (H - top - bottom) * (0.5 - (score - middle) / (2 * reach));
    graph = new Map(points.map((take, i) => [take.file, [x(i), y(take[measure])]]));
    const svg = drawn("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", tabindex: 0,
      "aria-label": `${MEASURES[measure]} of ${count(points.length, "take")}, from ${points[0][measure].toFixed(1)} to `
        + `${points[points.length - 1][measure].toFixed(1)} out of 10` });
    svg.append(drawn("path", { class: "line", d: points.map((take, i) => `${i ? "L" : "M"}${x(i)} ${y(take[measure])}`).join("") }));
    const radius = Math.min(4, (W / points.length - 14) / 2);  // smaller where they'd touch
    const last = points.length - 1, best = points.reduce((b, take, i) => (take[measure] >= points[b][measure] ? i : b), 0);
    const shape = (i, r) => (both && points[i].sung_along ? diamond : circle)(x(i), y(points[i][measure]), r);
    points.forEach((take, i) => {
      if (i === last) svg.append(drawn("path", { d: shape(i, 6), class: "last", "data-file": take.file }));
      else if (radius > .8 || (both && take.sung_along)) svg.append(drawn("path", { d: shape(i, Math.max(radius, 1)), class: "dot", "data-file": take.file }));
    });
    const named = (i, text, anchor, off = -12) => svg.append(drawn("text", { x: anchor === "start" ? 2 : x(i), y: y(points[i][measure]) + off, "text-anchor": anchor }, text));
    if (best !== 0 && best / last > .15) {
      const climbs = (y(points[0][measure]) - y(points[1][measure])) / (x(1) - x(0)) > .45;  // the line would go through it
      named(0, points[0][measure].toFixed(1), "start", climbs ? 20 : -12);
    }
    if (best !== last) named(best, `best ${points[best][measure].toFixed(1)}`, best ? "middle" : "start");
    const cross = drawn("line", { y1: top, y2: H - bottom, class: "cross", visibility: "hidden" });
    const ring = drawn("path", { class: "dot", visibility: "hidden" });
    svg.append(cross, ring);
    const tip = make("div", undefined, "tip");
    tip.hidden = true;
    let at = last;
    const point = (i) => {
      at = Math.max(0, Math.min(last, i));
      const take = points[at];
      for (const [name, value] of Object.entries({ x1: x(at), x2: x(at), visibility: "visible" })) cross.setAttribute(name, value);
      for (const [name, value] of Object.entries({ d: shape(at, 6), visibility: "visible" })) ring.setAttribute(name, value);
      tip.replaceChildren(make("strong", `Take ${take.number}`), make("div", take.sung_along ? `${dated(take.recorded)} · sung along` : dated(take.recorded), "dim"),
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
    svg.addEventListener("click", () => openTake(points[at].file));
    svg.addEventListener("keydown", (event) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (step) { event.preventDefault(); point(at + step); }
      if (event.key === "Enter") openTake(points[at].file);
    });
    box.replaceChildren(svg, tip);
  }
}

const CHANGE = 340;  // how long the graph takes to become another, in ms
const circle = (x, y, r) => `M${x - r} ${y}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
/** One that looks as large as a circle of that radius. */
const diamond = (x, y, r) => { const R = r * 1.3; return `M${x} ${y - R}l${R} ${R}l${-R} ${R}l${-R} ${-R}z`; };

function drawn(tag, attributes, text) {
  const made = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
  if (text !== undefined) made.textContent = text;
  return made;
}

function takesShown(takes) {
  const list = make("div", undefined, "takes");
  for (const take of [...takes].reverse()) {
    const row = make("div", undefined, "take"), play = playButton(() => playTake(take.file)), open = button("", () => (held === take.file ? closeTake() : openTake(take.file)));
    row.dataset.file = take.file;
    play.setAttribute("aria-label", `Play take ${take.number}`);
    open.append(make("span", `Take ${take.number}`), make("span", take.sung_along ? `${dated(take.recorded)} · sung along` : dated(take.recorded), "dim"),
                make("span", typeof take[measure] === "number" ? take[measure].toFixed(1) : "–", "score"));
    row.append(play, open);
    list.append(row);
  }
  return list;
}

function linesShown(sung) {
  if (!sung.length) return [];
  const table = make("table"), head = make("tr");
  for (const name of ["Line", "Off", "Sits", "Takes"]) head.append(make("th", name));
  table.append(head);
  for (const line of sung) {
    const row = make("tr", undefined, line.kind);
    const mark = { off: "Often off", close: "Usually close" }[line.kind];
    const text = make("td"), sung = make("div");
    sung.append(make("span", line.text), ...(mark ? [make("span", mark, "mark")] : []));
    sung.title = line.text;
    text.append(sung);
    row.append(text, make("td", line.off), make("td", line.lean), make("td", line.takes));
    table.append(row);
  }
  return [make("h2", "Line by line"), table];
}

// A song's original: the recording it's rated against. Python says how setting it goes, for each song.
const about = new Map();  // title -> what it last said
const looked = new Map();  // title -> the videos found for it

heard.original = (said) => { about.set(said.title, said); refer(said.title); };
heard.following = ({ title, share }) => {
  const said = about.get(title);
  if (said) said.share = share;
  for (const bar of document.querySelectorAll("progress[data-song]")) if (bar.dataset.song === title) bar.value = share;
};

/** How far along setting a song's original is, if that's known. */
function progressing(title) {
  const bar = make("progress"), share = about.get(title)?.share;
  bar.dataset.song = title;
  if (share != null) bar.value = share;
  return bar;
}
heard.videos = (said) => { about.delete(said.title); looked.set(said.title, said); refer(said.title); };

function refer(title) {
  if (batch) {
    if (library.querySelector(".batch") && (batch.stage === "go" || batch.titles[batch.at] === title)) showBatch();
    return;
  }
  const shown = library.querySelector(".referring");
  const going = library.querySelector(".to-original");
  if (shown && opened && opened.title === title) shown.replaceWith(referring(title, opened.original));
  else if (going && opened?.title === title) going.replaceWith(toOriginal(title));
  else if (about.get(title)?.why) refuse(`${title}: ${about.get(title).why}`);
  else if (about.get(title)?.said) toast(`${title}: ${about.get(title).said}`);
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

function referring(title, original) {
  const box = make("div", undefined, "referring"), said = about.get(title), found = looked.get(title);
  const ask = (what, more = {}) => {
    if (what === "original" && !original && opened && !opened.takes.length) more = { ...more, tab: true };  // a new song
    about.set(title, { doing: "Waiting…" });
    looked.delete(title);
    send(what, { title, ...more });
    refer(title);
  };
  if (said?.doing) {
    box.append(make("p", said.doing, "dim"), progressing(title));
    return box;
  }
  if (said?.waiting !== undefined) {
    if (said.waiting) box.append(make("p", said.waiting, "failed"));
    box.append(make("p", "Open the tab on songsterr.com, then click the To Zong bookmark.", "dim"),
      button("Stop waiting", () => send("stop-waiting", { title })));
    return box;
  }
  if (said?.unlike !== undefined) {
    const row = make("div", undefined, "row");
    row.append(main("Use anyway", () => ask("keep-original")),
               button("Don't use it", () => { about.delete(title); send("drop-original", { title }); refer(title); }));
    box.append(make("p", said.unlike ? `This sounds like “${said.unlike}”, not “${title}”.`
                    : `The lyrics don't match your takes of “${title}”.`), row);
    return box;
  }
  if (said?.why || said?.said) box.append(make("p", said.why || said.said, said.why ? "failed" : "dim"));
  if (found) { box.append(...videos(title, found, ask)); return box; }

  const file = async () => {
    const [picked] = await pick(`Choose a recording of “${title}”`, kinds);
    if (picked) ask("original", { file: picked });
  };
  if (!original) {
    const row = make("div", undefined, "row wrap");
    row.append(main("Find the original on YouTube", () => ask("search")), button("Choose a file…", file));
    box.append(row);
    return box;
  }
  const again = original.outdated && original.again ? [button("Set again", () => ask("original", original.again))] : [];
  box.append(option("Recording", original.shown, ...again, button("Find on YouTube", () => ask("search")), button("Choose a file…", file)));
  if (original.contour) {
    box.append(option("Tab", original.tab_name || "None",
      menu(original.tab ? "Replace" : "Add", () => [["Best match on Songsterr", () => ask("tab")],
        ["Choose on Songsterr…", () => ask("wait-tab")],
        ["Guitar Pro file…", async () => {
          const [picked] = await pick(`Choose a Guitar Pro tab of “${title}”`, ["gp"]);
          if (picked) ask("tab", { file: picked });
        }]], { right: true }),
      ...(original.tab ? [button("Remove", () => send("remove-tab", { title }))] : [])));
  }
  if (original.tab) {
    const others = original.tracks.length > 1 ? [menu("Change", () => original.tracks.map((name) =>
      [name, () => ask("tab", { track: name }), name === original.tab]), { right: true })] : [];
    box.append(option("Melody track", original.tab, ...others));
  }
  box.append(twice("Remove original", "Really remove it?", () => send("remove-original", { title })));  // it can take a minute to set again
  return box;
}

function videos(title, { artist, videos: found }, ask) {
  const list = make("div", undefined, "songs small");
  for (const video of found) {
    const row = button("", () => ask("original", { link: video.link, artist })), text = make("span");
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
  return [make("p", found.length ? "Which one is the original?" : "Nothing found on YouTube.", "dim"), list,
    line("Original artist", "Search again", (name) => ask("search", { artist: name }), artist),
    line("Or paste a link", "Use link", (link) => ask("original", { link })),
    button("Cancel", () => { looked.delete(title); refer(title); })];
}

// The originals of several songs in one go: which songs, then the original of each, then they're all set in turn.
let batch = null;  // {stage: "choose", "pick" or "go", titles, at: the one asked about, picks: title -> what's asked}

function startBatch() {
  batch = { stage: "choose", titles: songs.filter((song) => !song.original).map((song) => song.title), at: 0, picks: new Map() };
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
    about.set(title, { doing: "Waiting…" });
    send("original", { title, ...asked, tab: true });
  }
}

function showBatch() {
  const box = make("div", undefined, "batch referring"), back = button(batch.stage === "go" ? "All songs" : "Cancel", leaveBatch);
  back.classList.add("back");
  box.append(back, titled("Add originals"), ...{ choose: batchChoice, pick: batchPick, go: batchProgress }[batch.stage]());
  library.replaceChildren(box);
}

function batchChoice() {
  const rows = [], none = make("p", "No matches.", "dim");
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
  const recount = () => { start.disabled = !batch.titles.length; start.textContent = `Continue with ${count(batch.titles.length, "song")}`; };
  for (const song of songs) {
    const label = make("label"), box = make("input");
    box.type = "checkbox";
    box.checked = batch.titles.includes(song.title);
    box.onchange = () => {
      batch.titles = batch.titles.filter((title) => title !== song.title).concat(box.checked ? [song.title] : []);
      recount();
    };
    label.append(box, ` ${song.title} `, make("span", song.original ? "replaces its current original" : "", "dim"));
    rows.push([song.title, label]);
  }
  list.append(find, ...rows.map(([, row]) => row), none);
  recount();
  return [list, start];
}

function batchPick() {
  const title = batch.titles[batch.at], found = looked.get(title), said = about.get(title);
  const parts = [make("h2", `${title} (${batch.at + 1} of ${batch.titles.length})`)];
  const ask = (what, more) => {
    if (what === "original") return picked(more);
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
  if (batch.picks.size) row.append(button(`Finish with the ${batch.picks.size} chosen`, () => { setPicked(); showBatch(); }));
  return [...parts, row];
}

function batchProgress() {
  if (!batch.titles.length) return [make("p", "Nothing was chosen.", "dim")];
  const over = batch.titles.filter((title) => !about.get(title)?.doing), done = over.filter((title) => about.get(title)?.said);
  const list = make("div", undefined, "songs small");
  for (const title of batch.titles) {
    const said = about.get(title) || {}, row = button("", () => { batch = null; openSong(title); }), text = make("span");
    text.append(make("strong", title), make("div", said.doing || said.said || said.why
      || (said.unlike === undefined ? "" : "The lyrics don't match your takes. Open to decide."),
      said.why || said.unlike !== undefined ? "failed" : "dim"));
    row.append(text);
    list.append(row);
  }
  return [make("p", over.length < batch.titles.length ? `${over.length} of ${batch.titles.length} done. Keep Zong open.` : `${done.length} of ${batch.titles.length} originals set.`, "dim"), list];
}
