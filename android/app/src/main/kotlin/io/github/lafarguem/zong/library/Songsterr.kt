package io.github.lafarguem.zong.library

import android.net.Uri
import org.json.JSONObject
import uniffi.zong_core.Placed
import uniffi.zong_core.SongsterrSong
import uniffi.zong_core.Unusable
import uniffi.zong_core.place
import uniffi.zong_core.songsterrFound
import uniffi.zong_core.songsterrSong
import uniffi.zong_core.songsterrTracks
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

// Songs' tabs, on songsterr.com, as the Mac gets them (songsterr.py). All this waits, and throws IOException when it can't be reached.

private const val API = "https://www.songsterr.com/api"
private val PLACES = listOf("https://dqsljvtekg760.cloudfront.net", "https://d3d3l6a6rcgkaf.cloudfront.net")  // where the tabs are
private const val MOST = 3  // tabs of a song that are tried

fun read(link: String): String {
    val connection = URL(link).openConnection() as HttpURLConnection
    connection.connectTimeout = 15_000
    connection.readTimeout = 15_000
    connection.setRequestProperty("User-Agent", "zong")
    if (connection.responseCode != 200) throw IOException("HTTP ${connection.responseCode}")
    return connection.inputStream.use { it.readBytes().decodeToString() }
}

/** A tab laid over a song's recording, and what it's called. */
class Laid(val source: String, val name: String, val placed: Placed)

/** The first of a song's tabs that follows its melody (`contour`). Null if there's none. */
fun findTab(title: String, artist: String?, contour: ByteArray): Laid? =
    songsterrFound(read("$API/songs?size=20&pattern=${Uri.encode(listOfNotNull(artist, title).joinToString(" "))}"), title, artist).take(MOST)
        .firstNotNullOfOrNull { try { layTab(it, contour) } catch (_: Unusable) { null } }

/** One of them, by its number: the track named so, or the one that fits. Null if none does. */
fun layTab(id: Long, contour: ByteArray, track: String? = null): Laid? {
    val tab = songsterrSong(read("$API/meta/$id"), id)
    val parts = tab.tracks.filter { !it.drums }.sortedBy { it.part }.mapNotNull { part -> written(tab, part.part)?.let { part to it } }
    if (parts.isEmpty()) throw IOException("its tracks couldn't be downloaded")
    val placed = place(songsterrTracks(parts.map { it.first }, parts.map { it.second }), contour, track) ?: return null
    return Laid(tab.url ?: "songsterr:$id", listOfNotNull(tab.title, tab.artist.ifEmpty { null }).joinToString(" by "), placed)
}

private fun written(tab: SongsterrSong, part: Long): String? =
    PLACES.firstNotNullOfOrNull { place -> runCatching { read("$place/${tab.id}/${tab.revision}/${tab.image}/$part.json").also(::JSONObject) }.getOrNull() }

/** The number of a tab on Songsterr, by where it's from. Null if it's from a file. */
fun tabId(source: String): Long? = Regex("^(?:https://www\\.songsterr\\.com/.*-s|songsterr:)(\\d+)$").find(source)?.groupValues?.get(1)?.toLong()
