package io.github.lafarguem.zong.library

import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONArray
import org.json.JSONObject
import uniffi.zong_core.Guess
import uniffi.zong_core.Heard
import uniffi.zong_core.Known
import uniffi.zong_core.Melody
import uniffi.zong_core.Note
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val NOTHING = Rated(null, null, null, emptyList(), emptyList())
private val STAMP = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US)  // as the Mac writes when a take was recorded

fun stamp(at: Long): String = STAMP.format(Date(at))
fun stamped(recorded: String): Long? = STAMP.parse(recorded)?.time

/** A take in the library: `file` is its name in the Mac's (an older Zong doesn't say it), or its id if it's only on this phone, as `here`. */
data class Filed(
    val file: String,
    val song: String, val number: Int, val recorded: String, val sungAlong: Boolean, val rated: Rated, val here: Take? = null)

data class Song(val title: String, val canSing: Boolean, val takes: List<Filed>) {  // the oldest first
    val rating get() = (takes.lastOrNull { !it.sungAlong } ?: takes.lastOrNull())?.rated?.overall
}

class Word(val text: String, val start: Double, val end: Double, val letters: List<Pair<Int, Double>>)  // how many are sung by when
class Lyric(val text: String, val start: Double, val end: Double, val words: List<Word>)

/** What it takes to sing along to a song. */
class Score(val title: String, val lyrics: List<Lyric>, val octaves: Int, val notes: List<Note>, val hop: Double, val contour: List<Float?>,
            val sure: Float, val band: File, val voice: File) {
    val melody = Melody(notes, hop, contour)
}

/** The library: the takes sorted on this phone, and the Mac's, which is all here, recordings too, once they've come. */
class Songs(private val folder: File, private val heard: File, private val later: Later, private val takes: Takes) {
    private var theirs by mutableStateOf(emptyList<Song>())
    val all by derivedStateOf {
        val here = takes.all.filter { it.state == State.Filed && it.song != null }.groupBy { it.song!! }
        val titles = (theirs.map(Song::title) + here.keys).distinct().sortedBy(String::lowercase)
        titles.map { title ->
            val song = theirs.find { it.title == title } ?: Song(title, false, emptyList())
            val known = song.takes.map(Filed::recorded).toSet()
            val more = here[title].orEmpty().map { Filed(it.id, title, 0, stamp(it.started), it.sungAlong, it.rated ?: NOTHING, it) }.filter { it.recorded !in known }
            if (more.isEmpty()) song else song.copy(takes = (song.takes + more).sortedBy(Filed::recorded).mapIndexed { i, take -> take.copy(number = i + 1) })
        }
    }
    private val list = folder.resolve("songs.json")
    private var known = JSONArray()  // as the Mac listed them, those got here

    init {
        folder.mkdirs()
        heard.mkdirs()
        runCatching { known = JSONArray(list.readText()) }
        theirs = songs()
    }

    operator fun get(title: String) = all.find { it.title == title }
    val bytes get() = (folder.walk() + heard.walk()).filter(File::isFile).sumOf(File::length)

    private fun name(title: String) = MessageDigest.getInstance("SHA-256").digest(title.toByteArray()).take(12).joinToString("") { "%02x".format(it) }
    private fun place(title: String) = folder.resolve(name(title))

    private fun songs() = known.objects().mapNotNull { entry ->
        runCatching {
            val title = entry.getString("title")
            val takes = JSONObject(place(title).resolve("takes.json").readText()).getJSONArray("takes").objects().map { take(title, it) }
            Song(title, place(title).resolve("voice.mp3").exists(), takes)
        }.getOrNull()
    }

    private fun take(song: String, json: JSONObject) = Filed(fileOf(json), song, json.getInt("number"), json.getString("recorded"), json.optBoolean("sung_along"), Rated.from(json))

    private fun fileOf(take: JSONObject) = take.text("file") ?: "${take.getString("recorded")}/${take.getInt("number")}"

    /** One of your songs, however its name is typed, or a new one. */
    fun named(name: String): String {
        val new = name.replace(Regex("[/:\\\\]"), "-").trim { it.isWhitespace() || it == '.' }.replace(Regex("\\s+"), " ")  // it names a folder on the Mac
        return all.find { it.title.equals(new, ignoreCase = true) }?.title ?: new
    }

    /** What's been heard of each song, to recognize it by. Waits. */
    fun known(): List<Known> = all.map { song ->
        val lines = known(song.title)?.getJSONArray("heard")?.strings().orEmpty()
        Known(song.title, lines + song.takes.mapNotNull { take -> take.here?.let(takes::listened)?.heard?.lines?.joinToString(" ") })
    }

    /** The one Genius knows as that, whatever you've named it. Waits. */
    fun named(guess: Guess): String = all.find { known(it.title)?.optLong("genius_id") == guess.id }?.title ?: named(guess.title)

    private fun known(title: String) = runCatching { JSONObject(place(title).resolve("known.json").readText()) }.getOrNull()

    /** What its takes are compared with, if there's something. Waits. */
    fun reference(title: String): Heard? = runCatching { heard(JSONObject(place(title).resolve("reference.json").readText())) }.getOrNull()

