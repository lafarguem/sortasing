// The Phone view: the code that pairs the phone app, and opens the page to record from a phone's browser. This app puts
// up on your Wi-Fi what both need (src/zong/phone.py).
"use strict";

heard.phone = ({ on, links, code, why }) => {
  const box = make("div", undefined, "phone"), text = make("div"), row = make("div", undefined, "row wrap");
  text.append(titled("Your phone"));
  if (why) text.append(make("p", why, "failed"));
  if (on) {
    const copy = button("Copy link", async () => {
      try { await navigator.clipboard.writeText(links[0]); copy.textContent = "Copied"; } catch (_) { toast(links[0]); }
    });
    row.append(copy, button("Turn off", () => send("phone", { on: false })));
    text.append(way("With the Zong app", "In its Settings, tap Pair and scan the code."),
      way("Without the app", "Scan the code with your camera. Your browser will warn that the connection isn't private: continue anyway."),
      make("p", "Your phone needs to be on the same Wi-Fi. Don't share the code: it gives access to your library.", "dim"), row);
    const size = code.length, picture = drawn("svg", { viewBox: `0 0 ${size} ${size}`, class: "code", role: "img",
      "aria-label": "QR code for your phone", "shape-rendering": "crispEdges" });
    picture.append(drawn("path", { fill: "#000", d: code.flatMap((line, y) => [...line].map((dark, x) =>
      (dark === "1" ? `M${x} ${y}h1v1h-1z` : ""))).join("") }));
    box.append(text, picture);
  } else {
    row.append(main(why ? "Try again" : "Turn on", () => send("phone", { on: true })));
    text.append(make("p", "Pair the Zong app, or record from your phone's browser.", "dim"), row);
    box.append(text);
  }
  $("phone-view").replaceChildren(box);
};

/** One of the ways to use the code. */
function way(name, how) {
  const said = make("p");
  said.append(make("strong", name), make("br"), how);
  return said;
}
