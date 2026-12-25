package io.github.lafarguem.zong.sound

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import uniffi.zong_core.Window
import java.nio.FloatBuffer

/** Follows your pitch as you sing. */
class Tracker(private val model: Model) {
    private var session: OrtSession? = null

    /** Ready to read, in half a second or so. False if it isn't there. */
    @Synchronized fun load(): Boolean {
        if (session == null && model.got == 1f) session = model.open(4)
        return session != null
    }

    /** How likely each pitch is, moment by moment. */
    @Synchronized fun read(window: Window): FloatArray? {
        val session = session ?: return null
        val shape = longArrayOf(1, 128, window.moments.toLong())
        return OnnxTensor.createTensor(OrtEnvironment.getEnvironment(), FloatBuffer.wrap(window.picture.toFloatArray()), shape).use { picture ->
            session.run(mapOf(session.inputNames.first() to picture)).use { answer ->
                (answer[0] as OnnxTensor).floatBuffer.let { FloatArray(it.remaining()).also(it::get) }
            }
        }
    }

    /** Gives its memory back. */
    @Synchronized fun unload() { session?.close(); session = null }
}
