package io.github.lafarguem.zong.ui

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.About
import io.github.lafarguem.zong.library.Coming
import io.github.lafarguem.zong.library.Song
import io.github.lafarguem.zong.library.Stage
import io.github.lafarguem.zong.library.Video
import java.io.IOException

/** How setting an original goes, in a few words. */
fun Coming.said() = when (stage) {
    Stage.Waiting -> "Waiting"
    Stage.Getting -> if (link == null) "Copying the file…" else "Downloading…"
    Stage.Listening -> "Listening…"
    Stage.Unlike -> if (likeliest != null) "Sounds like $likeliest" else "Doesn't sound like your takes"
    Stage.Failed -> why ?: "It can't be used"
}

/** A song's original, on its page: which it is, or how setting it goes. */
@Composable fun OriginalRow(app: Zong, places: Places, song: Song, modifier: Modifier) {
    val coming = app.originals.coming(song.title)
    val going = coming?.stage == Stage.Getting || coming?.stage == Stage.Listening
    if (coming == null && song.original == null) return Slab("Add the original", modifier.fillMaxWidth(), colors.soft) { places.original = Adding(song.title) }
    val wrong = coming?.stage == Stage.Unlike || coming?.stage == Stage.Failed
    Column(modifier.fillMaxWidth().tap { places.original = Adding(song.title) }.padding(vertical = 14.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Original", Type.small, colors.dim)
                Text(coming?.said() ?: song.original!!.name, Type.strong, if (wrong) colors.far else colors.fg, lines = 1)
            }
            Icon(Icons.Next, colors.dim, 16.dp)
        }
        if (going) Progress(app.originals.progress(coming!!), Modifier.padding(top = 12.dp))
    }
}

/** A song's original, in a drawer: to be found for a song (a new one if it has no title), then changed. */
@Composable fun OriginalDrawer(app: Zong, places: Places, adding: Adding, below: Dp) {
    var open by remember(adding) { mutableStateOf(true) }
    var replacing by remember(adding) { mutableStateOf(false) }
    var there by remember(adding) { mutableStateOf<Pair<Coming?, About?>>(null to null) }
    if (open) there = adding.title?.let(app.originals::coming) to adding.title?.let { app.songs[it]?.original }  // it stays as it was while it closes
    val (coming, about) = there
    Drawer(below, open, { places.original = null }, {}) {
        Column(Modifier.fillMaxWidth().padding(horizontal = EDGE).padding(bottom = 32.dp), Arrangement.spacedBy(24.dp)) {
            if (adding.title != null && coming != null && !replacing) OnItsWay(app, coming, { replacing = true }) { open = false }
            else if (adding.title != null && about != null && !replacing) Set(app, adding.title, about, { replacing = true }) { open = false }
            else Finder(app, adding.title) { title ->
                replacing = false
                places.song = title
                open = false
            }
        }
    }
}

@Composable private fun OnItsWay(app: Zong, coming: Coming, onReplace: () -> Unit, onClose: () -> Unit) {
    Heading(coming.name ?: coming.title, coming.said()) { Delete { app.sorter.forget(coming.title); app.originals.drop(coming.title); onClose() } }
    when (coming.stage) {
        Stage.Waiting -> if (!app.models.ready) Models(app)
        Stage.Getting, Stage.Listening -> Progress(app.originals.progress(coming))
        Stage.Unlike -> {
            Slab("Use it anyway", Modifier.fillMaxWidth()) { app.preparer.useAnyway(coming); onClose() }
            Link("Pick another", onClick = onReplace)
        }
        Stage.Failed -> {
            if (coming.link != null) Slab("Try again", Modifier.fillMaxWidth()) { app.preparer.again(coming); app.sorter.soon() }
            Link("Pick another", onClick = onReplace)
        }
    }
}

