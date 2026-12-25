package io.github.lafarguem.zong.sound

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.zong_core.Window
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.nio.FloatBuffer
import java.security.MessageDigest

/** The neural network that follows a voice's pitch (RMVPE, as on the Mac). It's 345 MB: it's got the first time it's needed,
 * and what's come of it is kept if that's cut short. */
class Tracker(private val folder: File, private val scope: CoroutineScope) {
    private companion object {
        const val LINK = "https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/e6d0c1a17da07c33557852f9dfa2bd44cc75737d/rmvpe.onnx"
        const val BYTES = 361_688_443L
        const val DIGEST = "5370e71ac80af8b4b7c793d27efd51fd8bf962de3a7ede0766dac0befa3660fd"
    }

    /** How much of it is there, from 0 to 1. */
    var got by mutableStateOf(0f); private set
    var failed by mutableStateOf(false); private set
    private val file = folder.resolve("rmvpe.onnx")
    private var getting = false
    private var session: OrtSession? = null

    init { if (file.exists()) got = 1f }

    val bytes get() = folder.walk().filter(File::isFile).sumOf(File::length)

    fun get() {
        if (getting || got == 1f) return
        getting = true
        failed = false
        scope.launch {
            try { withContext(Dispatchers.IO) { download() }; got = 1f } catch (_: IOException) { failed = true } finally { getting = false }
        }
    }

    private fun download() {
        folder.mkdirs()
        val part = folder.resolve("rmvpe.part")
        if (part.length() < BYTES) {
            val connection = URL(LINK).openConnection() as HttpURLConnection
            connection.connectTimeout = 15_000
            connection.readTimeout = 30_000
            val before = part.length()
            if (before > 0) connection.setRequestProperty("Range", "bytes=$before-")
            val goesOn = connection.responseCode == HttpURLConnection.HTTP_PARTIAL
            if (!goesOn && connection.responseCode != HttpURLConnection.HTTP_OK) throw IOException("${connection.responseCode}")
            connection.inputStream.use { from ->
                java.io.FileOutputStream(part, goesOn).use { to ->
                    val chunk = ByteArray(1 shl 16)
                    var all = if (goesOn) before else 0
                    while (true) {
                        val count = from.read(chunk)
                        if (count < 0) break
                        to.write(chunk, 0, count)
                        all += count
                        val share = (all * 200 / BYTES) / 200f
                        if (share != got) got = minOf(share, 0.995f)
                    }
                }
            }
        }
        val digest = MessageDigest.getInstance("SHA-256")
        part.inputStream().use { from -> val chunk = ByteArray(1 shl 20); while (true) { val n = from.read(chunk); if (n < 0) break; digest.update(chunk, 0, n) } }
        if (digest.digest().joinToString("") { "%02x".format(it) } != DIGEST) { part.delete(); throw IOException("it isn't the file expected") }
        part.renameTo(file)
    }

    /** Ready to read, in half a second or so. False if it isn't there. */
    @Synchronized fun load(): Boolean {
        if (session == null && file.exists()) {
            val options = OrtSession.SessionOptions().apply { setIntraOpNumThreads(4) }
            session = OrtEnvironment.getEnvironment().createSession(file.path, options)
        }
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
