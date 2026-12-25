package io.github.lafarguem.zong.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.State
import io.github.lafarguem.zong.sound.Session
import io.github.lafarguem.zong.sound.Use
import kotlin.math.abs
import kotlin.math.roundToInt

@Composable fun SingPages(app: Zong, may: May, places: Places) {
    if (app.singing.title == null) SongsToSing(app, places) else SingPage(app, may, places)
}

@Composable private fun SongsToSing(app: Zong, places: Places) {
    var asked by rememberSaveable { mutableStateOf("") }
    val songs = app.songs.all.filter { it.canSing }
    LaunchedEffect(songs.isNotEmpty()) { if (songs.isNotEmpty()) app.models.pitch.get() }
    LazyColumn(Modifier.fillMaxSize()) {
        item {
            Column(Modifier.padding(start = EDGE, end = EDGE, top = 12.dp, bottom = 12.dp)) {
                Text("Sing along", Type.page)
                if (songs.isEmpty()) Nothing(app, places, "No song has a reference yet.")
                else Field(asked, "Find a song") { asked = it }
                if (songs.isNotEmpty() && app.models.pitch.got < 1f) GettingTracker(app)
            }
        }
        items(songs.filter { it.title.contains(asked.trim(), ignoreCase = true) }, { it.title }) { song ->
            Box(Modifier.fillMaxWidth().tap { app.singing.open(song.title) }.padding(horizontal = EDGE, vertical = 12.dp)) { Text(song.title, Type.title, lines = 1) }
        }
    }
}

/** The pitch tracker is on its way: you can sing meanwhile, but not see how. */
@Composable private fun GettingTracker(app: Zong) = Column(Modifier.padding(top = 16.dp)) {
    Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
        Text(if (app.models.pitch.failed) "Pitch tracking couldn't be downloaded" else "Downloading pitch tracking", Type.small, colors.dim)
        if (app.models.pitch.failed) Link("Try again") { app.models.pitch.get() } else Text("${(app.models.pitch.got * 345).roundToInt()} of 345 MB", Type.small, colors.dim)
    }
    if (!app.models.pitch.failed) Progress(app.models.pitch.got, Modifier.padding(top = 8.dp))
}

@Composable private fun SingPage(app: Zong, may: May, places: Places) {
    val singing = app.singing
    val session = singing.session
    var sound by remember { mutableStateOf(false) }
    val roll = remember(session) { session?.let { Roll(it.score) } }
    var now by remember(session) { mutableDoubleStateOf(session?.player?.at() ?: 0.0) }
    BackHandler(!singing.recording) { if (sound) sound = false else singing.close() }
    if (session != null) LaunchedEffect(session, singing.playing) {
        do { withFrameNanos { now = session.player.at() } } while (singing.playing)
        now = session.player.at()
    }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().height(62.dp).padding(horizontal = EDGE), Arrangement.SpaceBetween) {
            Column(Modifier.weight(1f)) {
                Text(singing.title.orEmpty(), Type.name, lines = 1)
                Text(if (session == null) "0:00" else "${clock(now.toInt())} / ${clock(session.player.seconds.toInt())}", Type.small, colors.dim)
            }
            if (session != null) Voice(session, now)
        }
        if (singing.failed) {
            Box(Modifier.weight(1f).fillMaxWidth().padding(EDGE), Alignment.CenterStart) { Text("Couldn't open the song.", Type.title, colors.dim) }
            Slab("Try again", Modifier.fillMaxWidth().padding(horizontal = EDGE, vertical = 12.dp)) { singing.open(singing.title!!) }
            return@Column
        }
        val words = Modifier.fillMaxWidth().height(if (sound) 0.dp else 116.dp).padding(horizontal = EDGE, vertical = 12.dp)
        if (session != null && roll != null) {
            RollPicture(roll, session.trace, { now }, Modifier.weight(1f).fillMaxWidth())
            Lyrics(session.score.lyrics, now, words)
        } else {
            RollComing(Modifier.weight(1f).fillMaxWidth())
            Box(words) { Loading(Modifier.width(220.dp).height(24.dp)) }
        }
        if (sound) Sound(app)
        if (!singing.recording) Controls(app, may, places, now, session != null)
        Link("Sound", Modifier.padding(horizontal = EDGE, vertical = 8.dp), if (sound) colors.hot else colors.fg) { sound = !sound }
    }
}

@Composable private fun Controls(app: Zong, may: May, places: Places, now: Double, ready: Boolean) {
    val singing = app.singing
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
            Box(Modifier.height(60.dp).tap { singing.skip(-10.0) }, Alignment.Center) { Text("−10 s", Type.strong) }
            Slab(if (singing.playing) "Pause" else "Play", Modifier.width(170.dp)) { if (singing.playing) singing.pause() else may.listening { singing.play() } }
            Box(Modifier.height(60.dp).tap { singing.skip(10.0) }, Alignment.Center) { Text("+10 s", Type.strong) }
        } else Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), Arrangement.spacedBy(36.dp)) {
            Slab("Play", Modifier.width(104.dp), soft = true, enabled = free) { may.listening { singing.play() } }
            Box(Modifier.weight(1f).height(60.dp).tap(free) { may.recording(singing::record) }.echo(colors, 7.dp, 12.dp)
                .clip(RoundedCornerShape(12.dp)).background(colors.fg), Alignment.Center) { Text("Record", Type.name, colors.bg.copy(alpha = if (free) 1f else 0.35f)) }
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
    Column(horizontalAlignment = Alignment.End) {
        Text(noteName(note), Type.name, color)
        Text("${if (cents > 0) "+" else if (cents < 0) "−" else ""}${abs(cents)}¢", Type.small, colors.dim)
    }
}

@Composable private fun Sound(app: Zong) {
    val singing = app.singing
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp)).background(colors.soft).padding(horizontal = EDGE, vertical = 14.dp)) {
        for ((name, value, set) in listOf(Triple("Band", singing.band) { it: Float -> singing.volume(band = it) }, Triple("Singer", singing.voice) { it: Float -> singing.volume(voice = it) }))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(name, Type.body, colors.dim, Modifier.width(76.dp))
                Slider(value, name, Modifier.weight(1f), set)
            }
        Microphones(app.microphone, Use.Sing, Modifier.fillMaxWidth(), up = true, enabled = app.recorder.now == null)
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Text("Shift your notes", Type.body, colors.dim)
            Link("Earlier") { singing.shiftBy(20) }
            Text("${abs(singing.shift)} ms${if (singing.shift > 0) " earlier" else if (singing.shift < 0) " later" else ""}", Type.small, colors.dim)
            Link("Later") { singing.shiftBy(-20) }
        }
    }
}
