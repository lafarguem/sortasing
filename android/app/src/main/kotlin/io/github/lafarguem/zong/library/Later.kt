package io.github.lafarguem.zong.library

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** Something done here that the Mac is to do too: what it's asked, and with what. */
data class Change(val path: String, val what: Map<String, Any>) {
    companion object {
        /** A take of the library, or one sent from here (wherever it is there by now), goes in the Mac's Trash. */
        fun deleted(title: String, file: String) = Change("/library/delete", mapOf("title" to title, "file" to file))
        const val DELETE = "/takes/delete"
        fun deleted(take: Take) = Change(DELETE, mapOf("as" to take.id))
        /** A take sent from here that couldn't be filed: the Mac tries once more. */
        fun again(take: Take) = Change("/takes/again", mapOf("as" to take.id))
        fun original(title: String) = Change("/library/original/delete", mapOf("title" to title))
        fun answered(macId: String, answer: Map<String, Any>) = Change("/takes/${Uri.encode(macId)}/answer", answer)
    }
}

/** What was done here that the Mac hasn't been told yet, the oldest first. */
class Later(private val file: File) {
    @Volatile var all = runCatching { JSONArray(file.readText()).objects().map { Change(it.getString("path"), it.getJSONObject("what").run { keys().asSequence().associateWith(::get) }) } }
        .getOrDefault(emptyList()); private set

    @Synchronized fun add(change: Change) = keep(all + change)
    @Synchronized fun done(change: Change) = keep(all - change)
    @Synchronized fun clear() = keep(emptyList())

    fun deletes(title: String, take: String) = Change.deleted(title, take) in all
    fun drops(original: String) = Change.original(original) in all
    fun answers(macId: String?) = macId != null && all.any { it.path == Change.answered(macId, emptyMap()).path }

    fun retries(take: Take) = Change.again(take) in all

    private fun keep(changes: List<Change>) {
        file.replace(JSONArray(changes.map { JSONObject().put("path", it.path).put("what", JSONObject(it.what)) }).toString())
        all = changes
    }
}
