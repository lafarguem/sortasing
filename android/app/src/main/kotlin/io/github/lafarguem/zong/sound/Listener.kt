package io.github.lafarguem.zong.sound

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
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

/** How far listening is. What it does is timed in the seconds it takes on a OnePlus 13, `whole` in all: how fast it really goes tells
 * how far each step is until it's over. */
private class Course(private val whole: Float, private val tell: (Float) -> Unit) {
    private val began = System.nanoTime()
    private var over = 0f  // seconds, of `whole`

    fun within(step: Float, share: Float) = tell((over + step * share) / whole)

    /** Something that can't say how far it is. */
    suspend fun <T> step(seconds: Float, what: suspend () -> T): T = coroutineScope {
        val from = System.nanoTime()
        val pace = if (over > 0) (from - began) / 1e9f / over else 1f
        val watching = launch { while (true) { delay(OFTEN); within(seconds, ((System.nanoTime() - from) / 1e9f / pace / seconds).coerceAtMost(0.98f)) } }
        try { what() } finally { watching.cancelAndJoin(); did(seconds) }
    }

    fun did(seconds: Float) { over += seconds; within(0f, 0f) }

    companion object { const val OFTEN = 500L }  // ms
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
            val seconds = sound.seconds().toFloat()
            val hearing = LYRICS * ceil(seconds / SPAN)
            val rest = seconds * if (more == null) MEASURED else MEASURED + MORE
            val course = Course(OPENED + SEPARATED * sound.pieces().toInt() + READ * pictures.size + hearing + rest, progress)
            models.voice.open(THREADS, lean = true).use { network ->
                course.did(OPENED)
                for (i in 0u until sound.pieces()) {
                    quiet()
                    course.step(SEPARATED) { sound.separated(i, network.answer(sound.piece(i), 1, 2, PIECE)) }
                }
            }
            models.pitch.open(THREADS, lean = true).use { network ->
                for (picture in pictures) {
                    quiet()
                    course.step(READ) { sound.read(network.answer(picture, 1, 128, MOMENTS)) }
                }
            }
            quiet()
            val said = lyrics(sound.voice()) { course.within(hearing, it) }
            course.did(hearing)
            course.step(rest) { sound.finish(said).also { more?.invoke(sound) } }
        }
    }

    private suspend fun lyrics(voice: ByteArray, progress: (Float) -> Unit): ByteArray = coroutineScope {
        val samples = ByteBuffer.allocateDirect(voice.size).put(voice)
        val going = ByteBuffer.allocateDirect(8).order(ByteOrder.nativeOrder())
        val watching = launch {
            try { while (true) { delay(Course.OFTEN); progress(going.getFloat(4)) } } finally { going.putInt(0, 1) }
        }
        val said = Whisper.hear(models.lyrics.file.path, samples, THREADS, going)
        ensureActive()
        watching.cancelAndJoin()
        said ?: throw IOException("the lyrics couldn't be read")
    }

    private companion object {
        const val THREADS = 6
        const val SPAN = 30  // seconds the lyrics are heard at a time
        // How many seconds each step takes, on a OnePlus 13…
        const val OPENED = 3.6f
        const val SEPARATED = 4.4f  // a piece
        const val READ = 3.7f  // a picture
        const val LYRICS = 29.5f  // a span
        const val MEASURED = 0.04f  // …and for each second of the recording
        const val MORE = 0.05f
        const val PIECE = 343_980L
        const val MOMENTS = 6144L
    }
}
