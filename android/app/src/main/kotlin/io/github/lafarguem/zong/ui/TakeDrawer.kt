package io.github.lafarguem.zong.ui

import android.media.MediaPlayer
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.layout.LastBaseline
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.Filed
import io.github.lafarguem.zong.library.Line
import io.github.lafarguem.zong.library.Rated
import io.github.lafarguem.zong.library.State
import io.github.lafarguem.zong.library.Take
import io.github.lafarguem.zong.library.stamp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import uniffi.zong_core.outline
import java.io.File
import java.io.IOException

/** A take, in a drawer. */
@Composable fun TakeDrawer(app: Zong, places: Places, shown: Shown, below: Dp) {
    val filed = (shown as? Shown.Filed)?.let { (song, file) -> app.songs[song]?.takes?.find { it.file == file } }
    val here = (shown as? Shown.Here)?.let { app.takes[it.id] }
    var was by remember { mutableStateOf(filed to here) }  // it stays in the drawer as that closes, once it's deleted
    if (filed != null || here != null) was = filed to here
    val moved = was.second?.takeIf { filed == null && here == null && it.state == State.Filed }  // to the library, from here
        ?.let { take -> app.songs[take.song.orEmpty()]?.takes?.find { it.here?.id == take.id || it.recorded == stamp(take.started) } }
    LaunchedEffect(moved) { if (moved != null) places.take = Shown.Filed(moved.song, moved.file) }
    val (one, other) = was
    Drawer(below, filed != null || here != null || moved != null, { places.take = null }, {
        key(shown) {
            Listening(app, shown, Modifier.fillMaxWidth().padding(horizontal = EDGE, vertical = 14.dp)) {
                if (one != null) app.songs.audio(one, app.sync.mac) else app.takes.file(other!!)
            }
        }
    }) { if (one != null) FiledTake(app, one) else if (other != null) HereTake(app, other) }
}

/** Deletes a take or an original, if it's tapped again within a moment. */
@Composable fun Delete(delete: () -> Unit) {
    var sure by remember { mutableStateOf(false) }
    LaunchedEffect(sure) { if (sure) { delay(4000); sure = false } }
    Box(Modifier.height(56.dp).widthIn(min = 46.dp).tap { if (sure) delete() else sure = true }.semantics { contentDescription = "Delete" }, Alignment.Center) {
        if (sure) Text("Delete?", Type.strong, colors.far, Modifier.padding(horizontal = 11.dp)) else Icon(Icons.Bin, colors.fg, 24.dp)
    }
}

/** Which take or original it is, and `delete` at the end of the line. */
@Composable fun Heading(name: String, under: String, delete: @Composable () -> Unit) = Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
    Column(Modifier.weight(1f)) {
        Text(name, Type.title, lines = 2)
        Text(under, Type.small, colors.dim)
    }
    Box(Modifier.offset(x = 11.dp, y = (-8).dp)) { delete() }  // its icon is in line with the edge, and the name
}

/** How it rated, on the line of the others' names, and what that's made of: those there are. */
@Composable private fun Scores(rated: Rated) {
    val (rating, pitch, timing) = rated
    if (rating == null && pitch == null && timing == null) return
    Row(horizontalArrangement = Arrangement.spacedBy(32.dp)) {
        if (rating != null) Text(outOfTen(rating), Type.page.copy(fontSize = 59.sp, lineHeight = 59.sp), modifier = Modifier.alignBy(LastBaseline))  // from their top to under their names
        for ((name, score) in listOf("Pitch" to pitch, "Timing" to timing)) if (score != null) Column(Modifier.alignBy(LastBaseline)) {
            Text(outOfTen(score), Type.title)
            Text(name, Type.small, colors.dim)
        }
    }
}

@Composable private fun FiledTake(app: Zong, take: Filed) = Column(Modifier.padding(horizontal = EDGE).padding(bottom = 16.dp), Arrangement.spacedBy(20.dp)) {
    Heading(take.song, "Take ${take.number} · ${day(take.recorded)}${if (take.sungAlong) " · sung along" else ""}") { Delete { app.sync.delete(take) } }
    Scores(take.rated)
    Lines("Furthest from the melody", take.rated.furthest)
    Lines("Closest to the melody", take.rated.closest)
}

