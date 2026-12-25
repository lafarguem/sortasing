package io.github.lafarguem.zong.bench

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PerformanceHintManager
import android.os.PowerManager
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

object Whisper {
    init { System.loadLibrary("bench") }
    external fun transcribe(model: String, audio: FloatArray, threads: Int): String
}

/** Times each model on the take pushed next to it, as a real app would run them: in a service, whatever's on the screen.
 * What the models answer is kept too, to be compared with what they do on the Mac. */
class Timing : Service() {
    companion object {
        fun file(context: Context) = File(context.getExternalFilesDir(null), "results.txt")
        private val running = AtomicBoolean()  // one run at a time: two would slow each other down
    }

    private val folder by lazy { getExternalFilesDir(null)!! }
    private val power by lazy { getSystemService(PowerManager::class.java) }
    private val environment by lazy { OrtEnvironment.getEnvironment() }
    @Volatile private var most = 0L  // memory, in kB

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, id: Int): Int {
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel("timing", "Timing", NotificationManager.IMPORTANCE_LOW))
        startForeground(1, Notification.Builder(this, "timing").setContentTitle("Timing the models")
            .setSmallIcon(android.R.drawable.ic_media_play).build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROCESSING)
        val asked = intent?.getStringExtra("run").orEmpty().split(",")
        if (!running.compareAndSet(false, true)) return START_NOT_STICKY
        thread {
            val awake = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "zong:timing").apply { acquire(30 * 60_000L) }
            try {
                for (name in asked) try {
                    when (name) { "live" -> live(); "pitch" -> { live(); pitch() }; "demucs" -> demucs(); "whisper" -> whisper() }
                } catch (error: Throwable) { say("$name FAILED: $error") }
                say("done")
            } finally { awake.release(); running.set(false); stopSelf() }
        }
        return START_NOT_STICKY
    }

    private fun say(text: String) = file(this).appendText("$text   [screen ${if (power.isInteractive) "on" else "off"}, heat ${power.currentThermalStatus}]\n")

    private fun floats(name: String): FloatArray {
        val buffer = ByteBuffer.wrap(File(folder, name).readBytes()).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
        return FloatArray(buffer.remaining()).also(buffer::get)
    }

    private fun keep(name: String, values: FloatArray) {
        val bytes = ByteBuffer.allocate(values.size * 4).order(ByteOrder.LITTLE_ENDIAN)
        bytes.asFloatBuffer().put(values)
        File(folder, name).writeBytes(bytes.array())
    }

    private fun session(model: String, threads: Int, xnnpack: Boolean = false, frugal: Boolean = false): OrtSession {
        val options = OrtSession.SessionOptions()
        if (frugal) {  // memory is given back as soon as it's done with, rather than kept for the next time
            options.setCPUArenaAllocator(false)
            options.setMemoryPatternOptimization(false)
        }
        if (xnnpack) {
            options.setIntraOpNumThreads(1)
            options.addXnnpack(mapOf("intra_op_num_threads" to "$threads"))
            options.addConfigEntry("session.intra_op.allow_spinning", "0")
        } else options.setIntraOpNumThreads(threads)
        return environment.createSession(File(folder, model).path, options)
    }

    private fun OrtSession.answer(input: FloatArray, vararg shape: Long): FloatArray =
        OnnxTensor.createTensor(environment, FloatBuffer.wrap(input), shape).use { tensor ->
            run(mapOf(inputNames.first() to tensor)).use { result ->
                (result[0] as OnnxTensor).floatBuffer.let { FloatArray(it.remaining()).also(it::get) }
            }
        }

    /** What `act` takes, in seconds, and the most memory the app held meanwhile. */
    private fun <T> timed(act: () -> T): Pair<T, Double> {
        most = 0
        var going = true
        val watch = thread {
            while (going) {
                File("/proc/self/status").forEachLine { if (it.startsWith("VmRSS")) most = maxOf(most, it.filter(Char::isDigit).toLong()) }
                Thread.sleep(50)
            }
        }
        val began = System.nanoTime()
        try { return act() to (System.nanoTime() - began) / 1e9 } finally { going = false; watch.join() }
    }

    private fun mel(all: FloatArray, from: Int, count: Int): FloatArray {
        val frames = all.size / 128
        return FloatArray(128 * count).also { for (band in 0 until 128) all.copyInto(it, band * count, band * frames + from, band * frames + from + count) }
    }

    /** A live reading: half a second of sound, asked for every tenth of a second as when singing along. `hinted`: Android
     * is told of that deadline, so that the processor doesn't slow down between two. */
    private fun live() {
        val all = floats("mel.f32")
        val hints = getSystemService(PerformanceHintManager::class.java)
        for (xnnpack in listOf(false, true)) for (threads in if (xnnpack) listOf(4) else listOf(1, 2, 3, 4)) for (hinted in listOf(false, true)) {
            session("rmvpe.onnx", threads, xnnpack).use { session ->
                repeat(5) { session.answer(mel(all, 0, 64), 1, 128, 64) }
                val workers = File("/proc/self/task").list()!!.map(String::toInt).toIntArray()
                val hint = if (hinted) hints.createHintSession(workers, 30_000_000) else null
                val took = (0 until 60).map { i ->
                    val input = mel(all, i * 90, 64)
                    val began = System.nanoTime()
                    session.answer(input, 1, 128, 64)
                    val spent = System.nanoTime() - began
                    hint?.reportActualWorkDuration(spent)
                    Thread.sleep(maxOf(0, 100 - spent / 1_000_000))
                    spent / 1e6
                }.sorted()
                hint?.close()
                say("live pitch, %s, %d threads%s: usually %.0f ms, 95 in 100 under %.0f, at worst %.0f".format(
                    if (xnnpack) "XNNPACK" else "standard", threads, if (hinted) ", hinted" else "", took[30], took[56], took[59]))
            }
        }
    }

    private fun pitch() {
        val all = floats("mel.f32")
        session("rmvpe.onnx", 4).use { session ->
            val (read, took) = timed { (0 until 6).map { session.answer(mel(all, it * 992, 992), 1, 128, 992) } }
            keep("pitch.f32", read.reduce(FloatArray::plus))
            say("pitch of 60 s: %.1f s, %d MB".format(took, most / 1024))
        }
    }

    private fun demucs() {
        val take = floats("take-44k-stereo.f32")
        val length = 343_980
        val threads = 6
        for (frugal in listOf(true, false)) {
            val (session, loading) = timed { session("demucs.onnx", threads, frugal = frugal) }
            session.use {
                val took = (0 until 3).map { part ->
                    val from = part * length * 3 / 4  // each part covers a quarter of the last
                    val input = FloatArray(2 * length) { take[2 * (from + it % length) + it / length] }
                    val (parts, spent) = timed { session.answer(input, 1, 2, length.toLong()) }
                    if (part == 0) keep("vocals.f32", parts.copyOfRange(3 * 2 * length, 4 * 2 * length))
                    spent
                }
                say("voice apart, %s: loaded in %.1f s, 7.8 s of sound in %s s, so %.0f s a minute, %d MB".format(
                    if (frugal) "frugal" else "standard", loading, took.joinToString { "%.1f".format(it) }, took.average() * 60 / (7.8 * 0.75), most / 1024))
            }
        }
    }

    private fun whisper() {
        val take = floats("take-16k-mono.f32")
        for (threads in listOf(6)) {
            val (said, _) = timed { Whisper.transcribe(File(folder, "whisper-q5.bin").path, take, threads) }
            val (loading, took, text) = said.split("|", limit = 3)
            say("lyrics of 60 s, %d threads: loaded in %.1f s, heard in %.1f s, %d MB".format(threads, loading.toDouble(), took.toDouble(), most / 1024))
            File(folder, "lyrics.txt").writeText(text)
        }
    }
}
