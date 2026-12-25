// The Settings view: what `zong init` asks (src/zong/config.py), a line each, saved as soon as it's changed. The
// microphone is picked where it's used.
"use strict";

const settingsView = $("settings-view");
let unfoldedSetting = null;  // the line whose details are shown: "token" or "rating"

const POINTS = [
  ["Pitch against the song's scale", "pitch_best_cents", "pitch_worst_cents", "¢ off"],
  ["Pitch against a reference melody", "melody_best_cents", "melody_worst_cents", "¢ off"],
  ["Timing", "timing_best_percent", "timing_worst_percent", "% tempo wobble"],
];
const FORMATS = { mp3: ["MP3", "about 1.4 MB a minute"], m4a: ["Apple Lossless", "exactly as recorded, about 4 times larger"] };

/** Saves what was changed. What there's to say of it goes under its line. */
let saving = null;  // {settings, line} last sent
function saveSettings(settings, line, move = null) {
  saving = { settings, line };
  answered("Saving…");
  send("save", { settings, move });
}

function answered(text, ...actions) {
  settingsView.querySelector(".answer")?.remove();
  if (!text || !saving?.line.isConnected) return;
  const said = make("div", undefined, "more row wrap answer");
  said.setAttribute("role", "status");
  said.append(make("span", text), ...actions);
  saving.line.append(said);
}

heard.settings = ({ settings, defaults }) => {
  if (settingsView.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;  // being typed in
  const lines = [];
  const line = (...parts) => { const made = option(...parts); lines.push(made); return made; };
  const unfolding = (name, text) => button(text, () => {
    unfoldedSetting = unfoldedSetting === name ? null : name;
    heard.settings({ settings, defaults });
    settingsView.querySelector(".more input")?.focus();
  });

  const folder = line("Library folder", settings.library, button("Change…", async () => {
    const [picked] = await pick("Where should your recordings go?");
    if (picked) saveSettings({ library: picked }, folder);
  }));

  const [format, about] = FORMATS[settings.take_format], kept = make("span", `${format} `);
  kept.append(make("span", about, "dim"));
  const saved = line("Save takes as", kept, menu("Change", () => Object.entries(FORMATS).map(([key, [name, more]]) =>
    [name, () => saveSettings({ take_format: key }, saved), key === settings.take_format, more]), { right: true }));

  const silent = Boolean(localStorage.getItem(opening.SILENT));  // the window's own
  line("Opening sound", silent ? "Off" : "On", button(silent ? "Turn on" : "Turn off", () => {
    if (silent) localStorage.removeItem(opening.SILENT); else localStorage.setItem(opening.SILENT, "1");
    heard.settings({ settings, defaults });
  }));

  const share = settings.pitch_weight_percent;
  const rating = line("How takes are rated", `Pitch ${share}%, timing ${100 - share}%`, unfolding("rating", unfoldedSetting === "rating" ? "Done" : "Adjust…"));
  if (unfoldedSetting === "rating") {
    const more = make("div", undefined, "more"), points = make("form", undefined, "points");
    const number = (key, label) => {
      const input = make("input");
      Object.assign(input, { type: "number", name: key, value: settings[key], min: 0, step: "any", required: true });
      input.setAttribute("aria-label", label);
      return input;
    };
    const all = () => Object.fromEntries([...points.querySelectorAll("input")].map((input) => [input.name, input.valueAsNumber]));
    points.append(make("span"), make("span", "10/10 at", "dim"), make("span", "0/10 at", "dim"), make("span"));
    for (const [name, best, worst, unit] of POINTS) {
      points.append(make("span", name), number(best, `${name}: 10/10 at`), number(worst, `${name}: 0/10 at`), make("span", unit, "dim"));
    }
    points.append(make("span", "Pitch's share of the rating"), number("pitch_weight_percent", "Pitch's share of the rating"),
                  make("span"), make("span", "%, timing the rest", "dim"));
    points.onchange = () => { if (points.checkValidity()) saveSettings(all(), rating); };
    points.onsubmit = (event) => event.preventDefault();
    more.append(points, button("Back to the defaults", () => {
      for (const input of points.querySelectorAll("input")) input.value = defaults[input.name];
      saveSettings(all(), rating);
    }), make("p", "Changing these scores all your takes again, at once.", "dim"));
    rating.append(more);
  }

  const token = line("Genius token", settings.genius_token ? "Saved" : "None: only songs you've recorded are recognized",
    unfolding("token", unfoldedSetting === "token" ? "Cancel" : settings.genius_token ? "Replace" : "Add…"),
    ...(settings.genius_token ? [button("Remove", () => saveSettings({ genius_token: null }, token))] : []));
  if (unfoldedSetting === "token") {
    const more = make("form", undefined, "more"), input = make("input");
    Object.assign(input, { type: "password", autocomplete: "off", placeholder: "Paste it here, and press Return" });
    input.setAttribute("aria-label", "Genius access token");
    more.append(input, make("p", "It lets Zong recognize songs you haven't recorded yet. Create a free API client at "
      + "genius.com/api-clients, then click “Generate Access Token”.", "dim"));
    more.onsubmit = (event) => { event.preventDefault(); if (input.value.trim()) { input.blur(); saveSettings({ genius_token: input.value.trim() }, token); } };
    token.append(more);
  }
  settingsView.replaceChildren(titled("Settings"), ...lines);
};

heard.saved = () => {
  if (saving && "genius_token" in saving.settings) unfoldedSetting = null;
  answered("Saved.");
  send("settings");
};
heard.unsaved = ({ why, moves }) => {
  const again = (move) => () => saveSettings(saving.settings, saving.line, move);
  answered(why, ...(moves ? [button("Move them there", again(true)), button("Leave them", again(false))] : []));
};
