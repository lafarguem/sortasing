package io.github.lafarguem.zong.library

import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONArray
import org.json.JSONObject
import uniffi.zong_core.Guess
import uniffi.zong_core.Known
import uniffi.zong_core.sameTitle
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.util.Locale
import android.util.Log

private const val RENEW = "renew"  // on a song as the Mac listed it: it's to be got again
private val NOTHING = Rated(null, null, null, emptyList(), emptyList())
private val STAMP = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm", Locale.US)  // as the Mac writes when a take was recorded

fun stamp(at: Long): String = STAMP.format(Instant.ofEpochMilli(at).atZone(ZoneId.systemDefault()))

/** Null if it isn't written so: a file named otherwise on the Mac. */
fun stamped(recorded: String): Long? =
    try { LocalDateTime.parse(recorded, STAMP).atZone(ZoneId.systemDefault()).toInstant().toEpochMilli() } catch (_: DateTimeParseException) { null }

/** A take in the library: `file` is its name in the Mac's (an older Zong doesn't say it), or its id if it's only on this phone, as `here`. */
data class Filed(
    val file: String,
    val song: String, val number: Int, val recorded: String, val sungAlong: Boolean, val rated: Rated, val here: Take? = null)

/** Which of a song's takes are looked at. */
enum class Kind(val said: String) {
    All("All"), Alone("On your own"), Along("◇ Sung along");

    /** Those of this kind; all of them when there aren't both: there's nothing to pick then. */
    fun of(takes: List<Filed>) = if (this == All || !mixed(takes)) takes else takes.filter { it.sungAlong == (this == Along) }

    companion object { fun mixed(takes: List<Filed>) = takes.any(Filed::sungAlong) && !takes.all(Filed::sungAlong) }
}

data class Song(val title: String, val takes: List<Filed>, val original: About? = null) {  // the oldest first
    val canSing get() = original?.canSing == true
    val rating get() = (takes.lastOrNull { !it.sungAlong } ?: takes.lastOrNull())?.rated?.overall
}

/** What a song's folders are called. */
fun hashed(title: String) = MessageDigest.getInstance("SHA-256").digest(title.toByteArray()).take(12).joinToString("") { "%02x".format(it) }

