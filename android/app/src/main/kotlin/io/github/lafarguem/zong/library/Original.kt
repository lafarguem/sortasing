package io.github.lafarguem.zong.library

import org.json.JSONArray
import org.json.JSONObject
import uniffi.zong_core.Heard
import uniffi.zong_core.Melody
import uniffi.zong_core.Note
import uniffi.zong_core.SungLine
import uniffi.zong_core.TabSyllable
import uniffi.zong_core.TabWord
import uniffi.zong_core.heardLines
import uniffi.zong_core.octaves
import uniffi.zong_core.tabLines
import uniffi.zong_core.writtenLines
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder

private const val HOP = 0.02  // seconds from one pitch to the next, in what's kept of a singer's
private const val SURE = 0.5f  // how sure the tracker is of a voice, for it to be drawn plainly, not faintly

class Word(val text: String, val start: Double, val end: Double, val letters: List<Pair<Int, Double>>)  // how many are sung by when
class Lyric(val text: String, val start: Double, val end: Double, val words: List<Word>)

/** What it takes to sing along to a song. */
class Score(val title: String, val lyrics: List<Lyric>, val octaves: Int, val notes: List<Note>, val contour: List<Float?>, val band: File, val voice: File) {
    val hop = HOP
    val sure = SURE
    val melody = Melody(notes, hop, contour)
}

/** The tab whose notes are followed: the `track` of those it has. */
data class Tab(val name: String, val source: String, val track: String, val tracks: List<String>)

/** What's shown of a song's original without reading it whole. */
data class About(val title: String, val name: String, val canSing: Boolean, val tab: Tab?) {
    fun json(): JSONObject = JSONObject().put("title", title).put("name", name).put("sung", canSing)
        .put("tab", tab?.let { JSONObject().put("name", it.name).put("source", it.source).put("track", it.track).put("tracks", JSONArray(it.tracks)) })

    companion object {
        fun of(folder: File): About? = runCatching {
            val json = JSONObject(folder.resolve("about.json").readText())
            About(json.getString("title"), json.getString("name"), json.getBoolean("sung"),
                json.optJSONObject("tab")?.let { Tab(it.getString("name"), it.getString("source"), it.getString("track"), it.getJSONArray("tracks").strings()) })
        }.getOrNull()
    }
}

/** A song's original, the recording its takes are rated against: its melody, its lyrics and its tab, timed in it, as the Mac writes them
 * (library.py), and its singer and its band apart, to sing along to. All in a `folder` of its own. Its functions wait. */
class Original private constructor(private val title: String, private val folder: File, val json: JSONObject) {
    /** What's heard in it. Null if that's from another version. */
    val heard: Heard? by lazy { heard(json.getJSONObject("melody")) }
    private val pitch: List<Float?> by lazy {
        json.optJSONArray("contour")?.let { all -> (0 until all.length()).map { if (all.isNull(it)) null else all.getDouble(it).toFloat() } }.orEmpty()
    }

    /** Its singer's pitch all through, as the core takes it. */
    val contour: ByteArray get() = ByteBuffer.allocate(pitch.size * Float.SIZE_BYTES).order(ByteOrder.LITTLE_ENDIAN).apply { for (one in pitch) putFloat(one ?: Float.NaN) }.array()

    private fun part(name: String) = part(folder, name)

    /** `takes`: yours, the oldest first, to have the melody where your voice is. */
    fun score(takes: List<Heard>, otherwise: Int): Score = Score(title, lyrics(lines()), if (takes.isEmpty()) otherwise else octaves(contour, takes),
        json.optJSONObject("tab")?.getJSONArray("notes")?.arrays()?.map { Note(it.getDouble(0), it.getDouble(1), it.getDouble(2).toFloat()) }.orEmpty(), pitch, part("band")!!, part("voice")!!)

    /** The lines shown: its lyrics as written; else the words its tab writes under its notes; else the words heard. */
    private fun lines(): JSONArray = json.optJSONObject("lyrics")?.optJSONArray("lines")?.takeIf { it.length() > 0 }
        ?: (tabLines(tabWords()).ifEmpty { heardLines(heard!!) }).json()

    private fun tabWords(): List<TabWord> = json.optJSONObject("tab")?.optJSONArray("words")?.arrays().orEmpty().map { word ->
        TabWord(word.getString(0), word.getDouble(1), word.getDouble(2), word.getJSONArray(3).arrays().map { TabSyllable(it.getString(0), it.getDouble(1)) })
    }

    /** Follows a tab's notes, or its singer (null). Its lyrics are timed by the words written under them. */
    fun follow(tab: Laid?) {
        if (tab == null) json.remove("tab") else json.put("tab", JSONObject().put("file", tab.source).put("name", tab.name).put("track", tab.placed.track)
            .put("notes", JSONArray(tab.placed.notes.map { JSONArray(listOf(it.start, it.end, it.pitch.toDouble())) }))
            .put("share", Math.round(tab.placed.share * 1000) / 1000.0).put("key", tab.placed.key).put("tracks", JSONArray(tab.placed.tracks))
            .put("words", JSONArray(tab.placed.words.orEmpty().map { word -> JSONArray(listOf(word.text, word.start, word.end, JSONArray(word.syllables.map { JSONArray(listOf(it.text, it.start)) }))) })))
        json.optJSONObject("lyrics")?.optJSONArray("text")?.let { write(json.getJSONObject("lyrics").getString("from"), it.strings()) }
    }

    /** Has its lyrics as written `from` a page: they're only shown if they're what's sung. */
    fun write(from: String, text: List<String>) {
        json.put("lyrics", JSONObject().put("from", from).put("text", JSONArray(text)).put("lines", writtenLines(text, heard!!, tabWords()).orEmpty().json()))
    }

    fun save(): About {
        val tab = json.optJSONObject("tab")?.let {
            val source = it.getString("file")
            Tab(it.text("name") ?: if (tabId(source) != null) "Songsterr" else source.substringAfterLast('/'), source, it.getString("track"), it.optJSONArray("tracks")?.strings().orEmpty())
        }
        val about = About(title, json.text("title") ?: json.getString("file").substringAfterLast('/'), pitch.isNotEmpty() && part("band") != null && part("voice") != null, tab)
        folder.resolve("original.json").replace(json.toString())
        folder.resolve("about.json").replace(about.json().toString())
        return about
    }

    companion object {
        fun part(folder: File, name: String) = folder.listFiles()?.find { it.nameWithoutExtension == name && it.extension != "part" }
        fun of(title: String, folder: File, json: JSONObject) = Original(title, folder, json)
        /** Null if there's none in it, or it can't be read. */
        fun of(title: String, folder: File): Original? = runCatching { Original(title, folder, JSONObject(folder.resolve("original.json").readText())) }.getOrNull()
    }
}

private fun List<SungLine>.json() = JSONArray(map { line ->
    JSONObject().put("text", line.text).put("start", line.start).put("end", line.end).put("words", JSONArray(line.words.map { word ->
        JSONArray(listOf(word.text, word.start, word.end) + if (word.syllables.isEmpty()) emptyList() else listOf(JSONArray(word.syllables.map { JSONArray(listOf(it.letters.toInt(), it.since)) })))
    }))
})

private fun lyrics(lines: JSONArray) = lines.objects().map { line ->
    Lyric(line.getString("text"), line.getDouble("start"), line.getDouble("end"), line.getJSONArray("words").arrays().map { word ->
        Word(word.getString(0), word.getDouble(1), word.getDouble(2), word.optJSONArray(3)?.arrays().orEmpty().map { it.getInt(0) to it.getDouble(1) })
    })
}
