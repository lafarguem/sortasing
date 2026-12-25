package io.github.lafarguem.zong.sound

import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import uniffi.zong_core.head
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.ShortBuffer
import java.nio.channels.FileChannel

private const val HEAD = 44  // of a WAV, in bytes
const val KEPT_RATE = 48_000  // of what's kept of songs' originals: the only one Opus is recorded at
private const val KEPT_BITS = 96_000  // a second

/** A recording, decoded: its samples stay in a file, not in memory. */
class Decoded(val rate: Int, val channels: Int, private val samples: ShortBuffer) {
    val frames get() = samples.limit() / channels
    val seconds get() = frames.toDouble() / rate

    /** The sample at this frame, on the left (0) or the right (1). */
    fun at(frame: Int, side: Int): Short = if (frame < frames) samples.get(frame * channels + minOf(side, channels - 1)) else 0
}

private fun samples(wav: File) = RandomAccessFile(wav, "r").use { it.channel.map(FileChannel.MapMode.READ_ONLY, 0, it.length()) }.order(ByteOrder.LITTLE_ENDIAN)

/** Decodes a recording, next to it in `cache` for the next time. Waits. */
fun decoded(file: File, cache: File): Decoded {
    cache.mkdirs()
    val whole = cache.resolve("${file.parentFile!!.name}-${file.name}-${file.lastModified()}.wav")
    if (!whole.exists()) {
        val part = cache.resolve("${whole.name}.part")
        try { decode(file, part); part.renameTo(whole) } finally { part.delete() }
    }
    whole.setLastModified(System.currentTimeMillis())
    // Only the latest few are kept: a song takes 40 MB.
    cache.listFiles().orEmpty().sortedByDescending(File::lastModified).drop(8).forEach(File::delete)
    val sound = samples(whole)
    return Decoded(sound.getInt(24), sound.getShort(22).toInt(), (sound.position(HEAD) as ByteBuffer).slice().order(ByteOrder.LITTLE_ENDIAN).asShortBuffer())
}

/** Makes a WAV of any recording. Waits. */
fun decode(file: File, wav: File) {
    val from = MediaExtractor()
    var codec: MediaCodec? = null
    try {
        from.setDataSource(file.path)
        val track = (0 until from.trackCount).find { from.getTrackFormat(it).getString(MediaFormat.KEY_MIME)!!.startsWith("audio/") } ?: throw IOException("there's no sound in it")
        from.selectTrack(track)
        val format = from.getTrackFormat(track)
        codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME)!!)
        codec.configure(format, null, null, 0)
        codec.start()
        var out = format
        val info = MediaCodec.BufferInfo()
        wav.outputStream().channel.use { to ->
            to.write(ByteBuffer.allocate(HEAD))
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
        head(wav.path, out.getInteger(MediaFormat.KEY_SAMPLE_RATE).toUInt(), out.getInteger(MediaFormat.KEY_CHANNEL_COUNT).toUInt())
    } catch (error: RuntimeException) {  // what the decoder throws
        throw IOException("it can't be played", error)
    } finally { codec?.release(); from.release() }
}

/** Makes a small file (Opus) of a WAV of one side, at KEPT_RATE. Waits. */
fun encode(wav: File, to: File) {
    val sound = (samples(wav).position(HEAD) as ByteBuffer).slice()
    val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
    val muxer = MediaMuxer(to.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_OGG)
    try {
        codec.configure(MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_OPUS, KEPT_RATE, 1).apply { setInteger(MediaFormat.KEY_BIT_RATE, KEPT_BITS) }, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        codec.start()
        val info = MediaCodec.BufferInfo()
        var (track, given) = -1 to false
        while (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM == 0) {
            while (!given) {
                val index = codec.dequeueInputBuffer(0)
                if (index < 0) break
                val room = codec.getInputBuffer(index)!!
                val (at, size) = sound.position() to minOf(room.remaining() and 1.inv(), sound.remaining())
                room.put(sound.slice(at, size))
                sound.position(at + size)
                given = !sound.hasRemaining()
                codec.queueInputBuffer(index, 0, size, at / 2 * 1_000_000L / KEPT_RATE, if (given) MediaCodec.BUFFER_FLAG_END_OF_STREAM else 0)
            }
            val index = codec.dequeueOutputBuffer(info, 5_000)
            if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) { track = muxer.addTrack(codec.outputFormat); muxer.start() }
            if (index >= 0) {
                if (info.size > 0 && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0) muxer.writeSampleData(track, codec.getOutputBuffer(index)!!, info)
                codec.releaseOutputBuffer(index, false)
            }
        }
        muxer.stop()
    } catch (error: RuntimeException) { throw IOException("it couldn't be written", error) } finally { codec.release(); muxer.release() }
}