/** The library: the takes sorted and the originals set on this phone, and the Mac's, which is all here, recordings too, once they've come. */
class Songs(private val folder: File, private val heard: File, private val later: Later, private val takes: Takes, private val originals: Originals) {
    private var theirs by mutableStateOf(emptyList<Song>())
    val all by derivedStateOf {
        val here = takes.all.filter { it.state == State.Filed && it.song != null }.groupBy { it.song!! }
        val titles = (theirs.map(Song::title) + here.keys + originals.kept.keys + originals.coming.map(Coming::title)).distinct().sortedBy(String::lowercase)
        titles.map { title ->
            val song = (theirs.find { it.title == title } ?: Song(title, emptyList())).let { originals.kept[title]?.let { mine -> it.copy(original = mine) } ?: it }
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
    val bytes get() = originals.bytes + (folder.walk() + heard.walk()).filter(File::isFile).sumOf(File::length)

    private fun place(title: String) = folder.resolve(hashed(title))

    private fun songs() = known.objects().mapNotNull { entry ->
        runCatching {
            val title = entry.getString("title")
            val takes = JSONObject(place(title).resolve("takes.json").readText()).getJSONArray("takes").objects().map { take(title, it) }
            Song(title, takes, About.of(place(title)))
        }.onFailure {
            Log.w("zong", "a song can't be read", it)
            entry.put(RENEW, true)
        }.getOrNull()
    }

    private fun take(song: String, json: JSONObject) = Filed(fileOf(json), song, json.getInt("number"), json.getString("recorded"), json.optBoolean("sung_along"), Rated.from(json))

    private fun fileOf(take: JSONObject) = take.text("file") ?: "${take.getString("recorded")}/${take.getInt("number")}"

    /** One of your songs, however its name is typed, or a new one. */
    fun named(name: String): String {
        val new = name.replace(Regex("[/:\\\\]"), "-").trim { it.isWhitespace() || it == '.' }.replace(Regex("\\s+"), " ")  // it names a folder on the Mac
        return all.find { it.title.equals(new, ignoreCase = true) }?.title ?: new
    }

    /** What's been heard of each song, to recognize it by: in its takes, or in its original if it has none. Waits. */
    fun known(): List<Known> = all.map { song ->
        val lines = known(song.title)?.getJSONArray("heard")?.strings().orEmpty() + listened(song).map { it.lines.joinToString(" ") }
        Known(song.title, lines.ifEmpty { listOfNotNull(original(song.title)?.heard?.lines?.joinToString(" ")) })
    }

    /** In its takes sorted here. */
    private fun listened(song: Song) = song.takes.mapNotNull { take -> take.here?.let(takes::listened)?.heard }

    /** The one Genius knows as that, whatever you've named it. Waits. */
    fun named(guess: Guess): String = all.find { known(it.title)?.optLong("genius_id") == guess.id }?.title ?: named(guess.title)

    private fun known(title: String) = runCatching { JSONObject(place(title).resolve("known.json").readText()) }.getOrNull()

    /** Which song it is on Genius, and who sings it, if that's known. Waits. */
    fun geniusId(title: String): Long? = known(title)?.number("genius_id")?.toLong() ?: guess(title)?.id
    fun artist(title: String): String? = originals.place(title).resolve("artist").takeIf(File::exists)?.readText() ?: known(title)?.text("artist") ?: guess(title)?.artist
    private fun guess(title: String) = takes.all.firstNotNullOfOrNull { take -> take.guess?.takeIf { take.song == title && take.state == State.Filed && sameTitle(it.title, title) } }

    /** Its original, wherever it was set. Waits. */
    fun original(title: String): Original? = Original.of(title, if (title in originals.kept) originals.place(title) else place(title))

    /** The same, to be changed: the Mac's is brought among this phone's own. Waits. */
    fun own(title: String): Original? {
        val mine = originals.place(title)
        if (title !in originals.kept) {
            mine.deleteRecursively()
            mine.mkdirs()
            // Without its about.json, which is written once it's changed: until then it isn't one of this phone's own.
            val parts = listOf(place(title).resolve("original.json")) + listOf("band", "voice").mapNotNull { Original.part(place(title), it) }
            for (file in parts) if (file.exists()) file.copyTo(mine.resolve(file.name))
        }
        return Original.of(title, mine)
    }

    /** What it takes to sing along to it. Waits. */
    fun score(title: String): Score {
        val original = original(title) ?: throw IOException("it has no original")
        return original.score(this[title]?.let(::listened).orEmpty(), known(title)?.number("octaves")?.toInt() ?: 0)
    }

    fun hasOriginal(title: String) = theirs.any { it.title == title && it.original != null }  // the Mac's

    /** It's to have no original any more, here and on the Mac. */
    fun removeOriginal(title: String) {
        originals.drop(title)
        originals.forget(title)
        if (theirs.none { it.title == title && it.original != null }) return
        later.add(Change.original(title))
        clearOriginal(place(title))
        theirs = theirs.map { if (it.title == title) it.copy(original = null) else it }
    }

    private fun clearOriginal(place: File) { for (file in listOf("original.json", "about.json", "band.mp3", "voice.mp3")) place.resolve(file).delete() }

    /** Brings what's changed on the Mac here, song by song: `going` is told how many are done, of how many. Whether something had. Waits. */
    fun refresh(mac: Mac, going: (Int, Int) -> Unit, main: (() -> Unit) -> Unit): Boolean {
        val listed = mac.json("/library").getJSONArray("songs").objects()
        val before = known.objects().associateBy { it.getString("title") }
        fun as_of(entry: JSONObject?, name: String) = entry?.opt(name)?.toString()
        val changed = listed.filter { !place(it.getString("title")).run { resolve("known.json").exists() && resolve("about.json").exists() == it.getBoolean("original") } || before[it.getString("title")]?.toString() != it.toString() }
        if (changed.isEmpty() && before.size == listed.size) return false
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
                place.resolve("known.json").replace(known.toString())
                if (entry.getBoolean("original") && !later.drops(title) && (as_of(before[title], "original_changed") != as_of(entry, "original_changed") || !place.resolve("about.json").exists())) {
                    if (entry.getBoolean("sung")) for (part in listOf("band", "voice")) mac.file(place.resolve("$part.mp3"), "/sing/audio", "title" to title, "part" to part)
                    Original.of(title, place, mac.json("/library/original", "title" to title)).save()
                }
            } catch (_: Refused) { continue }  // it's gone meanwhile: it's asked again the next time
            if (!entry.getBoolean("original")) clearOriginal(place)
            now[title] = entry
            keep()
        }
        val titles = listed.map { hashed(it.getString("title")) }.toSet()
        folder.listFiles().orEmpty().filter { it.isDirectory && it.name !in titles }.forEach(File::deleteRecursively)
        keep()
        return true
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
    fun renew(title: String) { known.objects().find { it.getString("title") == title }?.put(RENEW, true) }

    private fun recording(take: Filed) = heard.resolve("${hashed("${take.song}/${take.file}")}.sound")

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
