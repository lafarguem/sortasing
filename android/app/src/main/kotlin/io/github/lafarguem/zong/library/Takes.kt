package io.github.lafarguem.zong.library

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONArray
import org.json.JSONObject
import uniffi.zong_core.mend
import java.io.File
import java.util.UUID

/** One of a take's recordings: what a microphone heard of it. A take has one; two microphones at once would make two. */
data class Track(val file: String, val microphone: String)

/** Where a take recorded here is: `Recording`, `Kept` (to be sent), then as the Mac says. */
enum class State { Recording, Kept, Waiting, Filing, Question, Failed, Filed }

/** A take recorded on this phone, until the Mac has filed it. */
data class Take(
    val id: String, val started: Long, val seconds: Double, val song: String?, val tracks: List<Track>, val state: State,
    val options: List<String> = emptyList(),  // which song it could be, when that's asked
    val macId: String? = null,  // what the Mac calls it, to be answered
    val number: Int? = null, val rating: Double? = null)  // once it's filed

private const val SHORTEST = 1.5  // seconds: less is a slip of the finger

/** The takes this phone holds, the latest first, each in a folder of its own. Used from the main thread. */
class Takes(private val folder: File) {
    var all by mutableStateOf(emptyList<Take>()); private set

    init {
        folder.mkdirs()
        all = folder.listFiles().orEmpty().mapNotNull(::read).sortedByDescending(Take::started)
        for (take in all) if (take.state == State.Recording) end(take)  // the app was cut short
    }

    fun file(take: Take, track: Int = 0) = folder.resolve(take.id).resolve(take.tracks[track].file)
    operator fun get(id: String) = all.find { it.id == id }

    fun begin(song: String?, microphone: String): Take {
        val take = Take(UUID.randomUUID().toString(), System.currentTimeMillis(), 0.0, song, listOf(Track("1.wav", microphone)), State.Recording)
        folder.resolve(take.id).mkdirs()
        write(take)
        all = listOf(take) + all
        return take
    }

    /** Its recording is over. Null if it's too short to be one. */
    fun end(take: Take): Take? {
        val seconds = runCatching { take.tracks.indices.maxOf { mend(file(take, it).path) } }.getOrDefault(0.0)
        if (seconds < SHORTEST) { delete(take.id); return null }
        return take.copy(seconds = seconds, state = State.Kept).also(::put)
    }

    fun put(take: Take) {
        if (all.none { it.id == take.id } || get(take.id) == take) return  // deleted meanwhile, or the same
        write(take)
        all = all.map { if (it.id == take.id) take else it }
    }

    fun delete(id: String) {
        folder.resolve(id).deleteRecursively()
        all = all.filter { it.id != id }
    }

    private fun write(take: Take) = folder.resolve(take.id).resolve("take.json").replace(JSONObject()
        .put("started", take.started).put("seconds", take.seconds).put("song", take.song).put("state", take.state.name)
        .put("tracks", JSONArray(take.tracks.map { JSONObject().put("file", it.file).put("microphone", it.microphone) }))
        .put("options", JSONArray(take.options)).put("macId", take.macId).put("number", take.number).put("rating", take.rating).toString())

    private fun read(folder: File): Take? = runCatching {
        val json = JSONObject(folder.resolve("take.json").readText())
        Take(folder.name, json.getLong("started"), json.getDouble("seconds"), json.text("song"),
            json.getJSONArray("tracks").objects().map { Track(it.getString("file"), it.getString("microphone")) }, State.valueOf(json.getString("state")),
            json.getJSONArray("options").strings(), json.text("macId"), json.number("number")?.toInt(), json.number("rating"))
    }.getOrNull()
}
