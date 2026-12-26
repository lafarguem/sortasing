package io.github.lafarguem.zong.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.window.PopupPositionProvider
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupProperties
import io.github.lafarguem.zong.sound.Microphone
import io.github.lafarguem.zong.sound.Use
import androidx.compose.foundation.layout.offset
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.setProgress

val EDGE = 24.dp  // from the sides of the screen to what's on it
val CLEAR = 64.dp  // the top of the screen, where a finger may not be felt: what's on a page starts under it

/** Goes back, from the top left of a page that's within another. */
@Composable fun Back(modifier: Modifier = Modifier, onClick: () -> Unit) =
    Box(modifier.offset(x = (-14).dp).size(44.dp).tap(onClick = onClick).semantics { contentDescription = "Back" }, Alignment.Center) { Icon(Icons.Back, colors.fg, 22.dp) }

/** Something to know, and what can be done about it, in a drawer. */
@Composable fun Notice(title: String, text: String, below: Dp, action: String? = null, act: () -> Unit = {}, onClosed: () -> Unit) = Drawer(below, true, onClosed, {}) {
    Column(Modifier.fillMaxWidth().padding(horizontal = EDGE).padding(bottom = 28.dp), Arrangement.spacedBy(16.dp)) {
        Text(title, Type.title)
        Text(text, Type.body, colors.dim)
        if (action != null) Slab(action, Modifier.fillMaxWidth()) { act(); onClosed() }
    }
}

/** For who can't see it: how far along it is, and moves it. */
fun Modifier.adjustable(name: String, at: Float, to: (Float) -> Unit) = semantics {
    contentDescription = name
    progressBarRangeInfo = ProgressBarRangeInfo(at.coerceIn(0f, 1f), 0f..1f)
    setProgress { to(it.coerceIn(0f, 1f)); true }
}

/** Words to tap, underlined. */
@Composable fun Link(text: String, modifier: Modifier = Modifier, color: Color = colors.fg, enabled: Boolean = true, onClick: () -> Unit) {
    val line = colors.line
    Box(modifier.heightIn(min = 44.dp).tap(enabled, onClick), Alignment.CenterStart) {
        Text(text, Type.strong, if (enabled) color else colors.dim, Modifier.drawBehind {
            drawRect(line, Offset(0f, size.height + 3.dp.toPx()), Size(size.width, 1.5.dp.toPx()))
        })
    }
}

/** A button. What makes sound is on `colors.hot`. */
@Composable fun Slab(text: String, modifier: Modifier = Modifier, back: Color = colors.fg, enabled: Boolean = true, icon: Drawing? = null, onClick: () -> Unit) {
    val color = (when (back) { colors.fg -> colors.bg; colors.hot -> colors.ink; else -> colors.fg }).copy(alpha = if (enabled) 1f else 0.35f)
    Row(modifier.heightIn(min = 60.dp).tap(enabled, onClick).clip(RoundedCornerShape(12.dp)).background(back), Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally), Alignment.CenterVertically) {
        icon?.let { Icon(it, color, 20.dp) }
        Text(text, Type.strong, color)
    }
}

/** A name, and what's set at the end of its line. */
@Composable fun Choice(name: String, what: @Composable () -> Unit) = Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), Arrangement.spacedBy(20.dp), Alignment.CenterVertically) {
    Text(name, Type.body, colors.dim)
    Box(Modifier.weight(1f), Alignment.CenterEnd) { what() }
}

/** The button that records, three steps of red behind it on the left: they're part of it, so they fade with it under the finger. */
@Composable fun RecordButton(step: Dp, radius: Dp, modifier: Modifier, enabled: Boolean = true, onClick: () -> Unit, content: @Composable () -> Unit) {
    val colors = colors
    Box(modifier.tap(enabled, onClick).semantics { contentDescription = "Record" }.drawBehind {
        val whole = Size(size.width - 3 * step.toPx(), size.height)
        for ((n, color) in listOf(colors.echo3, colors.echo2, colors.hot, colors.fg).withIndex())
            drawRoundRect(color, Offset(n * step.toPx(), 0f), whole, CornerRadius(radius.toPx()))
    }.padding(start = step * 3), Alignment.Center) { content() }
}

@Composable fun Loading(modifier: Modifier, color: Color = colors.soft) = Box(modifier.clip(RoundedCornerShape(10.dp)).background(color))

@Composable fun Progress(share: Float, modifier: Modifier = Modifier) {
    val shown by animateFloatAsState(share, tween(600, easing = LinearEasing), label = "progress")
    val (track, fill) = colors.line to colors.hot
    Canvas(modifier.fillMaxWidth().height(3.dp)) { drawRect(track); drawRect(fill, size = Size(size.width * shown, size.height)) }
}

@Composable fun Field(value: String, hint: String, onDone: () -> Unit = {}, onChange: (String) -> Unit) {
    val line = colors.line
    BasicTextField(value, onChange, Modifier.fillMaxWidth().semantics { contentDescription = hint }, textStyle = Type.body.copy(color = colors.fg), singleLine = true,
        cursorBrush = SolidColor(colors.hot), keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done), keyboardActions = KeyboardActions { onDone() }) { field ->
        Box(Modifier.height(52.dp).drawBehind { drawRect(line, Offset(0f, size.height - 1.5.dp.toPx()), Size(size.width, 1.5.dp.toPx())) }, Alignment.CenterStart) {
            if (value.isEmpty()) Text(hint, color = colors.dim)
            field()
        }
    }
}

