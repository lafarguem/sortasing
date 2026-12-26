package io.github.lafarguem.zong.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.State
import io.github.lafarguem.zong.sound.Session
import io.github.lafarguem.zong.sound.Use
import kotlin.math.abs
import kotlin.math.roundToInt

/** The pitch tracker is on its way: you can sing meanwhile, but not see how. */
@Composable private fun GettingTracker(app: Zong) = Column(Modifier.padding(horizontal = EDGE, vertical = 12.dp)) {
    val model = app.models.pitch
    val all = (model.bytes / 1_000_000).toInt()
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Text(if (model.failed) "Pitch tracking couldn't be downloaded" else if (model.going) "Downloading pitch tracking" else "To see your voice, pitch tracking has to be downloaded: $all MB",
            Type.small, colors.dim, Modifier.weight(1f))
        if (model.going) Text("${(model.got * all).roundToInt()} of $all MB", Type.small, colors.dim) else Link(if (model.failed) "Try again" else "Download") { model.get() }
    }
    if (model.going) Progress(model.got, Modifier.padding(top = 8.dp))
}

/** Singing along to a song: its melody scrolls by, with what you sing. */
@Composable fun SingPage(app: Zong, may: May, places: Places) {
    val singing = app.singing
    val session = singing.session
    val roll = remember(session) { session?.let { Roll(it.score) } }
    var now by remember(session) { mutableDoubleStateOf(session?.player?.at() ?: 0.0) }
    BackHandler { places.singing = false }
    LaunchedEffect(Unit) { if (!app.sorter.metered) app.models.pitch.get() }  // else it's asked
    val waiting = if (singing.playing) null else session?.player?.at()  // where
    if (session != null) LaunchedEffect(session, waiting) {
        do { withFrameNanos { now = session.player.at() } } while (singing.playing)
        now = session.player.at()
    }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = EDGE).padding(bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Back { places.singing = false }
            Column {
                Text(singing.title.orEmpty(), Type.name, lines = 1)
                Text(if (session == null) "0:00" else "${clock(now.toInt())} / ${clock(session.player.seconds.toInt())}", Type.small, colors.dim)
            }
        }
        if (app.models.pitch.got < 1f) GettingTracker(app)
        if (singing.failed) {
            Box(Modifier.weight(1f).fillMaxWidth().padding(EDGE), Alignment.CenterStart) { Text("Couldn't open the song.", Type.title, colors.dim) }
            Slab("Try again", Modifier.fillMaxWidth().padding(horizontal = EDGE, vertical = 12.dp)) { singing.open(singing.title!!) }
            return@Column
        }
        if (session != null && roll != null) RollPicture(roll, session.trace, { now }, Modifier.weight(1f).fillMaxWidth()) else RollComing(Modifier.weight(1f).fillMaxWidth())
        Box(Modifier.fillMaxWidth().height(122.dp).padding(horizontal = EDGE).padding(top = 12.dp)) {
            if (session != null) Lyrics(session.score.lyrics, now, Modifier.fillMaxSize()) else Loading(Modifier.width(220.dp).height(24.dp))
        }
        Row(Modifier.fillMaxWidth().height(48.dp).padding(horizontal = EDGE), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Box { if (session != null) Voice(session, now) }
            SoundButton(places)
        }
        Controls(app, may, places, now, session != null)
    }
}

