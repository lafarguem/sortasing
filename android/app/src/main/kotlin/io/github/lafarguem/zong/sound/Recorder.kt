package io.github.lafarguem.zong.sound

import android.app.Application
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.lafarguem.zong.library.Take
import io.github.lafarguem.zong.library.Takes
import uniffi.zong_core.Wav
import java.util.concurrent.Executors
import kotlin.math.log10
import android.util.Log
import uniffi.zong_core.Failed
import java.io.IOException

/** How loud a take has been, the latest last: what's drawn of it as it's recorded. */
class Loudness {
    private val levels = FloatArray(256)
    var count by mutableIntStateOf(0); private set  // read by what draws it, to be drawn again as it grows

    operator fun get(back: Int): Float = if (back < minOf(count, levels.size)) levels[(count - 1 - back) % levels.size] else 0f

    fun add(level: Float) { levels[count % levels.size] = level; count++ }
}

/** The take being recorded. */
class Recording(val take: Take) {
    val loudness = Loudness()
    var seconds by mutableIntStateOf(0)
}

/** Records takes, one at a time, whatever's on the screen: a RecordingService keeps the app going meanwhile. */
class Recorder(private val app: Application, private val microphone: Microphone, private val takes: Takes) {
    var now by mutableStateOf<Recording?>(null); private set
    var kept: (Take) -> Unit = {}  // told of each take recorded
    var end: () -> Unit = ::stop  // ends a take that can't go on
    var failed by mutableStateOf<String?>(null)  // why the last one couldn't, until it's been read
    private var stopping: () -> Unit = {}
    private val main = Handler(Looper.getMainLooper())

    /** `song`: the one it's sung along to. */
    fun start(song: String? = null) {
        if (now != null) return
        val use = if (song == null) Use.Record else Use.Sing
        val take = try { takes.begin(song, microphone.input(use).name) } catch (error: IOException) { return fail("It couldn't start.", error) }
        val wav = try { Wav.create(takes.file(take).path, RATE.toUInt()) } catch (error: Failed) {
            takes.delete(take.id)
            return fail("It couldn't start.", error)
        }
        val recording = Recording(take)
        var broken = false  // for the thread that writes
        val writing = Executors.newSingleThreadExecutor()  // the file may take its time: the microphone doesn't wait
        var count = 0L
        var energy = 0.0
        var measured = 0
        val listening = microphone.listen(use) { samples, size, _ ->
            val copy = samples.copyOf(size)
            writing.execute {
                if (!broken) try { wav.write(copy.asList()) } catch (error: Failed) {
                    broken = true
                    main.post { fail("It ended there. What came before is kept.", error); end() }
                }
            }
            for (x in copy) energy += x * x
            measured += size
            count += size
            if (measured >= RATE / 20) {
                val level = ((10 * log10(energy / measured + 1e-12) + 55) / 50).coerceIn(0.0, 1.0).toFloat()
                val seconds = (count / RATE).toInt()
                energy = 0.0
                measured = 0
                main.post { recording.loudness.add(level); recording.seconds = seconds }
            }
        }
        stopping = {
            listening.close()
            writing.execute {
                try { wav.finish() } catch (error: Failed) { Log.w("zong", "a recording couldn't be finished", error) }  // takes.end() mends it
                main.post { takes.end(take)?.let(kept) }
            }
            writing.shutdown()
        }
        now = recording
        app.startForegroundService(Intent(app, RecordingService::class.java))
    }

    private fun fail(what: String, error: Exception) {
        Log.w("zong", "a take couldn't be recorded", error)
        failed = "$what This phone's storage may be full."
    }

    fun stop() {
        if (now == null) return
        now = null
        stopping()
        app.stopService(Intent(app, RecordingService::class.java))
    }
}