/** What's picked, to tap for the others. It opens `up`, or down. */
@Composable fun <T> Menu(options: List<T>, picked: T, name: (T) -> String, modifier: Modifier = Modifier, up: Boolean = false, enabled: Boolean = true, atEnd: Boolean = false, onPick: (T) -> Unit) {
    var open by remember { mutableStateOf(false) }
    val choice = enabled && options.size > 1
    Box(modifier) {
        Row(Modifier.fillMaxWidth().heightIn(min = 44.dp).tap(choice) { open = true }, Arrangement.spacedBy(8.dp, if (atEnd) Alignment.End else Alignment.Start), Alignment.CenterVertically) {
            Text(name(picked), Type.strong, if (enabled) colors.fg else colors.dim, Modifier.weight(1f, fill = false), lines = 1)
            if (choice) Icon(Icons.Chevron, colors.dim, 14.dp)
        }
        if (open) Options(up, atEnd, { open = false }, if (up) options.size - 1 - options.indexOf(picked) else options.indexOf(picked)) {
            for (option in if (up) options.reversed() else options) Option(name(option), option == picked) { open = false; onPick(option) }
        }
    }
}

/** Words to tap for what can be done, each by its name. */
@Composable fun Actions(text: String, enabled: Boolean, vararg actions: Pair<String, () -> Unit>) {
    var open by remember { mutableStateOf(false) }
    Box {
        Link(text, enabled = enabled) { open = true }
        if (open) Options(up = true, atEnd = true, { open = false }) { for ((name, act) in actions) Option(name) { open = false; act() } }
    }
}

@Composable private fun Options(up: Boolean, atEnd: Boolean, onClose: () -> Unit, picked: Int = 0, options: @Composable () -> Unit) =
    Popup(remember(up, atEnd) { Beside(up, atEnd) }, onClose, PopupProperties(focusable = true)) {
        Column(Modifier.shadow(16.dp, RoundedCornerShape(12.dp)).background(colors.front).heightIn(max = OPTION * 6.5f)
            .verticalScroll(rememberScrollState(with(LocalDensity.current) { (OPTION * (picked - 2)).roundToPx() }.coerceAtLeast(0))).padding(vertical = 8.dp).widthIn(210.dp, 320.dp).width(IntrinsicSize.Max)) { options() }
    }

/** Over what's tapped (`up`) or under it, whichever way there's room. It's no larger than it looks: a tap beside it closes it. */
private class Beside(private val up: Boolean, private val atEnd: Boolean) : PopupPositionProvider {
    override fun calculatePosition(anchorBounds: IntRect, windowSize: IntSize, layoutDirection: LayoutDirection, popupContentSize: IntSize): IntOffset {
        val (over, under) = anchorBounds.top - popupContentSize.height to anchorBounds.bottom
        val y = if (up && over >= 0 || under + popupContentSize.height > windowSize.height) over else under
        val x = if (atEnd) anchorBounds.right - popupContentSize.width else anchorBounds.left
        return IntOffset(x.coerceIn(0, maxOf(0, windowSize.width - popupContentSize.width)), maxOf(0, y))
    }
}

/** `picked`: whether it's the one that is, where one of them is. */
@Composable private fun Option(name: String, picked: Boolean? = null, onClick: () -> Unit) =
    Row(Modifier.fillMaxWidth().height(OPTION).tap(onClick = onClick).padding(start = if (picked == null) 24.dp else 14.dp, end = 24.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        if (picked != null) Box(Modifier.size(7.dp).background(if (picked) colors.hot else Color.Transparent, CircleShape))
        Text(name, Type.strong, lines = 1)
    }

private val OPTION = 48.dp  // how tall each is: some more than six are shown at once

@Composable fun Microphones(microphone: Microphone, use: Use, modifier: Modifier = Modifier, up: Boolean = false, enabled: Boolean = true, atEnd: Boolean = false) =
    Menu(microphone.inputs, microphone.input(use), { it.name }, modifier, up, enabled, atEnd) { microphone.choose(use, it) }

@Composable fun Slider(value: Float, name: String, modifier: Modifier = Modifier, onChange: (Float) -> Unit) {
    val (track, fill) = colors.line to colors.hot
    val change by rememberUpdatedState(onChange)
    Canvas(modifier.height(44.dp).adjustable(name, value, change)
        .pointerInput(Unit) { detectTapGestures { change((it.x / size.width).coerceIn(0f, 1f)) } }
        .pointerInput(Unit) { detectHorizontalDragGestures { event, _ -> event.consume(); change((event.position.x / size.width).coerceIn(0f, 1f)) } }) {
        val (thick, knob) = 4.dp.toPx() to 9.dp.toPx()
        val at = knob + (size.width - 2 * knob) * value
        fun bar(color: Color, to: Float) = drawRoundRect(color, Offset(0f, center.y - thick / 2), Size(to, thick), CornerRadius(thick))
        bar(track, size.width)
        bar(fill, at)
        drawCircle(fill, knob, Offset(at, center.y))
    }
}
