// The Sing, Replay and Tune views. What's done in them is shared with the phone's page (src/zong/shared): here are the songs
// to pick from, and the menus.
"use strict";

const mac = Mac({ at: () => server, gone: "Zong isn't responding. Close it and open it again.",
                  goneMeanwhile: "Zong isn't responding. Close it and open it again.",
                  allow: "Zong can't use the microphone. Allow it in System Settings → Privacy & Security → Microphone" });
const listening = { sing: Microphone("sing", { usual: () => mics.chosen }), tune: Microphone("tune", { usual: () => mics.chosen }) };
const singing = Singing($("sing"), mac, listening.sing, () => showSing(), {
  began() { singingTake = true; sung = null; showSung(); beginTaking(); showTaking(); },
  heard: showLevel,
  ended() { singingTake = false; sung = new Set(session.map((take) => take.id)); showTaking(); },
});
const replaying = Replaying($("replay"), mac, () => show("library"), "Back to the take");
const tuning = Tuning($("tuner"), mac, listening.tune, showTunings);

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
  showListening("sing", singing.relisten, $("sing-mic"), $("s-mic"));
  showListening("tune", tuning.relisten, $("tune-mic"));
};
for (const mic of Object.values(listening)) mic.changed = showListenings;
navigator.mediaDevices?.addEventListener("devicechange", showListenings);

let singable = "";  // what's typed to find one
function fillSingable() {
  const list = $("sing-songs"), known = songs?.filter((song) => song.sung), found = known?.filter((song) => named(song.title, singable));
  $("sing-find").hidden = known?.length === 0;
  if (!known) return list.replaceChildren(...bones(6, "song"));
  list.replaceChildren(...found.map((song) => {
    const row = button("", () => show("sing", { song: song.title }));
    row.append(make("strong", song.title));
    return row;
  }));
  if (!known.length) list.append(make("p", "No songs to sing along to yet. Open a song in the Library and set its reference.", "dim"));
  else if (!found.length) list.append(make("p", "No matches.", "dim"));
}
$("sing-find").append(finder("", (typed) => { singable = typed; fillSingable(); }));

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

/** The songs to sing along to, or one of them: the one being recorded stays. */
function showSing(title) {
  if (singingTake) return;
  sung = null;
  showSung();
  $("sing-list").hidden = Boolean(title);
  $("sing").hidden = !title;
  $("sing-view").scrollTop = 0;
  if (title) return singing.start(title);
  singing.stop();
  fillSingable();
}

function showTunings() {
  const names = tuning.names(), now = tuning.chosen();
  $("tunings").replaceChildren(menu(names[now], () => names.map((name, i) => [name, () => tuning.pick(i), i === now]), { label: "Tuning" }));
}
