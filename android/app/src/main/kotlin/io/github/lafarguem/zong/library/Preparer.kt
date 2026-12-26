package io.github.lafarguem.zong.library

import android.app.Application
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Log
import androidx.compose.runtime.mutableStateMapOf
import io.github.lafarguem.zong.sound.KEPT_RATE
import io.github.lafarguem.zong.sound.Listener
import io.github.lafarguem.zong.sound.decode
import io.github.lafarguem.zong.sound.encode
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import uniffi.zong_core.Unusable
import uniffi.zong_core.guitarPro
import uniffi.zong_core.limits
import uniffi.zong_core.lyricsIn
import uniffi.zong_core.place
import uniffi.zong_core.sameTitle
import uniffi.zong_core.singsAnother
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** It can't be used, for a reason to show. */
private class Unfit(why: String) : IOException(why)

/** Sets songs' originals: gets them, listens to them, then looks for their lyrics and their tab. The Sorter says when: it takes what
 * takes do. */
class Preparer(private val app: Application, private val originals: Originals, private val songs: Songs, private val youtube: YouTube, private val listener: Listener,
               private val shared: Shared, private val scope: CoroutineScope) {
    var changed: () -> Unit = {}  // a song's original isn't the same any more
    /** What's being done to a song's tab, or why it couldn't be. */
    val said = mutableStateMapOf<String, Said>()
    data class Said(val what: String, val busy: Boolean)

    fun next() = originals.coming.find { it.stage == Stage.Waiting }

    /** Has a recording picked on this phone set as a song's original. */
    fun add(title: String, artist: String?, file: Uri, then: () -> Unit) {
        originals.add(Coming(title, artist, null, name(file), Stage.Getting))
        scope.launch {
            val desk = originals.desk(title)
            val copied = withContext(Dispatchers.IO) { copy(file, desk.resolve("recording.audio")) }
            originals.coming(title)?.let { originals.put(if (copied) it.copy(stage = Stage.Waiting) else it.copy(stage = Stage.Failed, why = "That file can't be read")) }
            then()
        }
    }

    /** The same, of a video on YouTube. */
    fun add(title: String, artist: String?, video: Video) = originals.add(Coming(title, artist, video.link, video.title))

    private fun name(file: Uri) = app.contentResolver.query(file, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null } ?: "A file"
    private fun copy(from: Uri, to: File) = try { app.contentResolver.openInputStream(from)!!.use { read -> to.outputStream().use(read::copyTo) }; true } catch (_: IOException) { false } catch (_: SecurityException) { false }

    suspend fun prepare(coming: Coming) {
        val (title, desk) = coming.title to originals.desk(coming.title)
        try {
            var now = coming
            if (recording(desk) == null) {
                originals.put(now.copy(stage = Stage.Getting))
                val (_, name) = youtube.download(now.link!!, desk) { scope.launch { originals.progress(title, it) } }
                now = now.copy(name = name)
            }
            originals.put(now.copy(stage = Stage.Listening))
            val original = listen(now, desk) { scope.launch { originals.progress(title, it) } }
            val unlike = withContext(Dispatchers.IO) { singsAnother(original.heard!!.lines, title, songs[title]?.takes.orEmpty().isNotEmpty(), songs.known()) }
            if (unlike != null) return originals.put(now.copy(stage = Stage.Unlike, likeliest = unlike.likeliest))
            finish(now)
        } catch (stopped: CancellationException) { throw stopped } catch (error: Exception) { fail(coming, error) }
    }

    private fun fail(coming: Coming, error: Exception) {
        Log.w("zong", "an original couldn't be set", error)
        val got = coming.link == null || recording(originals.desk(coming.title)) != null
        originals.put(coming.copy(stage = Stage.Failed, why = (error as? Unfit)?.message ?: if (got) "It can't be used" else "It couldn't be downloaded"))
    }

    /** It was cut short: it's for another time. */
    fun again(coming: Coming) { originals.coming(coming.title)?.let { originals.put(it.copy(stage = Stage.Waiting)) } }

    private fun recording(desk: File) = Original.part(desk, "recording")

    private suspend fun listen(coming: Coming, desk: File, progress: (Float) -> Unit): Original {
        val whole = desk.resolve("whole.wav")
        try {
            withContext(Dispatchers.IO) { decode(recording(desk)!!, whole) }
            val json = JSONObject().put("file", coming.link ?: coming.name).put("title", coming.name).put("added", SimpleDateFormat("yyyy-MM-dd'T'HH:mm", Locale.US).format(Date()))
            val listened = listener.listen(whole, { sound ->
                json.put("contour", numbers(sound.contour()))
                for ((name, voice) in listOf("band" to false, "voice" to true)) {
                    val wav = desk.resolve("$name.part").apply(File::delete)
                    sound.write(voice, wav.path, KEPT_RATE.toUInt())
                    encode(wav, desk.resolve("$name.ogg"))
                    wav.delete()
                }
            }, progress)
            val heard = listened?.heard?.words?.size ?: 0
            if (heard < limits().fewestWords.toInt()) throw Unfit("Too few words are heard in it")
            return Original.of(coming.title, desk, json.put("melody", listened!!.heard.json())).also { it.save() }
        } finally { whole.delete() }
    }

    private fun numbers(pitch: ByteArray): JSONArray {
        val from = ByteBuffer.wrap(pitch).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
        return JSONArray(List(from.remaining()) { i -> from.get(i).takeUnless(Float::isNaN)?.let { hundredths(it.toDouble()) } })
    }

    /** Uses one that doesn't sound like your takes. */
    fun useAnyway(coming: Coming) {
        originals.put(coming.copy(stage = Stage.Listening))
        originals.progress(coming.title, 1f)
        scope.launch { try { finish(coming) } catch (stopped: CancellationException) { throw stopped } catch (error: Exception) { fail(coming, error) } }
    }

    /** Gets its lyrics and its tab, if they can be, and it's the song's. */
    private suspend fun finish(coming: Coming) {
        val (title, desk) = coming.title to originals.desk(coming.title)
        withContext(Dispatchers.IO) {
            val original = Original.of(title, desk) ?: throw IOException("it can't be read")
            var artist = coming.artist ?: songs.artist(title)
            quietly {
                val known = songs.geniusId(title)
                val guess = if (known != null && artist != null) null else shared.token?.let { identify(original.heard!!.lines, it) }?.takeIf { sameTitle(it.title, title) }
                artist = artist ?: guess?.artist
                (known ?: guess?.id)?.let { "https://genius.com/songs/$it" }?.let { page -> original.write(page, lyricsIn(read(page))) }
            }
            quietly { findTab(title, artist, original.contour)?.let(original::follow) }
            original.save()
            recording(desk)?.delete()
            if (artist != null) desk.resolve("artist").writeText(artist)
        }
        originals.arrived(title)
        changed()
    }

    private inline fun quietly(what: () -> Unit) { try { what() } catch (_: IOException) {} catch (_: JSONException) {} catch (_: Unusable) {} }

    // The tab of an original that's set

    fun findTab(title: String) = tab(title, "Looking on Songsterr…", "No tab on Songsterr follows its melody") { findTab(title, songs.artist(title), it.contour) }

    fun readTab(title: String, file: Uri) = tab(title, "Reading the tab…", "No track of that tab follows its melody") { original ->
        val name = name(file)
        val bytes = try { app.contentResolver.openInputStream(file)?.use { it.readBytes() } } catch (_: IOException) { null } catch (_: SecurityException) { null }
        if (bytes == null) throw Unfit("That file can't be read")
        originals.place(title).resolve("tab.gp").writeBytes(bytes)  // to pick another of its tracks
        place(guitarPro(bytes), original.contour, null)?.let { Laid(name, name, it) }
    }

    fun pickTrack(title: String, tab: Tab, track: String) = tab(title, "Changing track…", "That track doesn't follow its melody") { original ->
        val id = tabId(tab.source)
        if (id != null) layTab(id, original.contour, track)
        else {
            val file = originals.place(title).resolve("tab.gp").takeIf(File::exists) ?: throw Unfit("Its file isn't on this phone: add it again to change its track")
            place(guitarPro(file.readBytes()), original.contour, track)?.let { Laid(tab.source, tab.name, it) }
        }
    }

    fun removeTab(title: String) = change(title) { it.follow(null) }

    private fun tab(title: String, doing: String, none: String, lay: (Original) -> Laid?) {
        if (said[title]?.busy == true) return
        said[title] = Said(doing, true)
        change(title) { original -> original.follow(lay(original) ?: throw Unfit(none)) }
    }

    private fun change(title: String, what: (Original) -> Unit) {
        scope.launch {
            val why = withContext(Dispatchers.IO) {
                try {
                    val original = songs.own(title) ?: throw IOException("it's gone")
                    what(original)
                    val about = original.save()
                    withContext(Dispatchers.Main) { originals.keep(about) }
                    null
                } catch (error: Unfit) { error.message } catch (_: IOException) { "Songsterr can't be reached" } catch (_: JSONException) { "That tab can't be read" } catch (_: Unusable) { "That tab can't be read" }
            }
            if (why == null) { said.remove(title); changed() } else {
                if (title !in originals.kept) originals.forget(title)  // the Mac's stays as it is
                said[title] = Said(why, false)
            }
        }
    }
}