/** What sorts takes is being downloaded, or it's asked whether it may be, over mobile data. */
@Composable fun Models(app: Zong) {
    val all = app.models.all.sumOf { it.bytes } / 1e9
    if (app.sorter.asks) Slab("Download %.1f GB of models".format(all * (1 - app.models.got)), Modifier.fillMaxWidth()) { app.sorter.get() }
    else if (app.models.all.any { it.failed }) Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
        Text("The models couldn't be downloaded", Type.small, colors.dim, Modifier.weight(1f))
        Link("Try again") { app.sorter.get() }
    } else if (app.models.got > 0) Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text("Downloading the models", Type.small, colors.dim)
            Text("%.1f of %.1f GB".format(all * app.models.got, all), Type.small, colors.dim)
        }
        Progress(app.models.got.toFloat())
    }
}

/** A take that's still here: waiting to be sorted, being sorted, or asking which song it is. */
@Composable private fun HereTake(app: Zong, take: Take) {
    var name by remember { mutableStateOf("") }
    Column(Modifier.padding(horizontal = EDGE).padding(bottom = 16.dp), Arrangement.spacedBy(16.dp)) {
        Heading(when (take.state) {
            State.Question -> "Which song is this?"
            State.Filed -> take.song ?: "Unsorted"
            State.Failed -> couldnt(take)
            State.Filing -> if (take.song == null) "Sorting…" else "Rating…"
            else -> take.song ?: "Waiting"
        }, "${time(take.started)}${if (take.sungAlong) " · sung along" else ""}") {
            Delete { app.sync.delete(take) }
        }
        take.rated?.let { Scores(it) }
        if (take.macId == null && take.state in setOf(State.Kept, State.Filing) && !app.models.ready) Models(app)
        else if (take.state == State.Filing) Progress(app.takes.progress(take) ?: 0f)
        if (take.state == State.Failed) {
            take.why?.let { Text(it, Type.body, colors.dim) }
            Slab("Try again", Modifier.fillMaxWidth()) { app.sync.again(take) }
        }
        if (take.state == State.Question) {
            for ((i, option) in take.options.withIndex()) Box(Modifier.fillMaxWidth().tap { app.sync.answer(take, option = i) }.padding(vertical = 6.dp)) { Text(option, Type.name) }
            Field(name, "Another song", { if (name.isNotBlank()) app.sync.answer(take, name = name.trim()) }) { name = it }
            if (name.isNotBlank()) Slab("Save", Modifier.fillMaxWidth()) { app.sync.answer(take, name = name.trim()) }
            else Link("Leave unsorted") { app.sync.answer(take) }
        }
    }
}

@Composable private fun Lines(name: String, lines: List<Line>) {
    if (lines.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(name, Type.strong)
        for (line in lines) Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
            Text(line.time, Type.body, colors.dim)
            Text(line.text, Type.body, modifier = Modifier.weight(1f), lines = 1)
            Text(line.off, Type.strong)
        }
    }
}

