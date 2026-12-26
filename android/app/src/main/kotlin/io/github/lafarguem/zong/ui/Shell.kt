package io.github.lafarguem.zong.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.Kind
import kotlinx.coroutines.launch
import android.Manifest

enum class Tab(val icon: Drawing) { Record(Icons.Record), Library(Icons.Library), Tune(Icons.Tune), Settings(Icons.Settings) }

/** A take, shown in a drawer over any page: one of the Mac's library, or one still on this phone. */
sealed interface Shown {
    data class Filed(val song: String, val file: String) : Shown
    data class Here(val id: String) : Shown
}

/** The original of a song being set or changed, in a drawer: of a new song if it has no `title`. */
data class Adding(val title: String?)

/** What's opened from Settings: the Mac's code to scan, or the licenses. */
enum class Within { Code, Licenses }

/** Where you are. */
@Stable class Places {
    var tab by mutableStateOf(Tab.Record)
    var song by mutableStateOf<String?>(null)  // the one open in the Library
    var kind by mutableStateOf(Kind.All)  // …and its takes on the graph
    var singing by mutableStateOf(false)  // …along to it: see SingPage
    var sound by mutableStateOf(false)  // how singing along to it sounds, in a drawer
    var within by mutableStateOf<Within?>(null)  // in Settings
    var adjusting by mutableStateOf<Adjusting?>(null)  // …one of them, in a drawer
    var take by mutableStateOf<Shown?>(null)
    var original by mutableStateOf<Adding?>(null)
}

val ICONS = 64.dp  // how tall the row of icons is
val STRIP = 68.dp  // …and the strip over it, while a take is recorded

/** Quick, without bouncing. */
fun <T> quick() = spring<T>(Spring.DampingRatioNoBouncy, 700f)

@Composable fun Shell(app: Zong, may: May) {
    val places = remember { Places() }
    val open = remember { Animatable(0f) }  // the red screen: from 0, a strip, to 1, all of the screen
    val scope = rememberCoroutineScope()
    val under = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    val recording = app.recorder.now
    val full = recording != null && !app.singing.recording  // a take sung along to stays a strip: the melody is its screen

    LaunchedEffect(recording) { if (full) open.animateTo(1f, quick()) else open.snapTo(0f) }
    fun shrink() {
        if (places.tab == Tab.Record) places.tab = Tab.Library
        scope.launch { open.animateTo(0f, quick()) }
    }

    fun showRecording() {
        if (full) scope.launch { open.animateTo(1f, quick()) } else {
            places.tab = Tab.Library
            places.song = app.singing.title
            places.singing = true
        }
    }

    val singing = places.singing && places.tab == Tab.Library
    LaunchedEffect(singing, app.singing.recording) {
        if (!singing && !app.singing.recording) {
            places.singing = false
            app.singing.close()
        }
    }

    fun go(tab: Tab) {
        places.take = null
        places.original = null
        places.sound = false
        places.within = null
        places.adjusting = null
        when {
            tab == Tab.Record && full -> scope.launch { open.animateTo(1f, quick()) }
            tab == places.tab && tab == Tab.Library -> if (places.singing) places.singing = false else places.song = null
            else -> places.tab = tab
        }
    }

    Box(Modifier.fillMaxSize().background(colors.bg)) {
        Box(Modifier.fillMaxSize().padding(
            top = maxOf(CLEAR, WindowInsets.statusBars.asPaddingValues().calculateTopPadding()), bottom = under + ICONS + if (recording != null && !(full && places.tab == Tab.Record)) STRIP else 0.dp)) {
            when (places.tab) {
                Tab.Record -> RecordPage(app, may, places)
                Tab.Library -> LibraryPages(app, may, places)
                Tab.Tune -> TunePage(app, may)
                Tab.Settings -> SettingsPages(app, may, places)
            }
        }
        BackHandler(places.tab != Tab.Record && !(places.tab == Tab.Library && places.song != null) && !(places.tab == Tab.Settings && places.within != null)) {
            if (recording != null && places.tab == Tab.Library) showRecording() else places.tab = Tab.Record
        }
        val below = under + ICONS + if (recording != null) STRIP else 0.dp
        places.original?.let { OriginalDrawer(app, places, it, below) }
        if (places.sound) SoundDrawer(app, places, below)
        places.adjusting?.let { AdjustingDrawer(app, places, it, below) }
        places.take?.let { TakeDrawer(app, places, it, below) }
        app.recorder.failed?.let { Notice("The take couldn't be recorded", it, below) { app.recorder.failed = null } }
        may.refused?.let {
            val (title, why) = if (it == Manifest.permission.CAMERA) "Zong can't use the camera" to "It needs it to scan the code on your Mac." else "Zong can't hear you" to "It needs the microphone to record you, to tune and to follow you as you sing."
            Notice(title, "$why You can allow it in Android's settings.", below, "Open settings", may::settings) { may.refused = null }
        }
        if (recording != null) Red(recording, open, full, under + ICONS, app.microphone, onOpen = ::showRecording, onShrink = ::shrink, onShrinking = { if (places.tab == Tab.Record) places.tab = Tab.Library }, onStop = app.singing::finish)
        Row(Modifier.align(Alignment.BottomCenter).offset { IntOffset(0, ((under + ICONS).toPx() * (open.value * 5).coerceAtMost(1f)).toInt()) }
            .fillMaxWidth().height(under + ICONS).shadeAbove(colors.shade).background(colors.front).mark(places.tab, recording != null).padding(bottom = under), Arrangement.SpaceEvenly) {
            for (tab in Tab.entries) {
                val on = tab == places.tab
                Box(Modifier.weight(1f).fillMaxHeight().tap { go(tab) }.semantics { contentDescription = tab.name }, Alignment.Center) {
                    Icon(tab.icon, if (on) colors.fg else colors.dim, 30.dp)
                }
            }
        }
    }
}

/** The bar over the icon of the tab you're on: it slides there from the one before, its echoes behind it. */
@Composable private fun Modifier.mark(tab: Tab, recording: Boolean): Modifier {
    val colors = colors
    val marks = listOf(220f to colors.echo3, 400f to colors.echo2, 900f to colors.hot).map { (stiffness, color) ->
        animateFloatAsState(tab.ordinal.toFloat(), spring(Spring.DampingRatioNoBouncy, stiffness), label = "mark") to color
    }
    return drawBehind {
        val (each, long) = size.width / Tab.entries.size to 56.dp.toPx()
        for ((at, color) in marks) drawRect(if (recording) colors.fg else color, Offset((at.value + 0.5f) * each - long / 2, 0f), Size(long, 4.dp.toPx()))
    }
}

/** The shadow of what's in front, on what's just above it. */
private fun Modifier.shadeAbove(shade: Color) = drawBehind {
    val high = 18.dp.toPx()
    drawRect(Brush.verticalGradient(listOf(Color.Transparent, shade), -high, 0f), Offset(0f, -high), Size(size.width, high))
}
