package io.github.lafarguem.zong.sound

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTimestamp
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.os.Process
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.ByteOrder
import java.nio.ShortBuffer
import java.nio.channels.FileChannel
import kotlin.concurrent.thread

/** A recording, decoded: its samples stay in a file, not in memory. */
class Decoded(val rate: Int, val channels: Int, private val samples: ShortBuffer) {
    val frames get() = samples.limit() / channels
    val seconds get() = frames.toDouble() / rate

    /** The sample at this frame, on the left (0) or the right (1). */
    fun at(frame: Int, side: Int): Short = if (frame < frames) samples.get(frame * channels + minOf(side, channels - 1)) else 0
}

/** Decodes a recording, next to it in `cache` for the next time. Waits. */
fun decode(file: File, cache: File): Decoded {
    val key = "${file.parentFile!!.name}-${file.name}-${file.lastModified()}"
    cache.mkdirs()
    val whole = cache.listFiles().orEmpty().find { it.name.startsWith("$key-") && it.name.endsWith(".pcm") } ?: decodeTo(file, cache, key)
    whole.setLastModified(System.currentTimeMillis())
    val (rate, channels) = whole.nameWithoutExtension.split("-").takeLast(2).map(String::toInt)
    val samples = RandomAccessFile(whole, "r").use { it.channel.map(FileChannel.MapMode.READ_ONLY, 0, it.length()) }
    // Only the latest few are kept: a song takes 40 MB.
    cache.listFiles().orEmpty().sortedByDescending(File::lastModified).drop(8).forEach(File::delete)
    return Decoded(rate, channels, samples.order(ByteOrder.LITTLE_ENDIAN).asShortBuffer())
}

private fun decodeTo(file: File, cache: File, key: String): File {
    val part = cache.resolve("$key.part")
    val from = MediaExtractor()
    var codec: MediaCodec? = null
    try {
        from.setDataSource(file.path)
        val track = (0 until from.trackCount).first { from.getTrackFormat(it).getString(MediaFormat.KEY_MIME)!!.startsWith("audio/") }
        from.selectTrack(track)
        val format = from.getTrackFormat(track)
        codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME)!!)
        codec.configure(format, null, null, 0)
        codec.start()
        var out = format
        val info = MediaCodec.BufferInfo()
        part.outputStream().channel.use { to ->
            var read = false
            while (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM == 0) {
                while (!read) {  // all it can take
                    val index = codec.dequeueInputBuffer(0)
                    if (index < 0) break
                    val size = from.readSampleData(codec.getInputBuffer(index)!!, 0)
                    read = size < 0
                    codec.queueInputBuffer(index, 0, maxOf(size, 0), if (read) 0 else from.sampleTime, if (read) MediaCodec.BUFFER_FLAG_END_OF_STREAM else 0)
                    from.advance()
                }
                val index = codec.dequeueOutputBuffer(info, 5_000)
                if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) out = codec.outputFormat
                if (index >= 0) { to.write(codec.getOutputBuffer(index)!!); codec.releaseOutputBuffer(index, false) }
            }
        }
        val whole = cache.resolve("$key-${out.getInteger(MediaFormat.KEY_SAMPLE_RATE)}-${out.getInteger(MediaFormat.KEY_CHANNEL_COUNT)}.pcm")
        part.renameTo(whole)
        return whole
    } catch (error: RuntimeException) {  // what the decoder throws
        throw IOException("it can't be played", error)
    } finally { codec?.release(); from.release(); part.delete() }
}

/** Plays recordings together, each as loud as `volumes` says, and tells what your ears hear at any time. */
class Player(private val parts: List<Decoded>, volumes: List<Float>) {
    val seconds = parts.minOf(Decoded::seconds)
    private val rate = parts[0].rate
    private val volumes = volumes.toFloatArray()
    private var playing: Playing? = null
    private var from = 0.0  // where it is while it's paused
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
