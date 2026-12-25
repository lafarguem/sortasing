package io.github.lafarguem.zong.sound

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.zong_core.Course
import uniffi.zong_core.Listened
import uniffi.zong_core.Listening
import uniffi.zong_core.playing
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.ceil

private object Whisper {
    init { System.loadLibrary("hear") }

    /** What's sung in `voice` (cpp/hear.cpp). It stops when `going`'s first
     * number (an int) isn't 0, and tells how much is done, from 0 to 1, in the second (a float). Null if it couldn't, or was stopped. */
    external fun hear(model: String, voice: ByteBuffer, threads: Int, going: ByteBuffer): ByteArray?
}

/** One of the steps of `course` (core/src/course.rs), which takes so many seconds: how far it all is is told as it goes. `part` is how
 * far the step is, from 0 to 1, if it can say. */
private suspend fun <T> Course.step(seconds: Double, tell: (Float) -> Unit, part: (() -> Float)? = null, what: suspend () -> T): T = coroutineScope {
    val telling = launch {
        while (true) {
            delay(500)
            part?.let { at(seconds, it().toDouble()) }
            tell(told(seconds).toFloat())
        }
    }
    try { what() } finally { telling.cancelAndJoin() }.also { tell(over(seconds).toFloat()) }
}

/** Listens to a take, or a song's original: its voice is told from the instrument, its pitch and lyrics are read, and it's measured. It
 * takes about two minutes for each one of it, and up to 3 GB of memory: each network goes before the next one comes. It waits for
 * `quiet` now and then. */
class Listener(private val models: Models, private val quiet: suspend () -> Unit) {
    /** Null if there's nothing in it. Its models are to be there. `progress` is told how much is done, from 0 to 1. `more` gets what else
     * is wanted of it. */
    suspend fun listen(recording: File, more: ((Listening) -> Unit)? = null, progress: (Float) -> Unit): Listened? = withContext(Dispatchers.Default) {
        val playing = playing(recording.path) ?: return@withContext null
        Listening.to(recording.path, playing).use { sound ->
            val pictures = sound.pictures()
            val seconds = sound.seconds()
            val hearing = LYRICS * ceil(seconds / SPAN)
            val rest = seconds * if (more == null) MEASURED else MEASURED + MORE
            val course = Course.of(OPENED + SEPARATED * sound.pieces().toInt() + READ * pictures.size + hearing + rest)
            models.voice.open(THREADS, lean = true).use { network ->
                course.over(OPENED)
                for (i in 0u until sound.pieces()) {
                    quiet()
                    course.step(SEPARATED, progress) { sound.separated(i, network.answer(sound.piece(i), 1, 2, PIECE)) }
                }
            }
            models.pitch.open(THREADS, lean = true).use { network ->
                for (picture in pictures) {
                    quiet()
                    course.step(READ, progress) { sound.read(network.answer(picture, 1, 128, MOMENTS)) }
                }
            }
            quiet()
            val going = ByteBuffer.allocateDirect(8).order(ByteOrder.nativeOrder())
            val said = course.step(hearing, progress, { going.getFloat(4) }) { lyrics(sound.voice(), going) }
            course.step(rest, progress) { sound.finish(said).also { more?.invoke(sound) } }
        }
    }

    private suspend fun lyrics(voice: ByteArray, going: ByteBuffer): ByteArray = coroutineScope {
        val samples = ByteBuffer.allocateDirect(voice.size).put(voice)
        val watching = launch { try { awaitCancellation() } finally { going.putInt(0, 1) } }  // stops it if this is
        val said = Whisper.hear(models.lyrics.file.path, samples, THREADS, going)
        ensureActive()
        watching.cancelAndJoin()
        said ?: throw IOException("the lyrics couldn't be read")
    }

    private companion object {
        const val THREADS = 6
        const val SPAN = 30  // seconds the lyrics are heard at a time
        // How many seconds each step takes, on a OnePlus 13…
        const val OPENED = 3.6
        const val SEPARATED = 4.4  // a piece
        const val READ = 3.7  // a picture
        const val LYRICS = 29.5  // a span
        const val MEASURED = 0.04  // …and for each second of the recording
        const val MORE = 0.05
        const val PIECE = 343_980L
        const val MOMENTS = 6144L
    }
}
