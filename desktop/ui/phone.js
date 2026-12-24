// The Phone view: the page to record from your phone (src/woodshed/phone.py), which this app puts up on your Wi-Fi.
"use strict";

heard.phone = ({ on, links, code, why }) => {
  const parts = [make("h1", "On your phone"), make("p", "Record on your phone: each take comes here and is filed, and the "
    + "phone shows how it rated. It has your library, singing along, replaying and the tuner too.", "dim")];
  if (why) parts.push(make("p", why, "failed"));
  if (on) {
    const size = code.length, picture = drawn("svg", { viewBox: `0 0 ${size} ${size}`, class: "code", role: "img",
      "aria-label": "QR code of the link", "shape-rendering": "crispEdges" });
    picture.append(drawn("path", { fill: "#000", d: code.flatMap((row, y) => [...row].map((dark, x) =>
      (dark === "1" ? `M${x} ${y}h1v1h-1z` : ""))).join("") }));
    const list = make("ul", undefined, "links");
    for (const link of links) list.append(make("li", link));
    parts.push(picture, make("p", "Scan this with your phone, on the same Wi-Fi as this Mac. Or type one of these links; "
      + "the one ending in .local keeps working when the Mac's address changes, if your phone can open it:", "dim"), list,
      make("p", "Your phone warns that the connection isn't private, as the page uses a certificate of Woodshed's own: go on "
        + "anyway. If macOS asks whether to accept incoming connections, allow them. Whoever has the link can use the page, "
        + "so keep it to yourself.", "dim"),
      button("Turn it off", () => send("phone", { on: false })),
      make("p", "It's up whenever Woodshed is open and the Mac awake.", "dim"));
  } else parts.push(button(why ? "Try again" : "Turn it on", () => send("phone", { on: true })));
  $("phone-view").replaceChildren(...parts);
};