@Composable private fun Controls(app: Zong, may: May, places: Places, now: Double, ready: Boolean) {
    val singing = app.singing
    if (singing.recording) return
    val started = singing.playing || now > 0.0
    val free = ready && app.recorder.now == null
    val take = app.takes.all.firstOrNull { it.song == singing.title && it.state != State.Recording }
    Column(Modifier.padding(horizontal = EDGE)) {
        if (!started && take != null) Row(Modifier.fillMaxWidth().tap { places.take = Shown.Here(take.id) }.padding(bottom = 4.dp), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Text(when (take.state) { State.Filed -> "Take ${app.songs[take.song!!]?.takes?.find { it.here?.id == take.id }?.number ?: ""}"; State.Filing -> "Rating…"; State.Failed -> "Couldn't be rated"; else -> "Waiting" }, Type.name)
            take.rated?.overall?.let { Text(outOfTen(it), Type.figures) }
        }
        if (!started && take?.state == State.Filing) Progress(app.takes.progress(take) ?: 0f)
        if (started) Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Box(Modifier.offset(x = (-10).dp).size(44.dp, 60.dp).tap(onClick = singing::rewind).semantics { contentDescription = "Back to the start" }, Alignment.Center) { Icon(Icons.Start, colors.fg, 24.dp) }
            Box(Modifier.height(60.dp).tap { singing.skip(-10.0) }, Alignment.Center) { Text("−10 s", Type.strong) }
            Slab(if (singing.playing) "Pause" else "Play", Modifier.width(140.dp), colors.hot) { if (singing.playing) singing.pause() else may.listening { singing.play() } }
            Box(Modifier.height(60.dp).tap { singing.skip(10.0) }, Alignment.Center) { Text("+10 s", Type.strong) }
        } else Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), Arrangement.spacedBy(16.dp)) {
            Slab("Play", Modifier.width(92.dp), colors.soft, free) { may.listening { singing.play() } }
            RecordButton(7.dp, 12.dp, Modifier.weight(1f).height(60.dp), free, { may.recording(singing::record) }) {
                Text("Record", Type.name, colors.bg.copy(alpha = if (free) 1f else 0.35f))
            }
        }
    }
}

/** The note you're on, and how far from its middle. */
@Composable private fun Voice(session: Session, now: Double) {
    val latest = session.trace.takeLast(24).filter { it.sure && now - it.at < 0.6 }.takeLast(8)
    if (latest.size < 3) return
    val pitch = latest.map { it.pitch }.sorted()[latest.size / 2]
    val note = pitch.roundToInt()
    val cents = (100 * (pitch - note)).roundToInt()
    val color = if (abs(cents) <= 15) colors.ok else if (abs(cents) <= 30) colors.near else colors.far
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(noteName(note), Type.name, color, Modifier.alignByBaseline())
        Text("${if (cents > 0) "+" else if (cents < 0) "−" else ""}${abs(cents)}¢", Type.small, colors.dim, Modifier.alignByBaseline())
    }
}

/** Opens how it sounds. */
@Composable private fun SoundButton(places: Places) =
    Box(Modifier.offset(x = 10.dp).size(44.dp).tap { places.sound = true }.semantics { contentDescription = "Sound" }, Alignment.Center) { Icon(Icons.Speaker, colors.fg, 24.dp) }

/** How loud the band and the singer are, and what hears you, in a drawer. */
@Composable fun SoundDrawer(app: Zong, places: Places, below: Dp) = Drawer(below, true, { places.sound = false }, {}) {
    val singing = app.singing
    Column(Modifier.padding(horizontal = EDGE).padding(bottom = 20.dp)) {
        for ((name, value, set) in listOf(Triple("Band", singing.band) { it: Float -> singing.volume(band = it) }, Triple("Singer", singing.voice) { it: Float -> singing.volume(voice = it) }))
            Row(Modifier.height(56.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(name, Type.body, colors.dim, Modifier.width(76.dp))
                Slider(value, name, Modifier.weight(1f), set)
            }
        Choice("Microphone") { Microphones(app.microphone, Use.Sing, up = true, enabled = app.recorder.now == null, atEnd = true) }
        Choice("Shift your notes") {
            Row(horizontalArrangement = Arrangement.spacedBy(18.dp), verticalAlignment = Alignment.CenterVertically) {
                Link("Earlier") { singing.shiftBy(20) }
                Text("${abs(singing.shift)} ms${if (singing.shift > 0) " earlier" else if (singing.shift < 0) " later" else ""}", Type.small, colors.dim)
                Link("Later") { singing.shiftBy(-20) }
            }
        }
    }
}