    /** Brings what's changed on the Mac here, song by song: `going` is told how many are done, of how many. Waits. */
    fun refresh(mac: Mac, going: (Int, Int) -> Unit, main: (() -> Unit) -> Unit) {
        val listed = mac.json("/library").getJSONArray("songs").objects()
        val before = known.objects().associateBy { it.getString("title") }
        fun as_of(entry: JSONObject?, name: String) = entry?.opt(name)?.toString()
        val changed = listed.filter { !place(it.getString("title")).resolve("known.json").exists() || before[it.getString("title")]?.toString() != it.toString() }
        if (changed.isEmpty() && before.size == listed.size) return
        val now = before.toMutableMap()
        fun keep() {
            val entries = JSONArray(listed.mapNotNull { now[it.getString("title")] })
            list.replace(entries.toString())
            known = entries
            val songs = songs()
            main { theirs = songs.map { song -> song.copy(takes = song.takes.filter { !later.deletes(song.title, it.file) }) } }  // since they were read
        }
        for ((done, entry) in changed.withIndex()) {
            going(done, changed.size)
            val title = entry.getString("title")
            val place = place(title).apply(File::mkdirs)
            try {
                val takes = mac.json("/library/song", "title" to title)
                synchronized(this) { place.resolve("takes.json").replace(takes.but { later.deletes(title, it) }.toString()) }
                val known = mac.json("/library/known", "title" to title)
                val reference = place.resolve("reference.json")
                known.optJSONObject("reference")?.let { reference.replace(it.toString()) } ?: reference.delete()
                known.remove("reference")
                place.resolve("known.json").replace(known.toString())
                if (entry.getBoolean("sung") && as_of(before[title], "reference_changed") != as_of(entry, "reference_changed")) {
                    for (part in listOf("band", "voice")) mac.file(place.resolve("$part.mp3"), "/sing/audio", "title" to title, "part" to part)
                    place.resolve("score.json").replace(mac.json("/sing/song", "title" to title).toString())
                }
            } catch (_: Refused) { continue }  // it's gone meanwhile: it's asked again the next time
            if (!entry.getBoolean("sung")) for (part in listOf("band.mp3", "voice.mp3", "score.json")) place.resolve(part).delete()
            now[title] = entry
            keep()
        }
        val titles = listed.map { name(it.getString("title")) }.toSet()
        folder.listFiles().orEmpty().filter { it.isDirectory && it.name !in titles }.forEach(File::deleteRecursively)
        keep()
    }

    /** Deletes a take here, and on the Mac when it's there. */
    fun delete(take: Filed) {
        later.add(Change.deleted(take.song, take.file))
        synchronized(this) {
            val file = place(take.song).resolve("takes.json")
            file.replace(JSONObject(file.readText()).but { it == take.file }.toString())
        }
        theirs = theirs.map { song -> if (song.title == take.song) song.copy(takes = song.takes.filter { it.file != take.file }) else song }
        recording(take).delete()
    }

    private fun JSONObject.but(gone: (String) -> Boolean) = put("takes", JSONArray(getJSONArray("takes").objects().filter { !gone(fileOf(it)) }))

    /** The song's takes are to be got again: the Mac couldn't do what was asked. */
    fun renew(title: String) { known.objects().find { it.getString("title") == title }?.put("renew", true) }

    private fun recording(take: Filed) = heard.resolve("${name("${take.song}/${take.file}")}.audio")

    /** The recording of a take, got from the Mac if it hasn't come yet. Waits. */
    fun audio(take: Filed, mac: Mac?): File {
        take.here?.let { return takes.file(it) }
        val file = recording(take)
        if (!file.exists()) (mac ?: throw IOException("not paired")).file(file, "/library/audio", "title" to take.song, "file" to take.file, "take" to "${take.number}")
        return file
    }

    /** The takes whose recording hasn't come yet, the latest first. Forgets the recordings of those there aren't any more. */
    fun unheard(): List<Filed> {
        val takes = theirs.flatMap(Song::takes)
        val kept = takes.map(::recording).toSet()
        val old = System.currentTimeMillis() - 3_600_000  // what's younger may still be coming
        heard.listFiles().orEmpty().filter { it !in kept && it.lastModified() < old }.forEach(File::delete)
        return takes.filter { !recording(it).exists() }.sortedByDescending(Filed::recorded)
    }

    fun score(title: String): Score {
        val place = place(title)
        val json = JSONObject(place.resolve("score.json").readText())
        val lyrics = json.getJSONArray("lines").objects().map { line ->
            val words = line.getJSONArray("words")
            Lyric(line.getString("text"), line.getDouble("start"), line.getDouble("end"), (0 until words.length()).map { i ->
                val word = words.getJSONArray(i)
                val letters = word.optJSONArray(3)?.let { parts -> (0 until parts.length()).map { parts.getJSONArray(it).run { getInt(0) to getDouble(1) } } }
                Word(word.getString(0), word.getDouble(1), word.getDouble(2), letters.orEmpty())
            })
        }
        val notes = json.optJSONArray("notes")?.let { all -> (0 until all.length()).map { all.getJSONArray(it).run { Note(getDouble(0), getDouble(1), getDouble(2).toFloat()) } } }
        val contour = json.getJSONObject("contour")
        val pitch = contour.getJSONArray("pitch")
        return Score(json.getString("title"), lyrics, json.getInt("octaves"), notes.orEmpty(), contour.getDouble("hop"),
            (0 until pitch.length()).map { if (pitch.isNull(it)) null else pitch.getDouble(it).toFloat() }, json.getDouble("sure").toFloat(),
            place.resolve("band.mp3"), place.resolve("voice.mp3"))
    }

    /** Forgets the Mac's library. */
    fun clear() {
        known = JSONArray()
        theirs = emptyList()
        folder.deleteRecursively()
        heard.deleteRecursively()
        folder.mkdirs()
        heard.mkdirs()
    }
}