/** Plays a recording: `file` gets it, which may take a moment. */
@Composable private fun Listening(app: Zong, key: Any, modifier: Modifier, file: () -> File) {
    val listening = remember(key) { Listening() }
    val busy = app.recorder.now != null  // it would be heard on the take
    val shape by produceState<List<Float>?>(null, key, listening.file) {
        val from = listening.file ?: (key as? Shown.Here)?.let { file() } ?: return@produceState
        value = withContext(Dispatchers.IO) { if (from.extension == "wav") runCatching { outline(from.path, 46u) }.getOrNull() else null }
    }
    DisposableEffect(key) { onDispose(listening::close) }
    LaunchedEffect(busy) { if (busy) listening.pause() }
    LaunchedEffect(listening.wanted) {
        if (!listening.wanted) return@LaunchedEffect
        val here = try { withContext(Dispatchers.IO) { file() } } catch (_: IOException) { return@LaunchedEffect listening.fail("Not on this phone yet") }
        try { listening.play(here) } catch (_: IOException) { listening.fail("It can't be played") }
        while (listening.wanted) { listening.look(); delay(50) }
    }
    val (dim, hot, line) = Triple(colors.dim, colors.hot, colors.line)
    Row(modifier, Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Box(Modifier.size(56.dp).tap(!busy) { if (listening.wanted) listening.pause() else listening.wanted = true }.background(if (busy) colors.line else hot, CircleShape)
            .semantics { contentDescription = if (listening.wanted) "Pause" else "Play" }, Alignment.Center) {
            Icon(if (listening.wanted) Icons.Pause else Icons.Play, if (busy) colors.dim else colors.ink, 22.dp)
        }
        Canvas(Modifier.weight(1f).height(56.dp).adjustable("Where it is", listening.at, listening::seek)
            .pointerInput(listening) { detectTapGestures { listening.seek(it.x / size.width) } }
            .pointerInput(listening) { detectHorizontalDragGestures { event, _ -> event.consume(); listening.seek(event.position.x / size.width) } }.padding(vertical = 8.dp)) {
            val loud = shape
            if (loud == null) {
                drawRoundRect(line, Offset(0f, center.y - 2.dp.toPx()), Size(size.width, 4.dp.toPx()), CornerRadius(4.dp.toPx()))
                drawRoundRect(hot, Offset(0f, center.y - 2.dp.toPx()), Size(size.width * listening.at, 4.dp.toPx()), CornerRadius(4.dp.toPx()))
            } else for ((i, level) in loud.withIndex()) {
                val high = 3.dp.toPx() + (size.height - 3.dp.toPx()) * level
                drawRoundRect(if (i < listening.at * loud.size) hot else dim, Offset(size.width * i / loud.size, center.y - high / 2), Size(3.dp.toPx(), high), CornerRadius(3.dp.toPx()))
            }
        }
        listening.failed?.let { Text(it, Type.small, colors.dim) }
        if (listening.failed == null && listening.seconds > 0) Text(clock((listening.seconds * (1 - listening.at)).toInt()), Type.small, colors.dim)
    }
}

@Stable private class Listening {
    var wanted by mutableStateOf(false)
    var failed by mutableStateOf<String?>(null); private set  // why
    var at by mutableFloatStateOf(0f); private set  // from 0 to 1
    var seconds by mutableFloatStateOf(0f); private set
    var file by mutableStateOf<File?>(null); private set
    private var player: MediaPlayer? = null
    private var moving = false  // to `at`: it isn't there yet

    suspend fun play(from: File) {
        if (!wanted) return
        file = from
        val player = player ?: opened(from).also {
            player = it
            if (at > 0) move(it)
        }
        seconds = player.duration / 1000f
        failed = null
        player.start()
    }

    private suspend fun opened(from: File): MediaPlayer {
        val new = MediaPlayer()
        try {
            withContext(Dispatchers.IO) { new.setDataSource(from.path); new.prepare() }
        } catch (error: Exception) {  // or it's paused meanwhile
            new.release()
            throw error
        }
        new.setOnCompletionListener { wanted = false; at = 0f; new.seekTo(0) }
        new.setOnSeekCompleteListener { moving = false }
        new.setOnErrorListener { _, _, _ -> fail("It can't be played"); true }
        return new
    }

    /** `to`: from 0 to 1. It's played from there once it plays, if it doesn't. */
    fun seek(to: Float) {
        at = to.coerceIn(0f, 1f)
        player?.let(::move)
    }

    private fun move(player: MediaPlayer) {
        moving = true
        player.seekTo((at * player.duration).toLong(), MediaPlayer.SEEK_CLOSEST)
    }

    fun look() { player?.let { if (it.isPlaying && !moving) at = it.currentPosition.toFloat() / maxOf(1, it.duration) } }
    fun pause() { wanted = false; player?.takeIf { it.isPlaying }?.pause() }
    fun fail(why: String) { close(); failed = why }
    fun close() { wanted = false; player?.release(); player = null }
}
