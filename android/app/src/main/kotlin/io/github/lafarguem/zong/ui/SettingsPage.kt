package io.github.lafarguem.zong.ui

import android.text.format.DateUtils
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.Sync
import io.github.lafarguem.zong.library.works
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import uniffi.zong_core.Marks
import uniffi.zong_core.makeSense
import uniffi.zong_core.usualMarks
import java.io.IOException
import kotlin.math.roundToInt

@Composable fun SettingsPages(app: Zong, may: May, places: Places) {
    BackHandler(places.within != null) { places.within = null }
    when (places.within) {
        null -> SettingsPage(app, may, places)
        Within.Code -> ScanPage(app) { places.within = null }
        Within.Licenses -> LicensesPage()
    }
}

enum class Adjusting(val title: String) { Ratings("Ratings"), Token("Genius token") }

@Composable private fun SettingsPage(app: Zong, may: May, places: Places) = Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = EDGE)) {
    val sync = app.sync
    Text("Settings", Type.page, modifier = Modifier.padding(bottom = 16.dp))
    Setting("Your Mac", when {
        sync.link == null -> "Not paired"
        sync.refused -> "It doesn't know this phone anymore"
        sync.asked == Sync.Asked.Going -> "Syncing…"
        sync.asked == Sync.Asked.Done -> "Synced"
        sync.asked == Sync.Asked.Away -> "Your Mac can't be reached"
        sync.there -> "Connected"
        sync.synced > 0 -> "Synced ${DateUtils.getRelativeTimeSpanString(sync.synced, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS)}"
        else -> "Out of reach"
    }, { if (sync.link == null || sync.refused) Link("Pair") { may.seeing { places.within = Within.Code } } else Row(horizontalArrangement = Arrangement.spacedBy(20.dp)) {
        Link("Sync", enabled = sync.asked != Sync.Asked.Going, onClick = sync::now)
        Link("Unpair", onClick = sync::unpair)
    } })
    val weight = app.shared.marks.pitchWeightPercent
    Setting("Ratings", "Pitch ${figure(weight)}%, timing ${figure(100 - weight)}%", { Link("Adjust") { places.adjusting = Adjusting.Ratings } })
    Setting("Genius token", if (app.shared.token == null) "Not set" else "Saved", {
        Row(horizontalArrangement = Arrangement.spacedBy(20.dp)) {
            if (app.shared.token != null) Link("Remove") { app.shared.change(null as String?); sync.soon() }
            Link(if (app.shared.token == null) "Add" else "Replace") { places.adjusting = Adjusting.Token }
        }
    })
    val bytes by produceState(0L, app.songs.all, app.models.got) { value = withContext(Dispatchers.IO) { app.songs.bytes + app.models.bytes } }
    Setting("Storage", if (bytes >= 1_000_000_000) "%.1f GB".format(bytes / 1e9) else "${bytes / 1_000_000} MB")
    Setting("Licenses", "Zong and what it's made with", { Link("Read") { places.within = Within.Licenses } })
}

/** The licenses of what the app includes (packaging/licenses.py). */
@Composable private fun LicensesPage() {
    val assets = LocalContext.current.assets
    val parts by produceState(emptyList<String>()) { value = withContext(Dispatchers.IO) { assets.open("licenses.txt").reader().readText().split(Regex("\\n\\s*\\n")) } }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = EDGE)) {
        item { Text("Licenses", Type.page, modifier = Modifier.padding(bottom = 16.dp)) }
        items(parts) { part ->
            val name = part.trim().removePrefix("== ")
            if (part.trim().startsWith("== ")) Text(name, Type.strong, modifier = Modifier.padding(top = 28.dp, bottom = 8.dp))
            else Text(part.trimEnd(), Type.small, colors.dim, Modifier.padding(bottom = 10.dp))
        }
    }
}

@Composable private fun Setting(name: String, value: String, action: @Composable () -> Unit = {}) {
    val line = colors.line
    Row(Modifier.fillMaxWidth().drawBehind { drawRect(line, Offset(0f, size.height - 1), Size(size.width, 1f)) }.padding(vertical = 14.dp), Arrangement.SpaceBetween, Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) { Text(name, Type.strong); Text(value, Type.small, colors.dim) }
        action()
    }
}

