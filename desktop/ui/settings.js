// The Settings view: what `zong init` asks (src/zong/config.py), a line each, saved as soon as it's changed. The
// microphone is picked where it's used.
"use strict";

const settingsView = $("settings-view");
let tokenDialog = null;  // open while one is given

const POINTS = [
  ["Pitch, on the scale", "pitch_best_cents", "pitch_worst_cents", "cents off"],
  ["Pitch, on the melody", "melody_best_cents", "melody_worst_cents", "cents off"],
  ["Timing", "timing_best_percent", "timing_worst_percent", "% tempo drift"],
];
const FORMATS = { mp3: ["MP3", "about 1.4 MB a minute"], m4a: ["Apple Lossless", "lossless, about 4 times larger"] };

/** Saves what was changed. What there's to say of it goes under it: at the end of its `line`, or of its dialog. */
let saving = null;  // {settings, line} last sent
function saveSettings(settings, line, move = null) {
  saving = { settings, line };
  answered("Saving…");
  send("save", { settings, move });
}

function answered(text, ...actions) {
  document.querySelector(".answer")?.remove();
  if (!text || !saving?.line.isConnected) return;
  const said = make("div", undefined, "more row wrap answer");
  said.setAttribute("role", "status");
  said.append(make("span", text), ...actions);
  saving.line.append(said);
}

heard.settings = ({ settings, defaults }) => {
  const lines = [];
  const line = (...parts) => { const made = option(...parts); lines.push(made); return made; };
  const folder = line("Library folder", settings.library, button("Change…", async () => {
    const [picked] = await pick("Choose a folder for your recordings");
    if (picked) saveSettings({ library: picked }, folder);
  }));

  const [format, about] = FORMATS[settings.take_format], kept = make("span", `${format} `);
  kept.append(make("span", about, "dim"));
  const saved = line("Recording format", kept, menu("Change", () => Object.entries(FORMATS).map(([key, [name, more]]) =>
    [name, () => saveSettings({ take_format: key }, saved), key === settings.take_format, more]), { right: true }));

  const silent = Boolean(localStorage.getItem(opening.SILENT));  // the window's own
  line("Opening sound", silent ? "Off" : "On", button(silent ? "Turn on" : "Turn off", () => {
    if (silent) localStorage.removeItem(opening.SILENT); else localStorage.setItem(opening.SILENT, "1");
    heard.settings({ settings, defaults });
  }));

  const share = settings.pitch_weight_percent;
  line("Ratings", `Pitch ${share}%, timing ${100 - share}%`, button("Adjust…", () => adjustRatings(settings, defaults)));

  const token = line("Genius token", settings.genius_token ? "Saved" : "Not set", button(settings.genius_token ? "Replace…" : "Add…", askToken),
    ...(settings.genius_token ? [button("Remove", () => saveSettings({ genius_token: null }, token))] : []));
  line("Licenses", "Zong and what it's made with", button("Open", () => invoke("open_licenses").catch((why) => refuse(String(why)))));
  settingsView.replaceChildren(titled("Settings"), ...lines);
};

/** What scores 10, what scores 0, and how much each part counts. */
function adjustRatings(settings, defaults) {
  const points = make("form", undefined, "points");
  const number = (key, label) => {
    const input = make("input");
    Object.assign(input, { type: "number", name: key, value: settings[key], min: 0, step: "any", required: true });
    input.setAttribute("aria-label", label);
    return input;
  };
  const named = (name, unit) => { const label = make("span", name); label.append(make("small", unit, "dim")); return label; };
  points.append(make("span"), make("span", "10/10 at", "dim"), make("span", "0/10 at", "dim"));
  for (const [name, best, worst, unit] of POINTS) {
    points.append(named(name, unit), number(best, `${name}: 10/10 at`), number(worst, `${name}: 0/10 at`));
  }
  points.append(named("Weight of pitch", "%, the rest is timing"), make("span"), number("pitch_weight_percent", "Weight of pitch"));
  const inputs = [...points.querySelectorAll("input")];
  const save = () => saveSettings(Object.fromEntries(inputs.map((input) => [input.name, input.valueAsNumber])), dialog);
  points.onchange = () => { if (points.checkValidity()) save(); };
  points.onsubmit = (event) => event.preventDefault();
  const dialog = openDialog("Ratings", points, button("Restore defaults", () => {
    for (const input of inputs) input.value = defaults[input.name];
    save();
  }));
}

function askToken() {
  const form = make("form"), input = make("input");
  Object.assign(input, { type: "password", autocomplete: "off", autofocus: true, placeholder: "Paste your token" });
  input.setAttribute("aria-label", "Genius access token");
  form.append(input, make("span", "Recognizes songs you haven't recorded yet. Get a free token at genius.com/api-clients.", "dim"), make("button", "Save", "main"));
  form.onsubmit = (event) => { event.preventDefault(); if (input.value.trim()) saveSettings({ genius_token: input.value.trim() }, tokenDialog); };
  tokenDialog = openDialog("Genius token", form);
}

heard.saved = () => {
  if (saving && saving.line === tokenDialog) tokenDialog.close();
  answered("Saved.");
  send("settings");
};
heard.unsaved = ({ why, moves }) => {
  const again = (move) => () => saveSettings(saving.settings, saving.line, move);
  answered(why, ...(moves ? [button("Move them", again(true)), button("Leave them", again(false))] : []));
};
