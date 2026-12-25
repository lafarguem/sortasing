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
import kotlin.coroutines.coroutineContext

private object Whisper {
    init { System.loadLibrary("hear") }

    /** What's sung in `voice` (cpp/hear.cpp). It stops when the first byte of `going`
     * isn't 0, and tells how much is done in the second, out of 100. Null if it couldn't, or was stopped. */
    external fun hear(model: String, voice: ByteBuffer, threads: Int, going: ByteBuffer): ByteArray?
}

/** Listens to a take, or a song's original: its voice is told from the instrument, its pitch and lyrics are read, and it's measured. It
 * takes about two minutes for each one of it, and up to 3 GB of memory: each network goes before the next one comes. It waits for
 * `quiet` now and then. */
class Listener(private val models: Models, private val quiet: suspend () -> Unit) {
    /** Null if there's nothing in it. Its models are to be there. `progress` is told how much is done, from 0 to 1. `more` gets what else
     * is wanted of it. */
    suspend fun listen(recording: File, more: (Listening) -> Unit = {}, progress: (Float) -> Unit): Listened? = withContext(Dispatchers.Default) {
        val playing = playing(recording.path) ?: return@withContext null
        Listening.to(recording.path, playing).use { sound ->
            models.voice.open(THREADS, lean = true).use { network ->
                for (i in 0u until sound.pieces()) {
                    quiet()
                    coroutineContext.ensureActive()
                    sound.separated(i, network.answer(sound.piece(i), 1, 2, PIECE))
                    progress(SEPARATED * (i.toInt() + 1) / sound.pieces().toInt())
                }
            }
            models.pitch.open(THREADS, lean = true).use { network ->
                for (picture in sound.pictures()) {
                    quiet()
                    coroutineContext.ensureActive()
                    sound.read(network.answer(picture, 1, 128, MOMENTS))
                }
            }
            quiet()
            progress(PITCHED)
            sound.finish(lyrics(sound.voice()) { progress(PITCHED + (1 - PITCHED) * it) }).also { more(sound) }
        }
    }

    private suspend fun lyrics(voice: ByteArray, progress: (Float) -> Unit): ByteArray = coroutineScope {
        val samples = ByteBuffer.allocateDirect(voice.size).put(voice)
        val going = ByteBuffer.allocateDirect(2)
        val watching = launch {
            try { while (true) { delay(500); progress(going.get(1) / 100f) } } finally { going.put(0, 1) }
        }
        val said = Whisper.hear(models.lyrics.file.path, samples, THREADS, going)
        ensureActive()
        watching.cancelAndJoin()
        said ?: throw IOException("the lyrics couldn't be read")
    }

    private companion object {
        const val THREADS = 6
        const val SEPARATED = 0.27f  // how much is done by then, as it goes on a OnePlus 13
        const val PITCHED = 0.33f
        const val PIECE = 343_980L
        const val MOMENTS = 6144L
    }
}
