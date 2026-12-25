package io.github.lafarguem.zong.sound

import android.content.SharedPreferences
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import uniffi.zong_core.Tuned
import uniffi.zong_core.Tuning
import uniffi.zong_core.tuned
import uniffi.zong_core.tunerLimits
import uniffi.zong_core.tunings

private val LISTEN = (tunerLimits().seconds * RATE).toInt()  // the latest sound, that's read
private const val EVERY = RATE / 20
private const val KEEP_NS = 1_000_000_000L  // a reading is shown this long once the string has died away

/** Tells which string is plucked, and how far from its note. */
class Tuner(private val microphone: Microphone, private val settings: SharedPreferences) {
    val all = tunings()
    var tuning by mutableStateOf(all.find { it.name == settings.getString("tuning", null) } ?: all[0]); private set
    var only by mutableStateOf<Int?>(null)  // the string picked, if one is
    var reading by mutableStateOf<Tuned?>(null); private set
    private var listening: AutoCloseable? = null
    private val main = Handler(Looper.getMainLooper())

    fun choose(tuning: Tuning) {
        this.tuning = tuning
        only = null
        reading = null
        settings.edit { putString("tuning", tuning.name) }
    }

    fun start() {
        if (listening != null) return
        val latest = FloatArray(LISTEN)
        var count = 0
        var unread = 0
        var readAt = 0L
        listening = microphone.listen(Use.Tune) { samples, size, _ ->
            latest.copyInto(latest, 0, size)
            samples.copyInto(latest, LISTEN - size, 0, size)
            count += size
            unread += size
            if (count >= LISTEN && unread >= EVERY) {
                unread = 0
                val found = tuned(latest.bytes(), RATE.toUInt(), tuning, only?.toUInt())
                val now = System.nanoTime()
                if (found != null) readAt = now
                if (found != null || now - readAt > KEEP_NS) main.post { if (listening != null) reading = found }
            }
        }
    }

    fun stop() {
        listening?.close()
        listening = null
        reading = null
    }
}
