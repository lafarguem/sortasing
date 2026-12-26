package io.github.lafarguem.zong

import android.app.Application
import io.github.lafarguem.zong.library.Later
import io.github.lafarguem.zong.library.Originals
import io.github.lafarguem.zong.library.Preparer
import io.github.lafarguem.zong.library.YouTube
import androidx.compose.runtime.snapshotFlow
import io.github.lafarguem.zong.library.Shared
import io.github.lafarguem.zong.library.Songs
import io.github.lafarguem.zong.library.Sorter
import io.github.lafarguem.zong.library.Sync
import io.github.lafarguem.zong.library.Takes
import io.github.lafarguem.zong.sound.Listener
import io.github.lafarguem.zong.sound.Microphone
import io.github.lafarguem.zong.sound.Models
import io.github.lafarguem.zong.sound.Recorder
import io.github.lafarguem.zong.sound.Singing
import io.github.lafarguem.zong.sound.Tracker
import io.github.lafarguem.zong.sound.Tuner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.first

/** What the app is made of. It outlives its window: a take goes on being recorded without it. */
class Zong : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    lateinit var takes: Takes private set
    lateinit var originals: Originals private set
    lateinit var youtube: YouTube private set
    lateinit var preparer: Preparer private set
    lateinit var songs: Songs private set
    lateinit var microphone: Microphone private set
    lateinit var recorder: Recorder private set
    lateinit var models: Models private set
    lateinit var tracker: Tracker private set
    lateinit var singing: Singing private set
    lateinit var tuner: Tuner private set
    lateinit var shared: Shared private set
    lateinit var sorter: Sorter private set
    lateinit var sync: Sync private set

    override fun onCreate() {
        super.onCreate()
        val settings = getSharedPreferences("settings", MODE_PRIVATE)
        takes = Takes(filesDir.resolve("takes"))
        originals = Originals(filesDir.resolve("originals"))
        val later = Later(filesDir.resolve("later.json"))
        songs = Songs(filesDir.resolve("songs"), filesDir.resolve("heard"), later, takes, originals)
        microphone = Microphone(this, settings)
        recorder = Recorder(this, microphone, takes)
        models = Models(filesDir.resolve("models"), scope)
        tracker = Tracker(models.pitch)
        singing = Singing(this, microphone, recorder, tracker, songs, settings)
        tuner = Tuner(microphone, settings)
        // Not while you record or sing: it would get in the way.
        val listener = Listener(models) { snapshotFlow { recorder.now == null && !singing.playing }.first { it } }
        shared = Shared(settings)
        youtube = YouTube(this, settings)
        preparer = Preparer(this, originals, songs, youtube, listener, shared, scope)
        sorter = Sorter(this, takes, songs, models, listener, shared, preparer, scope)
        sync = Sync(settings, takes, songs, originals, later, sorter, shared, scope)
        sorter.alone = { !sync.there }
        preparer.changed = { sorter.rate(); sync.soon() }
        recorder.end = singing::finish
        recorder.kept = { if (sync.there) sync.soon() else sorter.soon() }
    }
}