/** One of the settings that take more than a tap, in a drawer. */
@Composable fun AdjustingDrawer(app: Zong, places: Places, what: Adjusting, below: Dp) {
    var open by remember(what) { mutableStateOf(true) }
    Drawer(below, open, { places.adjusting = null }, {}) {
        Column(Modifier.fillMaxWidth().padding(horizontal = EDGE).padding(bottom = 28.dp), Arrangement.spacedBy(16.dp)) {
            Text(what.title, Type.title)
            when (what) {
                Adjusting.Ratings -> Ratings(app)
                Adjusting.Token -> Token(app) { open = false }
            }
        }
    }
}

/** What scores 10, what scores 0, and how much each part counts. */
@Composable private fun Ratings(app: Zong) {
    var again by remember { mutableStateOf(0) }  // the defaults were restored: the fields are written again
    fun change(marks: Marks) { if (makeSense(marks)) { app.shared.change(marks); app.sorter.rate(); app.sync.soon() } }
    val marks = app.shared.marks
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
            Text("", modifier = Modifier.weight(1f))
            for (head in listOf("10/10 at", "0/10 at")) Text(head, Type.small.copy(textAlign = TextAlign.End), colors.dim, Modifier.width(76.dp))
        }
        androidx.compose.runtime.key(again) {
            Line("Pitch, on the scale", "cents off", marks.pitchBestCents to { change(app.shared.marks.copy(pitchBestCents = it)) }, marks.pitchWorstCents to { change(app.shared.marks.copy(pitchWorstCents = it)) })
            Line("Pitch, on the melody", "cents off", marks.melodyBestCents to { change(app.shared.marks.copy(melodyBestCents = it)) }, marks.melodyWorstCents to { change(app.shared.marks.copy(melodyWorstCents = it)) })
            Line("Timing", "% tempo drift", marks.timingBestPercent to { change(app.shared.marks.copy(timingBestPercent = it)) }, marks.timingWorstPercent to { change(app.shared.marks.copy(timingWorstPercent = it)) })
            Line("Weight of pitch", "%, the rest is timing", marks.pitchWeightPercent to { change(app.shared.marks.copy(pitchWeightPercent = it)) })
        }
        Link("Restore defaults") { change(usualMarks()); again++ }
    }
}

@Composable private fun Line(name: String, unit: String, vararg values: Pair<Double, (Double) -> Unit>) =
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) { Text(name); Text(unit, Type.small, colors.dim) }
        for ((value, change) in values) Number(value, name, change)
    }

@Composable private fun Number(value: Double, name: String, change: (Double) -> Unit) {
    var text by remember { mutableStateOf(figure(value)) }
    val line = colors.line
    BasicTextField(text, { typed -> text = typed; typed.replace(',', '.').toDoubleOrNull()?.let(change) },
        Modifier.width(76.dp).drawBehind { drawRect(line, Offset(0f, size.height - 1.5.dp.toPx()), Size(size.width, 1.5.dp.toPx())) }.padding(vertical = 14.dp)
            .semantics { contentDescription = name },
        textStyle = Type.strong.copy(color = colors.fg, textAlign = TextAlign.End), singleLine = true, cursorBrush = SolidColor(colors.hot),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
}

private fun figure(value: Double) = (value * 100).roundToInt().let { if (it % 100 == 0) "${it / 100}" else "${it / 100.0}" }

@Composable private fun Token(app: Zong, done: () -> Unit) {
    var typed by remember { mutableStateOf("") }
    var said by remember { mutableStateOf("Finds songs you haven't recorded yet. It's free, from genius.com/api-clients.") }
    val scope = rememberCoroutineScope()
    fun save() {
        val token = typed.trim().ifEmpty { return }
        said = "Checking…"
        scope.launch {
            val right = try { withContext(Dispatchers.IO) { works(token) } } catch (_: IOException) { null }
            if (right == false) { said = "Genius doesn't know that token."; return@launch }
            if (right == null) { said = "Genius couldn't be reached."; return@launch }
            app.shared.change(token)
            app.sync.soon()
            done()
        }
    }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Field(typed, "Paste your token", ::save) { typed = it }
        Text(said, Type.small, colors.dim)
        if (typed.isNotBlank()) Slab("Save", Modifier.fillMaxWidth(), onClick = ::save)
    }
}
