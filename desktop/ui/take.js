// A take of the song shown, in a panel beside it: how it rated, and what plays it.
"use strict";

const panel = $("take-panel"), inside = panel.firstElementChild;
let held = null;  // the file of the take in the panel: its number changes when one before it is deleted
let drawnTake = "";  // what the panel shows, to leave it as it is, playing or not, while that's still so

const player = () => panel.querySelector("audio");

function openTake(file) {
  held = file;
  showTake();
  library.querySelector(".take.open")?.scrollIntoView({ block: "nearest" });
}

function closeTake() {
  held = null;
  showTake();
}

/** The take held, if the song still has it. */
function showTake() {
  const take = opened && !onOriginal && opened.takes.find((one) => one.file === held);
  for (const row of library.querySelectorAll(".take")) row.classList.toggle("open", row.dataset.file === take?.file);
  panel.parentElement.classList.toggle("open", Boolean(take));
  panel.inert = !take;
  if (!take) {  // it stays as it was while it closes
    player()?.pause();
    drawnTake = "";
    return;
  }
  const replayed = Boolean(opened.original?.replayed), all = JSON.stringify([opened.title, take, replayed]);
  if (all === drawnTake) return;
  player()?.pause();
  drawnTake = all;
  inside.replaceChildren(...takeShown(opened.title, take, replayed));
  inside.scrollTop = 0;
}

function takeShown(title, take, replayed) {
  const top = make("header", undefined, "row"), name = make("div", undefined, "grow"), close = button("", closeTake);
  close.className = "close-panel";
  close.setAttribute("aria-label", "Close");
  name.append(make("h2", `Take ${take.number}`), make("p", take.sung_along ? `${take.recorded} · sung along` : take.recorded, "dim"));
  top.append(name, close);

  const listen = make("div", undefined, "listen");
  listen.append(playButton(() => playTake(take.file)));
  const { player: sound, bar } = playback(take.path, listen, `take ${take.number}`);
  const row = library.querySelector(`.take[data-file="${CSS.escape(take.file)}"]`);
  for (const what of ["play", "pause"]) sound.addEventListener(what, () => row?.classList.toggle("playing", !sound.paused));
  sound.addEventListener("pause", () => setTimeout(catchUp, 0));
  listen.append(sound, bar);

  const parts = [top, ...scored(take), listen];
  for (const note of take.notes) parts.push(make("p", note, "dim"));
  for (const part of [...lines(WORK_ON, take.furthest, "far"), ...lines(SPOT_ON, take.closest, "close")]) {
    if (part.tagName === "UL") playedFrom(part, sound);
    parts.push(part);
  }
  const more = make("div", undefined, "row wrap");
  if (replayed) more.append(button("Replay over the melody", () => show("replay", { song: title, take: take.number })));
  more.append(twice("Delete", "Really delete?", () => {
    closeTake();
    send("delete-take", { title, file: take.file });
  }));
  return [...parts, more];
}

function scored(take) {
  const rated = Object.entries(MEASURES).filter(([key]) => typeof take[key] === "number");
  if (!rated.length) return [make("p", take.rated ? "Couldn't be rated." : "Not rated yet.", "dim")];
  const row = make("div", undefined, "scores");
  for (const [key, name] of rated) {
    const one = make("div", undefined, key === "overall" ? "overall" : "");
    one.append(make("strong", take[key].toFixed(1)), ...(key === "overall" ? [] : [make("span", name, "dim")]));
    row.append(one);
  }
  return [row];
}

/** Each of these lines plays the take from where it's sung. */
function playedFrom(list, sound) {
  for (const item of list.children) {
    const [minutes, seconds] = item.firstChild.textContent.split(" ")[0].split(":").map(Number);
    item.title = "Play from here";
    item.classList.add("heard");
    item.onclick = () => { sound.currentTime = Math.max(0, minutes * 60 + seconds - 1); hear(sound); };
  }
}

/** Plays a take, or pauses it. */
function playTake(file) {
  if (held !== file) openTake(file);
  if (player().paused) hear(player()); else player().pause();
}

document.addEventListener("keydown", (event) => {
  if (panel.inert || view !== "library" || event.defaultPrevented || event.target.closest("input, .menu")) return;
  const step = { ArrowUp: 1, ArrowDown: -1 }[event.key], { takes } = opened;  // the latest is at the top
  if (step) {
    openTake((takes[takes.findIndex((take) => take.file === held) + step] || { file: held }).file);
    library.querySelector(".takes").classList.add("by-keys");  // the pointer, left on a take, doesn't say which
    library.querySelector(".take.open > button:last-child").focus({ preventScroll: true });
  } else if (event.key === "Escape") closeTake(); else return;
  event.preventDefault();
});
