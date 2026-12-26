package io.github.lafarguem.zong.sound

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.setValue
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTimestamp
import android.media.AudioTrack
import android.os.Process
import java.io.File
import kotlin.concurrent.thread

/** Plays recordings together, each as loud as `volumes` says, and tells what your ears hear at any time. */
class Player(private val parts: List<Decoded>, volumes: List<Float>) {
    val seconds = parts.minOf(Decoded::seconds)
    private val rate = parts[0].rate
    private val volumes = volumes.toFloatArray()
    private var playing: Playing? = null
    private var from by mutableDoubleStateOf(0.0)  // where it is while it's paused
    val isPlaying get() = playing != null

    fun volume(part: Int, value: Float) { volumes[part] = value }

    /** What's heard at `time` (ns, as System.nanoTime()): where in the song. */
    fun at(time: Long = System.nanoTime()): Double = playing?.at(time)?.coerceIn(0.0, seconds) ?: from

    /** Whether the song was playing, to your ears, at `time`: null if not, or where in it (before its start: under 0). */
    fun heard(time: Long): Double? = playing?.at(time)?.takeIf { it >= playing!!.start }

    fun play(start: Double = from) {
        pause()
        playing = Playing(within(start))
    }

    fun pause() {
        val stopped = playing ?: return
        from = at()
        playing = null
        stopped.close()
    }

    /** Goes there, and waits. */
    fun seek(to: Double) { pause(); from = within(to) }

    private fun within(at: Double) = at.coerceIn(0.0, maxOf(0.0, seconds - 0.1))

    private inner class Playing(val start: Double) {
        private val track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
            .setBufferSizeInBytes(maxOf(rate * 4 / 10, AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT)))
            .build()
        @Volatile private var going = true
        private val stamp = AudioTimestamp()

        init { track.play(); thread(name = "player", block = ::feed) }

        private fun feed() {
            Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO)
            val piece = ShortArray(2 * rate / 50)
            var frame = (start * rate).toInt()
            while (going) {
                for (i in piece.indices) {
                    var sum = 0f
                    for ((n, part) in parts.withIndex()) sum += part.at(frame + i / 2, i % 2) * volumes[n]
                    piece[i] = sum.toInt().coerceIn(-32768, 32767).toShort()
                }
                frame += piece.size / 2
                if (track.write(piece, 0, piece.size) < 0) break
            }
            track.release()
        }

        /** The system says which sample leaves the headphones when: `start` is only heard a moment after play(). */
        @Synchronized fun at(time: Long): Double {
            if (!going) return start
            return if (track.getTimestamp(stamp) && stamp.framePosition > 0) start + stamp.framePosition.toDouble() / rate + (time - stamp.nanoTime) / 1e9
            else start - 1e-3
        }

        @Synchronized fun close() { going = false; track.pause(); track.flush() }
    }
}