@Composable private fun Set(app: Zong, title: String, about: About, onReplace: () -> Unit, onClose: () -> Unit) {
    val said = app.preparer.said[title]
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { if (it != null) app.preparer.readTab(title, it) }
    val idle = said?.busy != true
    val tab = about.tab
    Heading(title, "Original") { Delete { app.songs.removeOriginal(title); app.preparer.changed(); onClose() } }
    Column {
        Part("Recording", about.name) { Link("Replace", onClick = onReplace) }
        Part("Tab", said?.what ?: tab?.name ?: "None", if (said?.busy == false) colors.far else colors.fg) {
            Actions(if (tab == null) "Add" else "Change", idle, "Find on Songsterr" to { app.preparer.findTab(title) }, "Guitar Pro file" to { pick.launch(arrayOf("*/*")) },
                *(if (tab == null) emptyArray() else arrayOf("Remove" to { app.preparer.removeTab(title) })))
        }
        if (tab != null && tab.tracks.size > 1) Part("Melody", tab.track) {
            Actions("Change", idle, *tab.tracks.map { it to { app.preparer.pickTrack(title, tab, it) } }.toTypedArray())
        }
    }
}

/** A part of the original: its name, what it is, and what can be done about it. */
@Composable private fun Part(name: String, what: String, color: Color = colors.fg, action: @Composable () -> Unit) {
    val line = colors.line
    Row(Modifier.fillMaxWidth().drawBehind { drawRect(line, size = Size(size.width, 1.dp.toPx())) }.heightIn(min = 84.dp).padding(vertical = 14.dp), Arrangement.spacedBy(20.dp), Alignment.CenterVertically) {
        Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
            Text(name, Type.small, colors.dim)
            Text(what, Type.strong, color, lines = 2)
        }
        action()
    }
}

/** Finds a recording on YouTube, or picks one on this phone. */
@Composable private fun Finder(app: Zong, song: String?, onAdded: (String) -> Unit) {
    var name by remember { mutableStateOf("") }
    var artist by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var asked by remember { mutableStateOf<String?>(null) }  // what's looked for, once it is
    var found by remember { mutableStateOf<List<Video>?>(null) }
    var failed by remember { mutableStateOf(false) }
    fun title() = song ?: name.trim().let { app.songs.named(it) }
    fun singer() = artist.trim().ifEmpty { null }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { file: Uri? ->
        if (file != null) title().let { app.preparer.add(it, singer(), file, app.sorter::soon); onAdded(it) }
    }
    LaunchedEffect(asked) {
        val looking = asked ?: return@LaunchedEffect
        found = null
        failed = false
        try { found = app.youtube.search(looking) } catch (_: IOException) { failed = true; asked = null }
    }
    val ready = song != null || name.isNotBlank()
    val focus = LocalFocusManager.current
    fun search() {
        if (!ready) return
        focus.clearFocus()  // the keyboard would cover what's found
        asked = query.trim().ifEmpty { listOf(title(), singer() ?: song?.let(app.songs::artist).orEmpty()).filter(String::isNotEmpty).joinToString(" ") + " official audio" }
    }

    Text(song ?: "Add a song", Type.title, lines = 2)
    if (song == null) Column {
        Field(name, "Song") { name = it; asked = null }
        Field(artist, "Artist", ::search) { artist = it; asked = null }
    } else Field(query, "Search YouTube", ::search) { query = it; asked = null }
    if (asked == null) {
        if (failed) Text("YouTube can't be reached", Type.small, colors.far)
        Slab("Find it on YouTube", Modifier.fillMaxWidth(), enabled = ready, onClick = ::search)
        Link("Choose a file", enabled = ready) { pick.launch(arrayOf("audio/*", "video/*")) }
    } else {
        val videos = found
        if (videos == null) repeat(6) { Column(Modifier.height(44.dp), Arrangement.spacedBy(8.dp)) { Loading(Modifier.fillMaxWidth(0.8f).height(18.dp), colors.line); Loading(Modifier.fillMaxWidth(0.4f).height(14.dp), colors.line) } }
        else if (videos.isEmpty()) Text("Nothing found", Type.body, colors.dim)
        else for (video in videos) Column(Modifier.fillMaxWidth().height(44.dp).tap { title().let { app.preparer.add(it, singer(), video); app.sorter.soon(); onAdded(it) } }) {
            Text(video.title, Type.strong, lines = 1)
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) { Text(video.channel, Type.small, colors.dim, lines = 1) }
                video.seconds?.let { Text(clock(it.toInt()), Type.small, colors.dim) }
            }
        }
    }
}
