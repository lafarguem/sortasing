package io.github.lafarguem.zong.library

import android.net.Uri
import org.json.JSONObject
import uniffi.zong_core.Guess
import uniffi.zong_core.Hit
import uniffi.zong_core.guess
import uniffi.zong_core.original
import uniffi.zong_core.searches
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** Genius doesn't know that token. */
class WrongToken : IOException()

// Finds which song it is by its words, on genius.com. All this waits.

private fun ask(path: String, token: String): JSONObject {
    val connection = URL("https://api.genius.com/$path").openConnection() as HttpURLConnection
    connection.connectTimeout = 10_000
    connection.readTimeout = 10_000
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("User-Agent", "zong")
    if (connection.responseCode == 401) throw WrongToken()
    return JSONObject(connection.inputStream.use { it.readBytes().decodeToString() }).getJSONObject("response")
}

private fun JSONObject.hit() = Hit(getString("title"), getJSONObject("primary_artist").getString("name"), getLong("id"))

private fun search(text: String, token: String) =
    ask("search?q=${Uri.encode(text)}", token).getJSONArray("hits").objects().filter { it.getString("type") == "song" }.map { it.getJSONObject("result").hit() }

/** The likeliest song these lines are from, by who sang it first. */
fun identify(lines: List<String>, token: String): Guess? {
    val guess = guess(searches(lines).map { search(it, token) }) ?: return null
    val first = runCatching { original(ask("songs/${guess.id}", token).getJSONObject("song").toString(), guess.title) }.getOrNull()
    return if (first == null) guess else guess.copy(artist = first.artist, id = first.id)
}

/** Whether Genius knows it. Throws IOException if it couldn't be asked. */
fun works(token: String): Boolean = try { search("hello", token); true } catch (_: WrongToken) { false }
