// The Sing, Replay and Tune views. What's done in them is shared with the phone's page (src/zong/shared): here are the
// menus, and what becomes of a take sung along.
"use strict";

const mac = Mac({ at: () => server, gone: "Zong isn't responding. Close it and open it again.",
                  goneMeanwhile: "Zong isn't responding. Close it and open it again.",
                  allow: "Zong can't use the microphone. Allow it in System Settings → Privacy & Security → Microphone" });
const listening = { sing: Microphone("sing", { usual: () => mics.chosen }), tune: Microphone("tune", { usual: () => mics.chosen }) };
const singing = Singing($("sing"), mac, listening.sing, leaveSing, "Back to the song", {
  began() { singingTake = true; sung = null; showSung(); beginTaking(); showTaking(); },
  heard: showLevel,
  ended() { singingTake = false; sung = new Set(session.map((take) => take.id)); showTaking(); },
});
const replaying = Replaying($("replay"), mac, () => show("library"), "Back to the take");
const tuning = Tuning($("tuner"), mac, listening.tune, showTunings);

for (const [place, back] of [["sing", "s-stop"], ["replay", "r-stop"]]) {  // at the top left, as everywhere in the window
  $(back).classList.add("back");
  $(place).prepend($(back));
}

/** The menu of a view's microphones, in each of these places. */
async function showListening(use, relisten, ...places) {
  const mic = listening[use], { any, named, now } = await mic.choices(), again = () => showListening(use, relisten, ...places);
  const options = () => (named.length
    ? named.map(({ id, name }) => [name, async () => { mic.pick(id, name); await again(); relisten(); }, id === now])
    : [[USUAL, () => {}, true], ["Others…", async () => { await mic.allow(); again(); }, false]]);
  for (const place of places) {
    place.hidden = !any;
    place.replaceChildren(menu(named.find(({ id }) => id === now)?.name || USUAL, options, { label: "Microphone", right: place.id !== "s-mic" }));
  }
}
const showListenings = () => {
  showListening("sing", singing.relisten, $("s-mic"));
  showListening("tune", tuning.relisten, $("tune-mic"));
};
for (const mic of Object.values(listening)) mic.changed = showListenings;
navigator.mediaDevices?.addEventListener("devicechange", showListenings);

let sung = null;  // the takes there were before the one just sung, until another song is
/** What becomes of the take just sung, under the song. */
function showSung() {
  const take = sung && session.find((one) => one.song === singing.title() && !sung.has(one.id)), place = $("s-take");
  if (!take) return place.replaceChildren();
  if (take.status === "short") {
    const answer = (what) => () => send(what, { take: take.id });
    return place.replaceChildren(make("span", `Keep these ${Math.round(take.seconds)} seconds?`), button("Keep", answer("keep")), button("Discard", answer("discard")));
  }
  if (take.status === "failed") return place.replaceChildren(make("span", take.error, "failed"));
  if (take.status !== "filed") return place.replaceChildren(make("span", "Rating…"), ...(take.status === "filing" ? [progressOf(take)] : []));
  const { song, take: number, overall } = take.result, rated = typeof overall === "number" ? ` · ${overall.toFixed(1)}` : "";
  place.replaceChildren(button(`Take ${number}${rated}`, () => { show("library"); openSong(song); }));
}

/** Sings along to a song: the one being recorded stays. */
function showSing(title) {
  if (singingTake) return;
  sung = null;
  showSung();
  $("sing-view").scrollTop = 0;
  singing.start(title);
}

function leaveSing() {
  const title = singing.title();
  show("library");
  if (wanted !== title) openSong(title);
}

function showTunings() {
  const names = tuning.names(), now = tuning.chosen();
  $("tunings").replaceChildren(menu(names[now], () => names.map((name, i) => [name, () => tuning.pick(i), i === now]), { label: "Tuning" }));
}
