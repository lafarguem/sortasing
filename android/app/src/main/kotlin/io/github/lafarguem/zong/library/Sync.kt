package io.github.lafarguem.zong.library

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.selects.onTimeout
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import kotlin.time.Duration.Companion.seconds

private const val UNSORTED = "Unsorted"  // the song of those that have none, for the Mac
const val NOTHING_HEARD = "No singing is heard in it"

/** Keeps this phone and the Mac the same, while the app is open and the Mac's there: takes and what was done here go to the Mac,
 * songs, ratings and recordings come back. Nothing here waits for it. */
class Sync(private val settings: SharedPreferences, private val takes: Takes, private val songs: Songs, private val originals: Originals, private val later: Later, private val sorter: Sorter,
           private val shared: Shared, private val scope: CoroutineScope) {
    var link by mutableStateOf(settings.getString("mac", null)?.let(Link::from)); private set
    var there by mutableStateOf(false); private set  // whether the Mac answered, the last time
    var refused by mutableStateOf(false); private set  // whether it said it doesn't know this phone
    var getting by mutableStateOf<Pair<Int, Int>?>(null); private set  // how many of the songs that changed have come
    var asked by mutableStateOf<Asked?>(null); private set  // how syncing goes, when you ask for it
    var synced by mutableLongStateOf(settings.getLong("synced", 0)); private set
    var mac: Mac? = link?.let(::Mac); private set
    private val unwanted = mutableSetOf<Pair<String, String>>()  // the originals the Mac couldn't use, and since when they're so
    private val soon = Channel<Unit>(Channel.CONFLATED)
    private val changed = Channel<Unit>(Channel.CONFLATED)  // there may be recordings to get
    private var going: Job? = null

    /** Whether the code was the Mac's. */
    fun pair(code: String): Boolean {
        val link = Link.from(code) ?: return false
        settings.edit { putString("mac", code) }
        this.link = link
        mac = Mac(link)
        refused = false
        soon()
        return true
    }

    fun unpair() {
        settings.edit { remove("mac"); remove("synced") }
        link = null
        mac = null
        there = false
        synced = 0
        later.clear()
        shared.part()
        songs.clear()
        // The Mac doesn't say any more what becomes of those sent: they're this phone's to sort.
        for (take in takes.all) if (take.macId != null)
            takes.put(if (take.state == State.Filed) take.copy(macId = null) else take.copy(state = State.Kept, macId = null, options = emptyList(), why = null))
        if (going != null) { stop(); start() }  // it may be in the middle of a round
    }

    fun soon() { soon.trySend(Unit) }

    enum class Asked { Going, Done, Away }

    /** You ask for it: how it went is said for a moment. */
    fun now() {
        asked = Asked.Going
        unwanted.clear()
        soon()
    }

    private fun answer() {
        scope.launch {
            delay(500)  // or it would only blink
            asked = if (there) Asked.Done else Asked.Away
            delay(3000)
            if (asked != Asked.Going) asked = null
        }
    }

    /** From when the app is opened to when it's left. */
    fun start() {
        if (going == null) going = scope.launch {
            launch { while (true) { round(); rest() } }
            launch { for (now in changed) hear() }
        }
    }
    fun stop() { going?.cancel(); going = null }

    private suspend fun rest() {
        val busy = there && takes.all.any { it.state in setOf(State.Kept, State.Waiting, State.Filing) }
        select { soon.onReceive {}; onTimeout(if (busy) 2.seconds else if (there) 15.seconds else 5.seconds) {} }
    }

    private suspend fun round() {
        val mac = mac ?: return sorter.soon()
        val wanted = asked == Asked.Going
        try {
            withContext(Dispatchers.IO) { mac.find() }
            there = true
            refused = false
            if (shared.sync(mac)) sorter.rate()
            for (change in later.all) tell(mac, change)
            for (take in takes.all.filter { it.state == State.Kept || it.state == State.Filed && it.macId == null }.reversed()) if (takes[take.id] != null) send(mac, take)
            for (title in originals.kept.keys) if (!originals.sent(title) && title to originals.stamp(title) !in unwanted) give(mac, title)
            follow(mac)
            val renewed = withContext(Dispatchers.IO) { songs.refresh(mac, { done, of -> scope.launch { getting = done to of } }) { scope.launch { if (mac === this@Sync.mac) it() } } }
            if (renewed || wanted) for (take in takes.all) if (take.state == State.Filed && take.macId != null && take.song == null) learn(take, sent(mac, take))  // it may have a song there by now
            for (take in takes.all) if (take.state == State.Filed && take.macId != null && take.song != null && songs[take.song]?.takes?.none { it.here?.id == take.id } == true) takes.delete(take.id)  // the library has it
            for (title in originals.kept.keys) if (originals.sent(title) && songs.hasOriginal(title)) originals.forget(title)  // it's come back
            sorter.soon()  // for the originals
            changed.trySend(Unit)
            synced = System.currentTimeMillis()
            settings.edit { putLong("synced", synced) }
        } catch (error: Refused) {
            if (error.status == 403) { there = false; refused = true }
        } catch (_: IOException) {
            there = false
            sorter.soon()
        } finally {
            getting = null
            if (wanted) answer()
        }
    }

    /** Has the Mac do what was done here. */
    private suspend fun tell(mac: Mac, change: Change) {
        try {
            withContext(Dispatchers.IO) { mac.tell(change) }
        } catch (error: Refused) {
            if (error.status == 403) throw error
            val sent = change.what["as"] as String?
            // It's filing that take at the moment: it's asked again.
            if (sent != null && error.status == 404 && change.path == Change.DELETE && withContext(Dispatchers.IO) { mac.json("/takes/sent", "as" to sent) }.optJSONObject("take") != null) return
            if (error.status != 404) (change.what["title"] as String?)?.let(songs::renew)
        }
        later.done(change)
    }

    /** Gets the recordings that haven't come yet. */
    private suspend fun hear() {
        val mac = mac ?: return
        for (take in withContext(Dispatchers.IO) { songs.unheard() }) try {
            if (mac !== this.mac || later.deletes(take.song, take.file)) continue
            withContext(Dispatchers.IO) { songs.audio(take, mac) }
        } catch (_: Refused) {  // it's gone meanwhile
        } catch (_: IOException) { return }
    }

    private suspend fun send(mac: Mac, take: Take) {
        try {
            val became = withContext(Dispatchers.IO) {
                mac.json("/takes/sent", "as" to take.id).optJSONObject("take") ?: mac.send(take, takes.file(take), takes.heard(take)).put("status", if (take.state == State.Filed) "filed" else "waiting")
            }
            takes[take.id]?.let { takes.put(it.now(became)) }
        } catch (error: Refused) {
            if (error.status == 422) takes[take.id]?.let { takes.put(it.copy(state = State.Failed, why = NOTHING_HEARD)) } else throw error  // nothing is heard in it
        }
    }

    /** Gives the Mac a song's original set here. */
    private suspend fun give(mac: Mac, title: String) = withContext(Dispatchers.IO) {
        val stamp = originals.stamp(title)
        try {
            mac.give(title, songs.artist(title), originals.place(title))
            originals.sent(title, stamp)
        } catch (error: Refused) { if (error.status == 403) throw error else unwanted += title to stamp }
    }

    private suspend fun follow(mac: Mac) {
        val sent = takes.all.filter { it.state in setOf(State.Waiting, State.Filing, State.Question, State.Failed) && it.macId != null }
        if (sent.isEmpty()) return
        val shown = withContext(Dispatchers.IO) { mac.json("/takes") }.getJSONArray("takes").objects().associateBy { it.optString("sent_as") }
        for (take in sent) {
            learn(take, shown[take.id] ?: sent(mac, take))
        }
    }

    private suspend fun sent(mac: Mac, take: Take) = withContext(Dispatchers.IO) { mac.json("/takes/sent", "as" to take.id) }.optJSONObject("take")

    /** What `became` of a take on the Mac. Gone from there without being filed, it was deleted there. */
    private fun learn(take: Take, became: JSONObject?) {
        if (became == null) return takes.delete(take.id)
        val now = takes[take.id] ?: return
        if (later.answers(now.macId) || later.retries(now)) return  // it doesn't know that yet
        takes.put(now.now(became))
        takes.progress(now.id, became.number("progress")?.toFloat())
    }

    private fun Take.now(became: JSONObject): Take {
        val result = became.optJSONObject("result")
        return copy(macId = became.text("id") ?: macId ?: "", options = became.optJSONArray("options")?.strings().orEmpty(),
            song = if (result == null) song else result.text("song").takeIf { it != UNSORTED },
            why = became.text("error"),
            rated = result?.takeIf { it.has("overall") }?.let { Rated(it.number("overall"), null, null, emptyList(), emptyList()) } ?: rated,
            state = when (became.getString("status")) {
                "filing" -> State.Filing; "question" -> State.Question; "filed" -> State.Filed; "failed" -> State.Failed; else -> State.Waiting })
    }

    fun delete(take: Filed) {
        if (take.here != null) return delete(take.here)
        songs.delete(take)
        soon()
    }

    /** Deletes a take of this phone's: from the Mac too, if it's there. */
    fun delete(take: Take) {
        if (link != null) later.add(Change.deleted(take))
        sorter.forget(take)
        takes.delete(take.id)
        soon()
    }

    /** Has one that couldn't be sorted sorted once more, by whoever tried. */
    fun again(take: Take) {
        if (take.macId != null) later.add(Change.again(take))
        takes.put(take.copy(state = if (take.macId != null) State.Waiting else State.Kept, why = null))
        if (there) soon() else sorter.soon()
    }

    /** Says which song a take is: `option` of those it could be, a name, or none (unsorted). */
    fun answer(take: Take, option: Int? = null, name: String? = null) {
        if (take.macId == null) return sorter.answer(take, option, name)
        later.add(Change.answered(take.macId, if (option != null) mapOf("option" to option) else if (name != null) mapOf("name" to name) else mapOf("unsorted" to true)))
        takes.put(take.copy(state = State.Waiting, options = emptyList()))
        soon()
    }
}
