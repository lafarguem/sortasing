package io.github.lafarguem.zong.sound

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import android.util.Log

/** A neural network, downloaded the first time it's needed. What's come of it is kept if that's cut short. */
class Model(val file: File, private val link: String, val bytes: Long, private val digest: String, private val scope: CoroutineScope) {
    /** How much of it is there, from 0 to 1. */
    var got by mutableStateOf(if (file.exists()) 1f else 0f); private set
    var failed by mutableStateOf(false); private set
    var going by mutableStateOf(false); private set  // whether it's being downloaded
    private var getting: Job? = null

    fun get(): Job {
        getting?.let { if (it.isActive) return it }
        failed = false
        return scope.launch {
            if (got == 1f) return@launch
            going = true
            try {
                withContext(Dispatchers.IO) { download() }
                got = 1f
            } catch (error: IOException) {
                Log.w("zong", "a model couldn't be downloaded", error)
                failed = true
            } finally { going = false }
        }.also { getting = it }
    }

    private fun download() {
        file.parentFile!!.mkdirs()
        val part = file.resolveSibling("${file.nameWithoutExtension}.part")
        if (part.length() < bytes) {
            val connection = URL(link).openConnection() as HttpURLConnection
            connection.connectTimeout = 15_000
            connection.readTimeout = 30_000
            val before = part.length()
            if (before > 0) connection.setRequestProperty("Range", "bytes=$before-")
            val goesOn = connection.responseCode == HttpURLConnection.HTTP_PARTIAL
            if (!goesOn && connection.responseCode != HttpURLConnection.HTTP_OK) throw IOException("${connection.responseCode}")
            connection.inputStream.use { from ->
                FileOutputStream(part, goesOn).use { to ->
                    val chunk = ByteArray(1 shl 16)
                    var all = if (goesOn) before else 0
                    while (true) {
                        val count = from.read(chunk)
                        if (count < 0) break
                        to.write(chunk, 0, count)
                        all += count
                        val share = (all * 200 / bytes) / 200f
                        if (share != got) got = minOf(share, 0.995f)
                    }
                }
            }
            if (part.length() < bytes) throw IOException("cut short")
        }
        val sum = MessageDigest.getInstance("SHA-256")
        part.inputStream().use { from ->
            val chunk = ByteArray(1 shl 20)
            while (true) {
                val count = from.read(chunk)
                if (count < 0) break
                sum.update(chunk, 0, count)
            }
        }
        if (sum.digest().joinToString("") { "%02x".format(it) } != digest) { part.delete(); throw IOException("it isn't the file expected") }
        part.renameTo(file)
    }

    /** Ready to run. `lean`: slower, but its memory is given back as it goes. */
    fun open(threads: Int, lean: Boolean = false): OrtSession = OrtEnvironment.getEnvironment().createSession(file.path, OrtSession.SessionOptions().apply {
        setIntraOpNumThreads(threads)
        if (lean) { setCPUArenaAllocator(false); setMemoryPatternOptimization(false) }
    })
}

/** What it answers to these 32-bit floats. */
fun OrtSession.answer(floats: ByteArray, vararg shape: Long): ByteArray {
    val given = ByteBuffer.allocateDirect(floats.size).order(ByteOrder.nativeOrder()).put(floats).rewind() as ByteBuffer
    return OnnxTensor.createTensor(OrtEnvironment.getEnvironment(), given.asFloatBuffer(), shape).use { asked ->
        run(mapOf(inputNames.first() to asked)).use { answer -> (answer[0] as OnnxTensor).byteBuffer.let { ByteArray(it.remaining()).also(it::get) } }
    }
}

/** The neural networks takes are listened to with, the same as on the Mac. */
class Models(private val folder: File, scope: CoroutineScope) {
    /** Follows a voice's pitch (RMVPE). */
    val pitch = Model(folder.resolve("rmvpe.onnx"), "https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/e6d0c1a17da07c33557852f9dfa2bd44cc75737d/rmvpe.onnx",
        361_688_443, "5370e71ac80af8b4b7c793d27efd51fd8bf962de3a7ede0766dac0befa3660fd", scope)
    /** Tells the voice from the instrument (Demucs). */
    val voice = Model(folder.resolve("demucs.onnx"), "https://huggingface.co/StemSplitio/htdemucs-onnx/resolve/d54ed9eb60e258ea82131c6ee14578628816456a/htdemucs_fp16weights.onnx",
        165_612_636, "d05c269d0178d2a72ad484b10b11dd370193fc923201c3b27a99f848745db70a", scope)
    /** Hears the lyrics (Whisper). */
    val lyrics = Model(folder.resolve("whisper.bin"), "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin",
        574_041_195, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2", scope)

    val all = listOf(voice, pitch, lyrics)
    val got get() = all.sumOf { (it.got * it.bytes).toDouble() } / all.sumOf(Model::bytes)
    val ready get() = all.all { it.got == 1f }

    /** On the disk. */
    val bytes get() = folder.walk().filter(File::isFile).sumOf(File::length)
}
