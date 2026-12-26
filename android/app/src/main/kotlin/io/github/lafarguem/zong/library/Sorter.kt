package io.github.lafarguem.zong.library

import android.app.Application
import android.app.ForegroundServiceStartNotAllowedException
import android.content.Intent
import android.net.ConnectivityManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.lafarguem.zong.sound.Listener
import io.github.lafarguem.zong.sound.Models
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.zong_core.Guess
import uniffi.zong_core.Listened
import uniffi.zong_core.compare
import uniffi.zong_core.limits
import uniffi.zong_core.matches
import uniffi.zong_core.remarks
import uniffi.zong_core.sameTitle
import uniffi.zong_core.scores
import android.util.Log
import java.io.IOException

/** Sorts takes on this phone, one at a time, and sets songs' originals in between: each is listened to, its song is recognized, and it's rated. When the Mac's there it's
 * left to do it, being ten times as fast (Sync). A SortingService keeps the app going meanwhile. */
class Sorter(private val app: Application, private val takes: Takes, private val songs: Songs, private val models: Models, private val listener: Listener,
             private val shared: Shared, private val preparer: Preparer, private val scope: CoroutineScope) {
    var alone: () -> Boolean = { true }  // whether the Mac isn't there to sort them
    /** Whether its models are to be downloaded, and that would be over mobile data: get() goes on. */
    var asks by mutableStateOf(false); private set
    private var agreed = false
    private var going: Job? = null
    private var now: Pair<String, Job>? = null  // the take being listened to, or the song whose original is

    /** Whether what's downloaded is paid for, or counted: mobile data. */
    val metered get() = app.getSystemService(ConnectivityManager::class.java).isActiveNetworkMetered

    val busy get() = going?.isActive == true

    private fun next() = takes.all.lastOrNull { it.state == State.Kept }.takeIf { alone() }

    fun soon() {
        if (busy || next() == null && preparer.next() == null) return
        asks = !models.ready && !agreed && metered
        if (asks) return
        val service = Intent(app, SortingService::class.java)
        try { app.startForegroundService(service) } catch (_: ForegroundServiceStartNotAllowedException) { return }  // once the app's opened again
        going = scope.launch {
            try {
                models.all.map { it.get() }.joinAll()
                while (models.ready) next()?.let { sort(it) } ?: preparer.next()?.let { prepare(it) } ?: break
            } finally { app.stopService(service) }
        }
    }

    fun get() { agreed = true; soon() }

    /** Stops where it is: the take is sorted another time. */
    fun stop() { going?.cancel() }

    /** The take is gone, or the original that was to be `title`'s. */
    fun forget(take: Take) = forget(take.id)
    fun forget(title: String) { now?.let { (what, doing) -> if (what == title) doing.cancel() } }

    private suspend fun prepare(coming: Coming) {
        val preparing = scope.launch { preparer.prepare(coming) }
        now = coming.title to preparing
        try { preparing.join() } catch (stopped: CancellationException) {
            preparing.cancel()
            preparer.again(coming)
            throw stopped
        } finally { now = null }
    }

    private suspend fun sort(take: Take) {
        takes.put(take.copy(state = State.Filing))
        val listening = scope.async { listener.listen(takes.file(take)) { share -> scope.launch { takes.progress(take.id, share) } } }
        now = take.id to listening
        try {
            val listened = listening.await() ?: return fail(take, NOTHING_HEARD)
            withContext(Dispatchers.IO) { takes.keep(take, listened) }
            if (take.song != null) file(take, listened, take.song) else recognize(take, listened)
        } catch (stopped: CancellationException) {
            if (!busy) { listening.cancel(); takes.put(take); throw stopped }
        } catch (error: Exception) {
            Log.w("zong", "a take couldn't be sorted", error)
            fail(take, "It couldn't be listened to")
        } finally { now = null }
    }

    private fun fail(take: Take, why: String) = takes.put(take.copy(state = State.Failed, why = why))

    /** Files it under its song, if the words are clearly those of one of yours, or of one Genius knows. If not, it's asked. */
    private suspend fun recognize(take: Take, listened: Listened) {
        val found = withContext(Dispatchers.IO) { matches(listened.heard.lines, songs.known()) }
        if (found.sure) return file(take, listened, found.ranked[0].title)
        val guess = shared.token?.let { token -> withContext(Dispatchers.IO) { runCatching { identify(listened.heard.lines, token) }.getOrNull() } }
        if (guess?.sure == true) return file(take, listened, guess)
        val limits = limits()
        val mine = found.ranked.take(limits.suggested.toInt()).filter { it.score > limits.suggestedScore && (guess == null || !sameTitle(it.title, guess.title)) }.map { it.title }
        takes.put(take.copy(state = State.Question, guess = guess, options = listOfNotNull(guess?.let { "${it.title} — ${it.artist}" }) + mine))
    }

    /** Says which song a take is: one of its options, a name, or none. */
    fun answer(take: Take, option: Int?, name: String?) {
        scope.launch {
            val listened = withContext(Dispatchers.IO) { takes.listened(take) } ?: return@launch takes.put(take.copy(state = State.Kept, options = emptyList(), guess = null))
            try {
                if (option == 0 && take.guess != null) file(take, listened, take.guess)
                else file(take, listened, (option?.let(take.options::get) ?: name)?.let { songs.named(it) })
            } catch (error: IOException) { Log.w("zong", "a take couldn't be filed", error) }  // the storage is full: it's still asked
        }
    }

    private suspend fun file(take: Take, listened: Listened, guess: Guess) {
        val song = withContext(Dispatchers.IO) { takes.keep(take, listened, guess); songs.named(guess) }
        file(take, listened, song)
    }

    /** Rates those sorted here again: what scores what has changed. */
    fun rate() {
        scope.launch {
            for (take in takes.all.filter { it.state == State.Filed && it.macId == null }) withContext(Dispatchers.IO) { takes.listened(take) }?.let { file(take, it, take.song) }
        }
    }

    private suspend fun file(take: Take, listened: Listened, song: String?) {
        val rated = withContext(Dispatchers.Default) {
            val comparison = song?.let(songs::original)?.heard?.let { compare(listened.heard, it) }
            val scores = scores(listened.pitch?.off, listened.tempo, comparison?.typical, shared.marks)
            val (furthest, closest) = comparison?.let(::remarks) ?: listOf(emptyList(), emptyList())
            fun lines(remarks: List<uniffi.zong_core.Remark>) = remarks.map { Line(it.time, it.text, it.off) }
            Rated(scores.overall, scores.pitch, scores.timing, lines(furthest), lines(closest))
        }
        takes.put(take.copy(state = State.Filed, song = song, options = emptyList(), guess = null, rated = rated))
    }
}
