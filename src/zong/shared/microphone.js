// The microphone listened to. Recording from the phone, singing along and tuning each have their own, kept for next time.
"use strict";

/** `use`: what it's for. Until one is picked, it's the one picked before each had its own, or else the one called what
 * `usual()` says (the one the window records from), or the browser's default. `changed`: told of what's to be shown again. */
function Microphone(use, { usual = () => null } = {}) {
  // Music, not a phone call: no noise suppression, echo cancellation or automatic gain, which smear notes.
  const MUSIC = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };
  const wanted = () => kept(`zong-mic-${use}`) ?? kept("zong-mic");
  const ask = (id) => navigator.mediaDevices.getUserMedia({ audio: id ? { ...MUSIC, deviceId: { exact: id } } : MUSIC });
  const inputs = async () => {
    try { return (await navigator.mediaDevices.enumerateDevices()).filter((device) => device.kind === "audioinput"); }
    catch (_) { return []; }  // none to pick from
  };
  const release = (stream) => stream.getTracks().forEach((track) => track.stop());
  const keepIt = (id, name) => { keep(`zong-mic-${use}`, id); keep(`zong-mic-${use}-name`, name); };
  let track = null;  // what's listened to now

  // The one called that instead of the one found, if it's there.
  async function called(name, found) {
    const same = name && (await inputs()).find((device) => device.label === name);
    if (!same) return found;
    keepIt(same.deviceId, name);
    if (found.getAudioTracks()[0].label === name) return found;
    release(found);
    return ask(same.deviceId);
  }

  const mic = {
    changed: () => {},
    release,
    /** The one picked, or the usual one if it's gone (a headset put away): it's gone back to once it's there again. */
    async open() {
      const id = wanted(), name = kept(`zong-mic-${use}-name`);
      let found;
      try {
        found = await ask(id);
        if (id === null) found = await called(usual(), found);
      } catch (error) {
        if (!id || !["OverconstrainedError", "NotFoundError"].includes(error.name)) throw error;
        found = await called(name, await ask(null));  // the browser may have given it another id since
      }
      track = found.getAudioTracks()[0];
      mic.changed();
      return found;
    },
    /** Those there are, and the one it is. A browser only names them once a microphone is allowed: until then, none are. */
    async choices() {
      const all = await inputs(), named = all.filter((input) => input.deviceId && input.label);
      const live = track?.readyState === "live" ? track.getSettings?.().deviceId : null;
      const now = [live, wanted()].find((id) => named.some((input) => input.deviceId === id))
        ?? (wanted() === null ? named.find((input) => input.label === usual())?.deviceId : undefined) ?? named[0]?.deviceId;
      return { any: all.length > 0, named: named.map((input) => ({ id: input.deviceId, name: input.label })), now };
    },
    pick: keepIt,
    /** What the one listened to now is called. */
    name: () => track?.label,
    /** Asks for one, only so that the browser names them. */
    async allow() {
      try { release(await navigator.mediaDevices.getUserMedia({ audio: true })); } catch (_) { /* still unnamed */ }
    },
  };
  return mic;
}

/** Gives `heard` what a microphone hears as it comes, with the time it was heard on the context's clock: what to connect
 * another to instead. */
async function tap(context, stream, heard) {
  let node;
  if (context.audioWorklet) {
    const code = `registerProcessor("tap", class extends AudioWorkletProcessor {
      process(inputs) { if (inputs[0][0]) this.port.postMessage({ samples: inputs[0][0].slice(0), time: currentTime });
                        return true; } });`;
    await context.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "text/javascript" })));
    node = new AudioWorkletNode(context, "tap");
    node.port.onmessage = (event) => heard(event.data.samples, event.data.time);
  } else {
    node = context.createScriptProcessor(1024, 1, 1);
    node.onaudioprocess = (event) => heard(event.inputBuffer.getChannelData(0).slice(0), context.currentTime - 1024 / context.sampleRate);
  }
  const silent = context.createGain();
  silent.gain.value = 0;
  node.connect(silent).connect(context.destination);  // it only runs when connected
  let source = context.createMediaStreamSource(stream);
  source.connect(node);
  return (another) => {
    source.disconnect();
    source = context.createMediaStreamSource(another);
    source.connect(node);
  };
}
