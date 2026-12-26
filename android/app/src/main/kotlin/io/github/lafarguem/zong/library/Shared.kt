package io.github.lafarguem.zong.library

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import uniffi.zong_core.Marks
import uniffi.zong_core.usualMarks
import kotlin.math.abs

private const val TOKEN = "genius_token"

private fun Marks.json(): JSONObject = JSONObject()
    .put("pitch_best_cents", pitchBestCents).put("pitch_worst_cents", pitchWorstCents)
    .put("timing_best_percent", timingBestPercent).put("timing_worst_percent", timingWorstPercent)
    .put("melody_best_cents", melodyBestCents).put("melody_worst_cents", melodyWorstCents)
    .put("pitch_weight_percent", pitchWeightPercent)

private fun marks(json: JSONObject): Marks {
    val usual = usualMarks().json()
    fun number(name: String) = json.optDouble(name, usual.getDouble(name))
    return Marks(number("pitch_best_cents"), number("pitch_worst_cents"), number("timing_best_percent"), number("timing_worst_percent"),
        number("melody_best_cents"), number("melody_worst_cents"), number("pitch_weight_percent"))
}

/** The settings this phone and the Mac have in common: changed on either, they change on the other. */
class Shared(private val settings: SharedPreferences) {
    private var all by mutableStateOf(read("shared") ?: JSONObject())
    /** What finds the songs you haven't recorded yet, on Genius. */
    val token get() = all.text(TOKEN)
    val marks get() = marks(all)
    var refused by mutableStateOf(false); private set  // whether the Mac couldn't use what was changed here, and kept its own

    private fun read(name: String) = settings.getString(name, null)?.let(::JSONObject)
    private fun keep(changed: JSONObject) { all = changed; settings.edit { putString("shared", changed.toString()) } }

    fun change(token: String?) = keep(whole().put(TOKEN, token ?: JSONObject.NULL))
    fun change(marks: Marks) = keep(marks.json().put(TOKEN, token ?: JSONObject.NULL))

    private fun whole() = marks.json().put(TOKEN, token ?: JSONObject.NULL)

    /** Has both the same: what was changed here since the last time goes to the Mac, the rest comes from it. The first time,
     * the Mac's are kept, but for those only set here. Whether some came. */
    suspend fun sync(mac: Mac): Boolean {
        val theirs = try { withContext(Dispatchers.IO) { mac.json("/settings") } } catch (error: Refused) { if (error.status == 404) return false else throw error }
        val mine = whole()
        val before = read("synced settings")
        val usual = usualMarks().json().put(TOKEN, JSONObject.NULL)
        val changed = JSONObject()
        for (name in mine.keys()) {
            val here = if (before != null) !same(mine, before, name) else same(theirs, usual, name)
            if (here && !same(mine, theirs, name)) changed.put(name, mine.get(name))
        }
        if (changed.length() > 0) {
            refused = try { withContext(Dispatchers.IO) { mac.change(changed) }; false } catch (error: Refused) { if (error.status == 400) true else throw error }
            if (refused) for (name in changed.keys().asSequence().toList()) changed.remove(name)
        }
        val both = JSONObject()
        for (name in mine.keys()) both.put(name, (if (changed.has(name)) mine else theirs).get(name))
        val came = both.keys().asSequence().any { !same(both, mine, it) }
        // What's changed here since it was asked goes the next time.
        if (came && mine.toString() == whole().toString()) keep(both)
        settings.edit { putString("synced settings", both.toString()) }
        return came
    }

    /** There's no Mac anymore: they stay as they are here. */
    fun part() = settings.edit { remove("synced settings") }

    private fun same(one: JSONObject, other: JSONObject, name: String): Boolean {
        val (a, b) = one.get(name) to other.get(name)
        return if (a is Number && b is Number) abs(a.toDouble() - b.toDouble()) < 1e-6 else a == b
    }
}
