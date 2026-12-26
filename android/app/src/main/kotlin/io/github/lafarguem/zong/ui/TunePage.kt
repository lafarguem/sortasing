package io.github.lafarguem.zong.ui

import android.Manifest
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleStartEffect
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.sound.Use
import uniffi.zong_core.Tuned
import uniffi.zong_core.tunerLimits
import kotlin.math.abs
import kotlin.math.roundToInt
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember

private val limits = tunerLimits()

private fun advice(cents: Double): String {
    if (abs(cents) <= limits.inTuneCents) return "In tune"
    val (way, side) = if (cents < 0) "Tune up ↑" to "flat" else "Tune down ↓" to "sharp"
    if (abs(cents) < 100) return "$way ${abs(cents).roundToInt()}¢ $side"
    val away = (abs(cents) / 100).roundToInt()
    return "$way $away semitone${if (away == 1) "" else "s"} $side"
}

@Composable private fun Tuned.color() = if (abs(cents) <= limits.inTuneCents) colors.ok else if (abs(cents) <= limits.nearCents) colors.near else colors.far

@Composable fun TunePage(app: Zong, may: May) {
    val tuner = app.tuner
    var hears by remember { mutableStateOf(may.can(Manifest.permission.RECORD_AUDIO)) }
    var asked by remember { mutableStateOf(false) }  // once: it's refused every time after that
    fun start() { hears = true; tuner.start() }
    LifecycleStartEffect(Unit) {
        hears = may.can(Manifest.permission.RECORD_AUDIO)
        if (hears) tuner.start() else if (!asked) { asked = true; may.listening(::start) }
        onStopOrDispose { tuner.stop() }
    }
    val reading = tuner.reading
    val strings = tuner.tuning.strings
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.weight(1f).fillMaxWidth().padding(horizontal = EDGE), Arrangement.Center) {
            if (!hears) {
                Text("Zong can't hear you", Type.title, colors.dim)
                Link("Allow the microphone", Modifier.padding(top = 8.dp)) { may.listening(::start) }
            } else if (reading == null) Text("Pluck a string…", Type.title, colors.dim)
            else {
                Text(strings[reading.string.toInt()], Type.huge, reading.color(), lines = 1)
                Text(advice(reading.cents), Type.title, reading.color())
            }
        }
        val (track, middle) = colors.line to colors.fg
        val needle = reading?.color()
        Canvas(Modifier.fillMaxWidth().padding(horizontal = EDGE).height(42.dp)) {
            drawRect(track, Offset(0f, center.y - 1.dp.toPx() / 2), Size(size.width, 1.dp.toPx()))
            drawRect(middle, Offset(center.x - 1.5.dp.toPx(), 0f), Size(3.dp.toPx(), size.height))
            if (reading != null && needle != null) {
                val wide = 12.dp.toPx()
                val at = center.x + (reading.cents / 50).coerceIn(-1.0, 1.0).toFloat() * (size.width - wide) / 2
                drawRoundRect(needle, Offset(at - wide / 2, 5.dp.toPx()), Size(wide, size.height - 10.dp.toPx()), CornerRadius(3.dp.toPx()))
            }
        }
        Row(Modifier.fillMaxWidth().padding(horizontal = EDGE, vertical = 6.dp), Arrangement.SpaceBetween) {
            Text("Flat", Type.small, colors.dim)
            Text("Sharp", Type.small, colors.dim)
        }
        Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 14.dp)) {  // tap a string to keep to it, again to leave it
            for ((i, string) in strings.withIndex()) {
                val on = reading?.string?.toInt() == i
                Box(Modifier.weight(1f).height(56.dp).tap { tuner.only = i.takeIf { tuner.only != i } }, Alignment.Center) {
                    Text(string, Type.name, if (on) reading!!.color() else if (tuner.only == i) colors.fg else colors.dim)
                }
            }
        }
        Row(Modifier.fillMaxWidth().height(56.dp).padding(horizontal = EDGE), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
            Menu(tuner.all, tuner.tuning, { it.name }, Modifier.weight(1f), up = true, onPick = tuner::choose)
            Microphones(app.microphone, Use.Tune, Modifier.weight(1f), up = true, enabled = app.recorder.now == null, atEnd = true)
        }
    }
}
