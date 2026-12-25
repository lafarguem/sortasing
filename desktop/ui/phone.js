// The Phone view: the page to record from your phone (src/zong/phone.py), which this app puts up on your Wi-Fi.
"use strict";

heard.phone = ({ on, links, code, why }) => {
  const box = make("div", undefined, "phone"), text = make("div"), row = make("div", undefined, "row wrap");
  text.append(titled("On your phone"));
  if (why) text.append(make("p", why, "failed"));
  const what = "Takes you record on the phone are filed here. Your library, singing along, replaying and the tuner are there too.";
  if (on) {
    const copy = button("Copy the link", async () => {
      try { await navigator.clipboard.writeText(links[0]); copy.textContent = "Copied"; } catch (_) { toast(links[0]); }
    });
    row.append(copy, button("Turn it off", () => send("phone", { on: false })));
    text.append(make("p", "Scan this on the same Wi-Fi as your Mac.", "said"), make("p", what, "dim"),
      make("p", "Your phone will warn that the connection isn't private, as the page has a certificate of its own: go on anyway. If "
        + "macOS asks whether to accept incoming connections, allow them. Whoever has the link can use the page. It's up whenever "
        + "Zong is open and the Mac awake.", "dim"), row);
    const size = code.length, picture = drawn("svg", { viewBox: `0 0 ${size} ${size}`, class: "code", role: "img",
      "aria-label": "QR code of the link", "shape-rendering": "crispEdges" });
    picture.append(drawn("path", { fill: "#000", d: code.flatMap((line, y) => [...line].map((dark, x) =>
      (dark === "1" ? `M${x} ${y}h1v1h-1z` : ""))).join("") }));
    box.append(text, picture);
  } else {
    row.append(main(why ? "Try again" : "Turn it on", () => send("phone", { on: true })));
    text.append(make("p", "Record on your phone, from anywhere on your Wi-Fi.", "said"), make("p", what, "dim"), row);
    box.append(text);
  }
  $("phone-view").replaceChildren(box);
};
