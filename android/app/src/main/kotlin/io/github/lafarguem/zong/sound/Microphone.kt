package io.github.lafarguem.zong.sound

import android.annotation.SuppressLint
import android.content.Context
import android.content.SharedPreferences
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTimestamp
import android.media.MediaRecorder.AudioSource
import android.os.Process
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.CopyOnWriteArraySet
import kotlin.concurrent.thread

const val RATE = 48_000

/** As the core takes sound. */
fun FloatArray.bytes(size: Int = this.size): ByteArray =
    ByteBuffer.allocate(size * Float.SIZE_BYTES).order(ByteOrder.LITTLE_ENDIAN).also { it.asFloatBuffer().put(this, 0, size) }.array()

/** What a microphone is used for: each remembers the one you picked. */
enum class Use { Record, Sing, Tune }

/** A microphone to pick. Bluetooth headphones' own aren't among them: using one turns all they play to phone-call quality. */
data class Input(val name: String, val kind: Int)

private val KINDS = mapOf(
    AudioDeviceInfo.TYPE_BUILTIN_MIC to "Phone microphone", AudioDeviceInfo.TYPE_WIRED_HEADSET to "Wired headset",
    AudioDeviceInfo.TYPE_USB_HEADSET to "Wired headset", AudioDeviceInfo.TYPE_USB_DEVICE to "USB microphone")

/** The microphone, open for as long as something listens: a take, the tuner and singing along can all at once. */
class Microphone(context: Context, private val settings: SharedPreferences) {
    /** Told of the sound as it comes: `count` samples, the first of them heard at `at` (ns, as System.nanoTime()). */
    fun interface Listener { fun heard(samples: FloatArray, count: Int, at: Long) }

    var inputs by mutableStateOf(listOf(Input("Phone microphone", AudioDeviceInfo.TYPE_BUILTIN_MIC))); private set
    private val chosen = mutableStateMapOf<Use, Int>()
    private val audio = context.getSystemService(AudioManager::class.java)
    private val listeners = CopyOnWriteArraySet<Listener>()
    private var listening: Thread? = null
    private var use = Use.Record

    init {
        for (use in Use.entries) chosen[use] = settings.getInt("microphone-$use", AudioDeviceInfo.TYPE_BUILTIN_MIC)
        audio.registerAudioDeviceCallback(object : AudioDeviceCallback() {
            override fun onAudioDevicesAdded(added: Array<AudioDeviceInfo>) = look()
            override fun onAudioDevicesRemoved(removed: Array<AudioDeviceInfo>) = look()
        }, null)
        look()
    }

    private fun devices() = audio.getDevices(AudioManager.GET_DEVICES_INPUTS)

    private fun look() {
        inputs = devices().filter { it.type in KINDS }.map { Input(KINDS.getValue(it.type), it.type) }.distinctBy { it.name }
    }

    /** The one picked for this, or the phone's own while it isn't plugged in. */
    fun input(use: Use): Input = inputs.find { it.kind == chosen[use] } ?: inputs.find { it.kind == AudioDeviceInfo.TYPE_BUILTIN_MIC }
        ?: Input("Microphone", AudioDeviceInfo.TYPE_BUILTIN_MIC)

    fun choose(use: Use, input: Input) {
        chosen[use] = input.kind
        settings.edit { putInt("microphone-$use", input.kind) }
        if (this.use == use) turn = true
    }

    @Volatile private var turn = false  // to another microphone

    /** `listener` is told of all that's heard from now on, until what's returned is closed. The microphone may be used. */
    @Synchronized fun listen(use: Use, listener: Listener): AutoCloseable {
        listeners += listener
        if (listening == null) {
            this.use = use
            turn = false
            listening = thread(name = "microphone", block = ::hear)
        }
        return AutoCloseable { listeners -= listener }
    }

    /** Whether to go on: someone still listens. */
    @Synchronized private fun wanted(): Boolean = listeners.isNotEmpty().also { if (!it) listening = null }

    @SuppressLint("MissingPermission")  // asked for before listen()
    private fun open(): AudioRecord {
        val format = AudioFormat.Builder().setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_IN_MONO)
            .setEncoding(AudioFormat.ENCODING_PCM_FLOAT).build()
        val plain = audio.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"  // as it's heard
        return AudioRecord.Builder().setAudioSource(if (plain) AudioSource.UNPROCESSED else AudioSource.VOICE_RECOGNITION)
            .setAudioFormat(format).setBufferSizeInBytes(4 * RATE / 2).build()
            .apply { preferredDevice = devices().find { it.type == input(use).kind } }
    }

    private fun hear() {
        Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO)
        val samples = FloatArray(RATE / 50)
        val stamp = AudioTimestamp()
        while (true) {
            val record = open()
            var heard = 0L
            turn = false
            record.startRecording()
            while (!turn && wanted()) {
                val count = record.read(samples, 0, samples.size, AudioRecord.READ_BLOCKING)
                if (count <= 0) break
                val at = if (record.getTimestamp(stamp, AudioTimestamp.TIMEBASE_MONOTONIC) == AudioRecord.SUCCESS)
                    stamp.nanoTime + (heard - stamp.framePosition) * 1_000_000_000 / RATE
                else System.nanoTime() - count * 1_000_000_000L / RATE
                heard += count
                for (listener in listeners) listener.heard(samples, count, at)
            }
            record.release()
            if (!wanted()) return
        }
    }
}
