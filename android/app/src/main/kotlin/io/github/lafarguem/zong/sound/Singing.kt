package io.github.lafarguem.zong.sound

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.SharedPreferences
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.Score
import io.github.lafarguem.zong.library.Songs
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONException
import uniffi.zong_core.Live
import uniffi.zong_core.Reading
import uniffi.zong_core.Sung
import java.io.IOException
import java.util.concurrent.atomic.AtomicReference

/** A moment you sang: when in the song, its pitch (semitones from A440), and how far from the melody it is. */
class Moment(val at: Double, val pitch: Float, val off: Float?, val sure: Boolean)

/** A song open to be sung along to. */
class Session(val score: Score, val player: Player) {
    val trace = ArrayList<Moment>()  // in time order. On the main thread, as all of this
}

private val WIRELESS = setOf(AudioDeviceInfo.TYPE_BLUETOOTH_A2DP, AudioDeviceInfo.TYPE_BLE_HEADSET, AudioDeviceInfo.TYPE_BLE_SPEAKER)
private const val WIRED = "wired"

/** Sings along to a song: its band and singer play, and your pitch is read as you sing, a tenth of a second or so later. */
class Singing(private val app: Application, private val microphone: Microphone, private val recorder: Recorder, private val tracker: Tracker,
              private val songs: Songs, private val settings: SharedPreferences) {
    var title by mutableStateOf<String?>(null); private set  // the song picked
    var session by mutableStateOf<Session?>(null); private set  // …once it's ready
    var failed by mutableStateOf(false); private set
    var playing by mutableStateOf(false); private set
    var recording by mutableStateOf(false); private set
    var band by mutableStateOf(settings.getFloat("band", 0.8f)); private set
    var voice by mutableStateOf(settings.getFloat("voice", 0.5f)); private set
    var shift by mutableIntStateOf(0); private set  // ms: how much later than the system says the headphones are heard
    private val scope: CoroutineScope get() = (app as Zong).scope
    private val audio = app.getSystemService(AudioManager::class.java)
    private var headphones: AudioDeviceInfo? = null
    private var opening: Job? = null
    private var reading: Job? = null
    private var listening: AutoCloseable? = null
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
        .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
        .setOnAudioFocusChangeListener { if (it < 0 && !recording) pause() }.build()

    init {
        app.registerReceiver(object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) { if (recording) finish() else pause() }  // the headphones were unplugged
        }, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY))
    }

    fun open(title: String) {
        if (recording) return
        close()
        this.title = title
        scope.launch(Dispatchers.IO) { tracker.load() }  // the song needn't wait for it
        opening = scope.launch {
            try {
                session = withContext(Dispatchers.IO) {
                    val score = songs.score(title)
                    val cache = app.cacheDir.resolve("songs")
                    val parts = listOf(score.band, score.voice).map { async { decoded(it, cache) } }.awaitAll()
                    Session(score, Player(parts, listOf(band, voice)))
                }
            } catch (_: IOException) { failed = true } catch (_: JSONException) { failed = true }
        }
    }

    fun close() {
        if (recording) return
        pause()
        opening?.cancel()
        title = null
        session = null
        failed = false
    }

    fun play(from: Double? = null) {
        val session = session ?: return
        audio.requestAudioFocus(focus)
        val start = from ?: session.player.at().takeIf { it < session.player.seconds - 0.2 } ?: 0.0
        session.trace.removeAll { it.at >= start }  // sung again from there
        session.player.play(start)
        playing = true
        lookAtHeadphones()
        if (reading == null) listen(session)
    }

    fun pause() {
        if (!playing) return
        session?.player?.pause()
        playing = false
        listening?.close()
        listening = null
        reading?.cancel()
        reading = null
        audio.abandonAudioFocusRequest(focus)
        session?.let(::learnDelay)
    }

    fun skip(seconds: Double) {
        val player = session?.player ?: return
        val to = player.at() + seconds
        if (playing) play(to) else player.seek(to)
    }

    /** Back to its start, as if it hadn't been played. */
    fun rewind() {
        pause()
        session?.trace?.clear()
        session?.player?.seek(0.0)
    }

    /** Records you singing it, from the top. */
    fun record() {
        val session = session ?: return
        if (recorder.now != null) return
        recording = true
        recorder.start(session.score.title)
        if (recorder.now == null) { recording = false; return }  // it couldn't
        play(0.0)
    }

    /** Ends the take being recorded, whichever it is. */
    fun finish() {
        recorder.stop()
        if (!recording) return
        recording = false
        pause()
        session?.player?.seek(0.0)
    }

    fun volume(band: Float = this.band, voice: Float = this.voice) {
        this.band = band
        this.voice = voice
        session?.player?.run { volume(0, band); volume(1, voice) }
        settings.edit { putFloat("band", band); putFloat("voice", voice) }
    }

    /** Reads your pitch as fast as the tracker goes, always the latest sound. */
    private fun listen(session: Session) {
        val live = Live(RATE.toUInt())
        val latest = AtomicReference(0L to 0L)  // how many samples were heard, and when the last one was
        var count = 0L
        listening = microphone.listen(Use.Sing) { samples, size, at ->
            live.hear(samples.bytes(size))
            count += size
            latest.set(count to at + size * 1_000_000_000L / RATE)
        }
        reading = scope.launch {
            launch { while (!withContext(Dispatchers.IO) { tracker.load() }) delay(1000) }  // it may still be coming, or its memory was given back
            launch {  // to its end
                while (isActive) {
                    delay(100)
                    if (session.player.at() >= session.player.seconds - 0.05) { if (recording) { delay(700); finish() } else rewind(); return@launch }
                }
            }
            while (isActive) {
                val read = withContext(Dispatchers.Default) { live.look()?.let { window -> tracker.read(window)?.let(live::read) } }
                if (read == null) { delay(15); continue }
                val (heard, until) = latest.get()
                for (moment in read) sung(session, moment, until - ((heard.toDouble() / RATE - moment.at) * 1e9).toLong())
            }
        }
    }

    private fun sung(session: Session, moment: Reading, time: Long) {
        val pitch = moment.pitch ?: return
        val at = (session.player.heard(time) ?: return) - shift / 1000.0
        if (at < 0 || session.trace.isNotEmpty() && at <= session.trace.last().at) return
        session.trace += Moment(at, pitch, session.score.melody.off(Sung(at, pitch)), moment.sure >= session.score.sure)
    }

    /** What the song plays in: Bluetooth headphones are heard later than the system says, each pair by as much of its own. */
    private fun lookAtHeadphones() {
        headphones = audio.getAudioDevicesForAttributes(focus.audioAttributes).firstOrNull()?.takeIf { it.type in WIRELESS }
        shift = settings.getInt("shift-${headphones?.address ?: WIRED}", 0)
    }

    /** Works that out from how you sang, unless you've set it. */
    private fun learnDelay(session: Session) {
        val address = headphones?.address ?: return
        if (settings.getBoolean("shifted-$address", false)) return
        val sung = session.trace.filter(Moment::sure).map { Sung(it.at, it.pitch) }
        scope.launch {
            val more = withContext(Dispatchers.Default) { session.score.melody.delay(sung) } ?: return@launch
            keepShift(address, shift + (more * 1000).toInt())
            session.trace.clear()  // it was drawn where it wasn't sung
        }
    }

    fun shiftBy(milliseconds: Int) {
        val address = headphones?.address ?: WIRED
        settings.edit { putBoolean("shifted-$address", true) }
        keepShift(address, shift + milliseconds)
    }

    private fun keepShift(address: String, value: Int) {
        shift = value.coerceIn(-200, 600)
        settings.edit { putInt("shift-$address", shift) }
    }
}
