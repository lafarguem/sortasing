package io.github.lafarguem.zong.library

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONObject
import java.io.File

/** Where an original is, on its way to be a song's: `Waiting` its turn, `Getting` it from YouTube, `Listening` to it. `Unlike`: it doesn't
 * sound like your takes, and it's asked whether to use it. */
enum class Stage { Waiting, Getting, Listening, Unlike, Failed }

/** An original being set: `link` is where it's from, on YouTube, unless it was a file. */
data class Coming(val title: String, val artist: String?, val link: String?, val name: String?, val stage: Stage = Stage.Waiting,
                  val why: String? = null, val likeliest: String? = null)

/** The originals set on this phone, until the Mac has them (for good, without a Mac), and those on their way. Used from the main thread. */
class Originals(private val folder: File) {
    var kept by mutableStateOf(emptyMap<String, About>()); private set
    var coming by mutableStateOf(emptyList<Coming>()); private set  // the oldest first
    private val shares = mutableStateMapOf<String, Float>()

    init {
        folder.mkdirs()
        val (new, old) = folder.listFiles().orEmpty().sortedBy(File::lastModified).partition { it.name.endsWith(NEW) }
        kept = old.mapNotNull(About::of).associateBy(About::title)
        coming = new.mapNotNull(::read).map { if (it.stage == Stage.Getting || it.stage == Stage.Listening) it.copy(stage = Stage.Waiting) else it }  // the app was cut short
    }

    val bytes get() = folder.walk().filter(File::isFile).sumOf(File::length)
    fun place(title: String) = folder.resolve(hashed(title))
    /** Where one on its way is. */
    fun desk(title: String) = folder.resolve(hashed(title) + NEW)
    fun coming(title: String) = coming.find { it.title == title }

    fun progress(coming: Coming): Float = shares[coming.title] ?: 0f
    fun progress(title: String, share: Float) { if (coming(title) != null) shares[title] = share }

    /** Has one set, instead of the one that was on its way. */
    fun add(new: Coming) {
        drop(new.title)
        desk(new.title).mkdirs()
        coming = coming + new
        write(new)
    }

    fun put(now: Coming) {
        if (coming(now.title) == null) return  // dropped meanwhile
        shares.remove(now.title)
        coming = coming.map { if (it.title == now.title) now else it }
        write(now)
    }

    fun drop(title: String) {
        coming = coming.filter { it.title != title }
        shares.remove(title)
        desk(title).deleteRecursively()
    }

    /** It's all there: it's the song's now. */
    fun arrived(title: String) {
        val (desk, place) = desk(title) to place(title)
        val about = About.of(desk) ?: return
        place.deleteRecursively()
        desk.renameTo(place)
        place.resolve("coming.json").delete()
        coming = coming.filter { it.title != title }
        shares.remove(title)
        keep(about)
    }

    fun keep(about: About) { sent(about.title, null); kept = kept + (about.title to about) }

    fun forget(title: String) {
        kept = kept - title
        place(title).deleteRecursively()
    }

    /** Whether the Mac has it as it is: it only has to come back from there. */
    fun sent(title: String) = place(title).resolve("sent").let { it.exists() && it.readText() == stamp(title) }
    fun sent(title: String, stamp: String?) { place(title).resolve("sent").run { if (stamp == null) delete() else writeText(stamp) } }
    fun stamp(title: String) = "${place(title).resolve("original.json").lastModified()}"

    private fun write(coming: Coming) = desk(coming.title).resolve("coming.json").replace(JSONObject().put("title", coming.title).put("artist", coming.artist).put("link", coming.link)
        .put("name", coming.name).put("stage", coming.stage.name).put("why", coming.why).put("likeliest", coming.likeliest).toString())

    private fun read(folder: File): Coming? = runCatching {
        val json = JSONObject(folder.resolve("coming.json").readText())
        Coming(json.getString("title"), json.text("artist"), json.text("link"), json.text("name"), Stage.valueOf(json.getString("stage")), json.text("why"), json.text("likeliest"))
    }.getOrNull()

    private companion object { const val NEW = ".new" }
}
