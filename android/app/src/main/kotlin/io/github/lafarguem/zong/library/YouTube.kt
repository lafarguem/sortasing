package io.github.lafarguem.zong.library

import android.app.Application
import android.content.SharedPreferences
import androidx.core.content.edit
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLException
import com.yausername.youtubedl_android.YoutubeDLRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.UUID
import kotlin.time.Duration.Companion.days
import kotlin.time.Duration.Companion.seconds

data class Video(val link: String, val title: String, val channel: String, val seconds: Double?)

private val AGAIN = listOf(3.seconds, 10.seconds)  // before each download tried again
private val PASSING = Regex("HTTP Error (403|429|5\\d\\d)|timed out|Connection (reset|aborted)|IncompleteRead|Read timed", RegexOption.IGNORE_CASE)  // what going again can get past
private val UPDATED = 7.days

/** Finds songs' originals on YouTube, with yt-dlp, as the Mac does (youtube.py). YouTube keeps changing: yt-dlp is updated once a
 * week when it's used, and when YouTube turns it away. */
class YouTube(private val app: Application, private val settings: SharedPreferences) {
    private val program = YoutubeDL.getInstance()

    suspend fun search(query: String): List<Video> {
        val found = run(YoutubeDLRequest("ytsearch6:$query").addOption("--flat-playlist").addOption("--dump-json"))
        return found.lines().filter { it.startsWith("{") }.map(::JSONObject).mapNotNull { video ->
            Video(video.text("webpage_url") ?: video.text("url") ?: return@mapNotNull null, video.text("title") ?: return@mapNotNull null,
                video.text("channel") ?: video.text("uploader") ?: "", video.number("duration"))
        }
    }

    /** Gets a video's sound in `folder`, as it is on YouTube: the file, and what the video is called. */
    suspend fun download(link: String, folder: File, progress: (Float) -> Unit): Pair<File, String> {
        val asked = { YoutubeDLRequest(link).addOption("--no-playlist").addOption("--no-simulate").addOption("--print", "title").addOption("--progress").addOption("--newline")
            .addOption("-f", "bestaudio[ext=m4a]/bestaudio").addOption("-o", "$folder/recording.%(ext)s") }
        fun files() = folder.listFiles { file -> file.name.startsWith("recording.") }.orEmpty()
        for (pause in AGAIN + null) {
            files().forEach(File::delete)  // a part of the last try
            try {
                val title = run(asked(), progress).lines().firstOrNull { it.isNotBlank() && !it.startsWith("[") }
                return (files().firstOrNull { it.extension != "part" } ?: throw IOException("nothing was saved")) to (title ?: link)
            } catch (error: IOException) {
                if (pause == null || !PASSING.containsMatchIn(error.message.orEmpty())) throw error
                if ("403" in error.message!!) update()
                delay(pause)
            }
        }
        error("unreachable")
    }

    private suspend fun run(asked: YoutubeDLRequest, progress: (Float) -> Unit = {}): String = withContext(Dispatchers.IO) {
        try {
            program.init(app)
            if (System.currentTimeMillis() - settings.getLong("yt-dlp", 0) > UPDATED.inWholeMilliseconds) update()
            val id = UUID.randomUUID().toString()
            suspendCancellableCoroutine { going ->
                going.invokeOnCancellation { program.destroyProcessById(id) }
                going.resumeWith(runCatching { program.execute(asked, id) { percent, _, _ -> progress((percent / 100).coerceIn(0f, 1f)) }.out })
            }
        } catch (error: YoutubeDLException) { throw IOException(error.message?.lines()?.lastOrNull { "ERROR" in it }?.substringAfter("ERROR: ") ?: "yt-dlp failed", error) }
    }

    /** The one there may still do if it can't be. */
    private fun update() {
        try { program.updateYoutubeDL(app, YoutubeDL.UpdateChannel.STABLE); settings.edit { putLong("yt-dlp", System.currentTimeMillis()) } } catch (_: YoutubeDLException) {}
    }
}
