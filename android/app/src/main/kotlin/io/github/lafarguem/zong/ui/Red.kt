package io.github.lafarguem.zong.ui

import android.app.Activity
import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.AnimationVector1D
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.util.lerp
import androidx.core.view.WindowCompat
import io.github.lafarguem.zong.sound.Loudness
import io.github.lafarguem.zong.sound.Microphone
import io.github.lafarguem.zong.sound.Recording
import kotlinx.coroutines.launch

/** The take being recorded: a red strip over the icons (`open` at 0), or the whole screen (1), or anything between, as it's
 * dragged. The time, the wave and Stop are the same ones all along: they move and grow. */
@Composable fun Red(recording: Recording, open: Animatable<Float, AnimationVector1D>, opens: Boolean, below: Dp, microphone: Microphone,
                    onOpen: () -> Unit, onShrink: () -> Unit, onShrinking: () -> Unit, onStop: () -> Unit) {
    val scope = rememberCoroutineScope()
    val hot = colors.hot
    val ink = colors.ink
    val isOpen by remember { derivedStateOf { open.value > 0.5f } }
    val top = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    val bottom = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    val way = remember { mutableFloatStateOf(1f) }  // how far it's dragged from one to the other
    BackHandler(isOpen, onShrink)
    DarkStatusIcons(isOpen)

    Layout({
        Box(Modifier.draggable(rememberDraggableState { moved ->
            if (opens) { onShrinking(); scope.launch { open.snapTo((open.value - moved / way.floatValue).coerceIn(0f, 1f)) } }
        }, Orientation.Vertical, onDragStopped = { speed ->
            if (opens) scope.launch { open.animateTo(if (open.value - speed / way.floatValue * 0.15f > 0.5f) 1f else 0f, quick(), -speed / way.floatValue) }
        }).clickable(null, null, !isOpen, onClickLabel = "Show the recording", onClick = onOpen).drawBehind { val round = 16.dp.toPx() * (1 - open.value); drawRoundRect(hot, size = Size(size.width, size.height + round), cornerRadius = CornerRadius(round)) })
        Text(clock(recording.seconds), Type.huge, ink, Modifier.graphicsLayer {
            val scale = lerp(SMALL, if (recording.seconds < 600) 1f else 0.78f, open.value)
            scaleX = scale
            scaleY = scale
            transformOrigin = TransformOrigin(0f, 0f)
        }, lines = 1)
        Wave(recording.loudness, ink)
        Box(Modifier.tap(onClick = onStop).clip(RoundedCornerShape(12.dp)).background(ink).semantics { contentDescription = "Stop" }, Alignment.Center) {
            Text("Stop", Type.title, Color(0xFFFFE9E4), Modifier.graphicsLayer { val scale = lerp(0.6f, 1.1f, open.value); scaleX = scale; scaleY = scale }, lines = 1)
        }
        Text(recording.take.tracks[0].microphone, Type.strong, ink, Modifier.graphicsLayer { alpha = shown(open.value) })
        Box(Modifier.graphicsLayer { alpha = shown(open.value) }.tap(isOpen, onShrink).semantics { contentDescription = "Shrink" }, Alignment.Center) {
            Icon(Icons.Chevron, ink, 24.dp)
        }
    }, Modifier.fillMaxSize()) { parts, constraints ->
        val p = open.value
        val (w, h) = constraints.maxWidth to constraints.maxHeight
        fun px(value: Dp) = value.roundToPx()
        val strip = px(STRIP)
        way.floatValue = (h - px(below) - strip).toFloat()
        val start = lerp(h - px(below) - strip, 0, p)
        val back = parts[0].measure(Constraints.fixed(w, h - start))
        val time = parts[1].measure(Constraints())
        val stopHigh = lerp(px(44.dp), px(112.dp), p)
        val stopWide = lerp(px(92.dp), w - 2 * px(EDGE), p)
        val stop = parts[3].measure(Constraints.fixed(stopWide, stopHigh))
        val waveHigh = lerp(px(32.dp), px(150.dp), p)
        val waveLeft = lerp(px(116.dp), px(EDGE), p)
        val wave = parts[2].measure(Constraints.fixed(lerp(w - px(116.dp) - px(92.dp) - px(EDGE) - px(18.dp), w - 2 * px(EDGE), p), waveHigh))
        val name = parts[4].measure(Constraints())
        val arrow = parts[5].measure(Constraints.fixed(px(96.dp), px(56.dp)))
        layout(w, h) {
            back.place(0, start)
            time.place(lerp(px(EDGE), px(18.dp), p), start + lerp(((strip - time.height * SMALL) / 2).toInt(), (h * 0.25f).toInt(), p))
            wave.place(waveLeft, start + lerp((strip - waveHigh) / 2, (h * 0.47f).toInt(), p))
            stop.place(lerp(w - stopWide - px(16.dp), px(EDGE), p), start + lerp((strip - stopHigh) / 2, h - stopHigh - px(bottom) - px(EDGE), p))
            if (p > 0.6f) {
                name.place(px(EDGE), start + maxOf(px(top), px(CLEAR)))
                arrow.place((w - arrow.width) / 2, h - stopHigh - px(bottom) - px(EDGE) - arrow.height - px(8.dp))
            }
        }
    }
}

private const val SMALL = 0.2f  // the time in the strip, next to the time on the whole screen
private fun shown(open: Float) = ((open - 0.7f) / 0.3f).coerceIn(0f, 1f)

@Composable private fun Wave(loudness: Loudness, color: Color) = Canvas(Modifier) {
    val (wide, apart) = 3.dp.toPx() to 6.dp.toPx()
    loudness.count  // drawn again as it grows
    for (i in 0 until (size.width / apart).toInt()) {
        val high = wide + (size.height - wide) * loudness[i]
        drawRoundRect(color, Offset(size.width - (i + 1) * apart, (size.height - high) / 2), Size(wide, high), CornerRadius(wide))
    }
}

/** On red, the clock and the battery at the top of the screen are dark. */
@Composable private fun DarkStatusIcons(on: Boolean) {
    val view = LocalView.current
    val light = colors.bg.red > 0.5f
    DisposableEffect(on, light) {
        val bars = WindowCompat.getInsetsController((view.context as Activity).window, view)
        bars.isAppearanceLightStatusBars = on || light
        onDispose { bars.isAppearanceLightStatusBars = light }
    }
}
