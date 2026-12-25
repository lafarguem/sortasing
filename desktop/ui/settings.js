// The Settings view: what `zong init` asks (src/zong/config.py).
"use strict";

const settingsView = $("settings-view");
let folder = null;  // the library picked
let edited = false;  // whether something was changed and not saved: coming back to this view keeps it

const POINTS = [
  ["Pitch against the song's scale", "pitch_best_cents", "pitch_worst_cents", "¢ off"],
  ["Pitch against a reference melody", "melody_best_cents", "melody_worst_cents", "¢ off"],
  ["Timing", "timing_best_percent", "timing_worst_percent", "% tempo wobble"],
];

heard.settings = ({ settings, defaults, microphones }) => {
  if (edited && settingsView.firstChild) return;
  folder = settings.library;
  const form = make("form", undefined, "settings");
  const section = (name, ...parts) => {
    const box = make("fieldset");
    box.append(make("legend", name), ...parts);
    form.append(box);
  };
  const number = (key, label) => {
    const input = make("input");
    Object.assign(input, { type: "number", name: key, value: settings[key], min: 0, step: "any", required: true });
    input.setAttribute("aria-label", label);
    return input;
  };
  const select = (name, options, chosen, label) => {
    const made = make("select");
    made.name = name;
    made.setAttribute("aria-label", label);
    for (const [value, text] of options) made.append(new Option(text, value, false, value === chosen));
    return made;
  };

  const where = make("div", undefined, "row"), shown = make("span", folder, "path");
  where.append(shown, button("Change…", async () => {
    const [picked] = await pick("Where should your recordings go?");
    if (picked) { folder = picked; shown.textContent = picked; saveSettings(); }  // at once: that's what picking it means
  }));
  section("Library folder", where);
  section("Save takes as", select("take_format", [["mp3", "MP3: about 1.4 MB a minute"],
    ["m4a", "Apple Lossless: exactly as recorded, about 4 times larger"]], settings.take_format, "Save takes as"));
  const known = microphones.map(({ name, note }) => [name, note ? `${name} (${note})` : name]);
  if (settings.device && !microphones.some(({ name }) => name === settings.device)) known.unshift([settings.device, `${settings.device} (not connected)`]);
  section("Microphone", select("device", [["", "The Mac's usual one"], ...known], settings.device || "", "Microphone"));

  const token = make("input");
  Object.assign(token, { type: "password", name: "genius_token", autocomplete: "off",
                         placeholder: settings.genius_token ? "Saved. Paste another to replace it" : "Paste it here" });
  token.setAttribute("aria-label", "Genius access token");
  const forget = make("label"), box = make("input");
  Object.assign(box, { type: "checkbox", name: "forget" });
  forget.append(box, " Remove the saved token");
  section("Genius access token (optional)", make("p", "It lets Zong recognize songs you haven't recorded yet. Create a free "
    + "API client at genius.com/api-clients, then click “Generate Access Token”.", "dim"), token, ...(settings.genius_token ? [forget] : []));

  const points = make("div", undefined, "points");
  points.append(make("span"), make("span", "10/10 at", "dim"), make("span", "0/10 at", "dim"), make("span"));
  for (const [name, best, worst, unit] of POINTS) {
    points.append(make("span", name), number(best, `${name}: 10/10 at`), number(worst, `${name}: 0/10 at`), make("span", unit, "dim"));
  }
  points.append(make("span", "Pitch's share of the rating"), number("pitch_weight_percent", "Pitch's share of the rating"),
                make("span"), make("span", "%, timing the rest", "dim"));
  section("How takes are rated", make("p", "Changing these scores all your takes again, at once.", "dim"), points,
    button("Back to the defaults", () => { for (const input of points.querySelectorAll("input")) input.value = defaults[input.name]; edited = true; }));

  const heard = make("label"), loud = make("input");  // the window's own, saved at once
  loud.type = "checkbox";
  loud.checked = !localStorage.getItem(opening.SILENT);
  loud.oninput = (event) => {
    event.stopPropagation();
    if (loud.checked) localStorage.removeItem(opening.SILENT); else localStorage.setItem(opening.SILENT, "1");
  };
  heard.append(loud, " Play the zong");
  section("When Zong opens", heard);

  const said = make("p", "", "said"), save = make("button", "Save", "main");
  said.id = "said";
  form.append(said, save);
  form.onsubmit = (event) => { event.preventDefault(); saveSettings(); };
  form.oninput = () => { edited = true; };
  settingsView.replaceChildren(form);
};

function saveSettings(move = null) {
  const form = settingsView.querySelector("form"), changed = { library: folder };
  for (const input of form.elements) {
    if (!input.name || input.name === "forget" || (input.name === "genius_token" && !input.value.trim())) continue;
    changed[input.name] = input.type === "number" ? input.valueAsNumber : input.value.trim() || null;
  }
  if (form.elements.forget?.checked) changed.genius_token = null;
  $("said").textContent = "Saving…";
  send("save", { settings: changed, move });
}

heard.saved = () => { edited = false; send("settings"); toast("Saved."); };
heard.unsaved = ({ why, moves }) => {
  if (!$("said")) return;
  $("said").textContent = `${why} `;
  if (moves) $("said").append(button("Move them there", () => saveSettings(true)), " ", button("Leave them", () => saveSettings(false)));
};
