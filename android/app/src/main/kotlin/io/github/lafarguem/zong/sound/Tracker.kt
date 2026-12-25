package io.github.lafarguem.zong.sound

import ai.onnxruntime.OrtSession
import uniffi.zong_core.Window

/** Follows your pitch as you sing. */
class Tracker(private val model: Model) {
    private var session: OrtSession? = null

    /** Ready to read, in half a second or so. False if it isn't there. */
    @Synchronized fun load(): Boolean {
        if (session == null && model.got == 1f) session = model.open(4)
        return session != null
    }

    /** How likely each pitch is, moment by moment. */
    @Synchronized fun read(window: Window): ByteArray? = session?.answer(window.picture, 1, 128, window.moments.toLong())

    /** Gives its memory back. */
    @Synchronized fun unload() { session?.close(); session = null }
}
