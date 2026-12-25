package io.github.lafarguem.zong.library

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONArray
import org.json.JSONObject
import uniffi.zong_core.Melody
import uniffi.zong_core.Note
import java.io.File
import java.io.IOException
import java.security.MessageDigest

/** How a line went, in a take: `off` says how far from the melody it was. */
data class Line(val time: String, val text: String, val off: String)

/** A take in the Mac's library: `file` is its name there (an older Zong doesn't say it). */
data class Filed(
    val file: String,
    val song: String, val number: Int, val recorded: String, val sungAlong: Boolean, val rating: Double?, val pitch: Double?, val timing: Double?,
    val furthest: List<Line>, val closest: List<Line>)

data class Song(val title: String, val canSing: Boolean, val takes: List<Filed>) {  // the oldest first
    val rating get() = (takes.lastOrNull { !it.sungAlong } ?: takes.lastOrNull())?.rating
}

class Word(val text: String, val start: Double, val end: Double, val letters: List<Pair<Int, Double>>)  // how many are sung by when
class Lyric(val text: String, val start: Double, val end: Double, val words: List<Word>)

/** What it takes to sing along to a song. */
class Score(val title: String, val lyrics: List<Lyric>, val octaves: Int, val notes: List<Note>, val hop: Double, val contour: List<Float?>,
            val sure: Float, val band: File, val voice: File) {
    val melody = Melody(notes, hop, contour)
}

/** The library, kept the same as the Mac's: it's all there without it, recordings too, once they've come. */
class Songs(private val folder: File, private val heard: File, private val later: Later) {
    var all by mutableStateOf(emptyList<Song>()); private set
    private val list = folder.resolve("songs.json")
    private var known = JSONArray()  // as the Mac listed them, those got here

    init {
        folder.mkdirs()
        heard.mkdirs()
        runCatching { known = JSONArray(list.readText()) }
        all = songs()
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

    private fun take(song: String, json: JSONObject) = Filed(fileOf(json), song, json.getInt("number"), json.getString("recorded"), json.optBoolean("sung_along"),
        json.number("overall"), json.number("pitch"), json.number("timing"), lines(json, "furthest"), lines(json, "closest"))

    private fun fileOf(take: JSONObject) = take.text("file") ?: "${take.getString("recorded")}/${take.getInt("number")}"

    private fun lines(json: JSONObject, name: String) = json.optJSONArray(name)?.objects().orEmpty().map {
        Line(it.getString("time"), it.getString("text"), it.getString("off"))
    }

    /** Brings what's changed on the Mac here, song by song: `going` is told how many are done, of how many. Waits. */
    fun refresh(mac: Mac, going: (Int, Int) -> Unit, main: (() -> Unit) -> Unit) {
        val theirs = mac.json("/library").getJSONArray("songs").objects()
        val before = known.objects().associateBy { it.getString("title") }
        fun as_of(entry: JSONObject?, name: String) = entry?.opt(name)?.toString()
        val changed = theirs.filter { before[it.getString("title")]?.toString() != it.toString() }
        if (changed.isEmpty() && before.size == theirs.size) return
        val now = before.toMutableMap()
        fun keep() {
            val entries = JSONArray(theirs.mapNotNull { now[it.getString("title")] })
            list.replace(entries.toString())
            known = entries
            val songs = songs()
            main { all = songs.map { song -> song.copy(takes = song.takes.filter { !later.deletes(song.title, it.file) }) } }  // since they were read
        }
        for ((done, entry) in changed.withIndex()) {
            going(done, changed.size)
            val title = entry.getString("title")
            val place = place(title).apply(File::mkdirs)
            try {
                val takes = mac.json("/library/song", "title" to title)
                synchronized(this) { place.resolve("takes.json").replace(takes.but { later.deletes(title, it) }.toString()) }
                if (entry.getBoolean("sung") && as_of(before[title], "reference_changed") != as_of(entry, "reference_changed")) {
                    for (part in listOf("band", "voice")) mac.file(place.resolve("$part.mp3"), "/sing/audio", "title" to title, "part" to part)
                    place.resolve("score.json").replace(mac.json("/sing/song", "title" to title).toString())
                }
            } catch (_: Refused) { continue }  // it's gone meanwhile: it's asked again the next time
            if (!entry.getBoolean("sung")) for (part in listOf("band.mp3", "voice.mp3", "score.json")) place.resolve(part).delete()
            now[title] = entry
            keep()
        }
        val titles = theirs.map { name(it.getString("title")) }.toSet()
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
        all = all.map { song -> if (song.title == take.song) song.copy(takes = song.takes.filter { it.file != take.file }) else song }
        recording(take).delete()
    }

    private fun JSONObject.but(gone: (String) -> Boolean) = put("takes", JSONArray(getJSONArray("takes").objects().filter { !gone(fileOf(it)) }))

    /** The song's takes are to be got again: the Mac couldn't do what was asked. */
    fun renew(title: String) { known.objects().find { it.getString("title") == title }?.put("renew", true) }

    private fun recording(take: Filed) = heard.resolve("${name("${take.song}/${take.file}")}.audio")

    /** The recording of a take, got from the Mac if it hasn't come yet. Waits. */
    fun audio(take: Filed, mac: Mac?): File {
        val file = recording(take)
        if (!file.exists()) (mac ?: throw IOException("not paired")).file(file, "/library/audio", "title" to take.song, "file" to take.file, "take" to "${take.number}")
        return file
    }

    /** The takes whose recording hasn't come yet, the latest first. Forgets the recordings of those there aren't any more. */
    fun unheard(): List<Filed> {
        val takes = all.flatMap(Song::takes)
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
        all = emptyList()
        folder.deleteRecursively()
        heard.deleteRecursively()
        folder.mkdirs()
        heard.mkdirs()
    }
}
