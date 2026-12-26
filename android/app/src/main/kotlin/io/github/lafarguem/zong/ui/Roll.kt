package io.github.lafarguem.zong.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.library.Lyric
import io.github.lafarguem.zong.library.Score
import io.github.lafarguem.zong.sound.Moment
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.roundToInt

private const val SPAN = 4.5  // seconds of the song across the picture…
private const val NOW_AT = 0.3f  // …and where "now" is in it
private const val FOLLOWED = 8  // moments of your voice in a row it follows
private const val MARGIN = 3f  // semitones it's kept from the top and bottom
private val NOTES = listOf("A", "A♯", "B", "C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯")

/** A note's name, from semitones from A440. */
fun noteName(note: Int) = "${NOTES[note.mod(12)]}${Math.floorDiv(note + 69, 12) - 1}"

/** What the picture of a melody shows (shared/picture.js on the Mac, which tells more). */
class Roll(val score: Score) {
    var low by mutableFloatStateOf(0f)
    val span: Float
    private var goal: Float? = null  // where it's sliding to

    init {  // around the middle of the melody, in the octave your voice usually sits in
        val pitches = (if (score.notes.isNotEmpty()) score.notes.map { it.pitch } else score.contour.filterNotNull()).sorted()
        fun part(share: Double) = if (pitches.isEmpty()) 0f else pitches[((pitches.size - 1) * share).toInt()]
        span = (ceil(part(0.9) - part(0.1)) + 8).coerceIn(14f, 20f)
        low = (part(0.5) + 12 * score.octaves - span / 2).roundToInt().toFloat()
    }

    fun drag(semitones: Float) { goal = null; low = (low + semitones).coerceIn(-60f, 48 - span) }

    /** Slides to your voice, when it leaves the picture. */
    fun follow(trace: List<Moment>, now: Double) {
        val latest = trace.takeLast(3 * FOLLOWED).filter(Moment::sure).takeLast(FOLLOWED)
        if (latest.size == FOLLOWED && latest.last().at - latest[0].at < 0.5 && now - latest.last().at < 0.5) {
            val from = goal ?: low
            val (least, most) = latest.minOf { it.pitch } to latest.maxOf { it.pitch }
            if (least > from + span - MARGIN) goal = most + MARGIN - span else if (most < from + MARGIN) goal = least - MARGIN
        }
        goal?.let { low += (it - low) * 0.12f; if (abs(it - low) < 0.05f) { low = it; goal = null } }
    }
}

/** Where the melody will be, while the song opens. */
@Composable fun RollComing(modifier: Modifier) {
    val (key, hot) = colors.key to colors.hot
    Canvas(modifier) {
        drawRect(key)
        nowLine(hot)
    }
}

private fun DrawScope.nowLine(color: Color) = drawRect(color, Offset(NOW_AT * size.width, 0f), Size(2.5.dp.toPx(), size.height))

@Composable fun RollPicture(roll: Roll, trace: List<Moment>, now: () -> Double, modifier: Modifier) {
    val colors = colors
    val writing = rememberTextMeasurer()
    val names = remember(colors) { HashMap<Int, TextLayoutResult>() }
    val path = remember { Path() }
    Canvas(modifier.clipToBounds().pointerInput(roll) { detectVerticalDragGestures { _, moved -> roll.drag(moved * roll.span / size.height) } }) {
        val at = now()
        roll.follow(trace, at)
        val low = roll.low
        val step = size.height / roll.span
        fun x(time: Double) = ((NOW_AT + (time - at) / SPAN) * size.width).toFloat()
        fun y(pitch: Float) = size.height - (pitch - low) * step
        for (note in floor(low).toInt()..ceil(low + roll.span).toInt()) {
            if (NOTES[note.mod(12)].length > 1) drawRect(colors.key, Offset(0f, y(note + 0.5f)), Size(size.width, step))
        }
        melody(roll, colors, at, step, ::x, ::y, path)
        sung(trace, colors, at, step, ::x, ::y, path)
        for (note in floor(low).toInt()..ceil(low + roll.span).toInt()) {
            val name = names.getOrPut(note) { writing.measure(noteName(note), Type.small.copy(color = colors.dim, fontSize = Type.small.fontSize * 0.8f)) }
            if (step <= name.size.height && NOTES[note.mod(12)].length > 1) continue
            val (at, pad) = Offset(EDGE.toPx(), y(note.toFloat()) - name.size.height / 2) to 4.dp.toPx()
            drawRoundRect(colors.bg.copy(alpha = 0.8f), at - Offset(pad, 0f), Size(name.size.width + 2 * pad, name.size.height.toFloat()), CornerRadius(pad))  // the notes go under it
            drawText(name, topLeft = at)
        }
        nowLine(colors.hot)
    }
}

private val OCTAVES = listOf(215f, 258f, 300f, 172f)  // hues: violet then purple going up, teal going down, and round again

/** An octave's colour, so that a leap of an octave shows: the plainest where its singer sings it. `over`: lighter, for the line over the notes. */
private fun Colors.octave(octave: Int, over: Boolean = false) =
    if (octave == 0) { if (over) fg else dim } else Color.hsl(OCTAVES[octave.mod(4)], 0.5f, if (over) 0.72f else 0.62f)

/** The melody, in every octave: strongest where its singer sings it. */
private fun DrawScope.melody(roll: Roll, colors: Colors, at: Double, step: Float, x: (Double) -> Float, y: (Float) -> Float, path: Path) {
    val (from, to) = at - NOW_AT * SPAN to at + (1 - NOW_AT) * SPAN
    val (low, high) = roll.low - 1 to roll.low + roll.span + 1
    val score = roll.score
    for (note in score.notes) {
        if (note.end < from) continue
        if (note.start > to) break
        for (octave in -5..5) {
            val pitch = note.pitch + 12 * octave
            if (pitch !in low..high) continue
            val left = x(note.start)
            val (corner, size) = Offset(left, y(pitch + 0.5f) + 1) to Size(maxOf(x(note.end) - left - 2, 3f), step - 2)
            val color = colors.octave(octave)
            drawRoundRect(color.copy(alpha = if (octave == 0) 0.45f else 0.3f), corner, size, CornerRadius(4.dp.toPx()))
            if (octave == 0) {  // outlined, inside its edge
                val edge = 1.5.dp.toPx()
                drawRoundRect(color.copy(alpha = 0.95f), corner + Offset(edge / 2, edge / 2), Size(maxOf(size.width - edge, 1f), size.height - edge),
                    CornerRadius(3.5.dp.toPx()), Stroke(edge))
            }
        }
    }
    val drawn = score.notes.isNotEmpty()  // then the singer is a thin line over the notes
    val first = maxOf(0, (from / score.hop).toInt() - 1)
    val last = minOf(score.contour.size - 1, (to / score.hop).toInt() + 1)
    for (octave in -5..5) {
        path.rewind()
        var before: Float? = null
        for (i in first..last) {
            val pitch = score.contour[i]?.plus(12 * octave)?.takeIf { it in low..high }
            if (pitch != null) {
                if (before != null && abs(pitch - before) < 1.5f) path.lineTo(x(i * score.hop), y(pitch))
                else { path.moveTo(x(i * score.hop), y(pitch)); path.lineTo(x(i * score.hop) + 0.1f, y(pitch)) }
            }
            before = pitch
        }
        drawPath(path, colors.octave(octave, drawn).copy(alpha = if (octave != 0) 0.3f else if (drawn) 0.7f else 0.6f),
            style = Stroke(if (drawn) 1.5.dp.toPx() else maxOf(5.dp.toPx(), step * 0.5f), cap = StrokeCap.Round, join = StrokeJoin.Round))
    }
}

/** What you sang: green on the melody's note, yellow a semitone off, red further. */
private fun DrawScope.sung(trace: List<Moment>, colors: Colors, at: Double, step: Float, x: (Double) -> Float, y: (Float) -> Float, path: Path) {
    fun kind(moment: Moment): Color = when (val off = moment.off?.let(::abs)) { null -> colors.fg; in 0f..0.5f -> colors.ok; in 0.5f..1.5f -> colors.near; else -> colors.far }
    var from = trace.size
    while (from > 0 && trace[from - 1].at > at - NOW_AT * SPAN - 0.5) from--
    var i = from
    while (i < trace.size) {
        val start = trace[i]
        val note = start.pitch.roundToInt()
        var end = i
        while (end + 1 < trace.size && trace[end + 1].at - trace[end].at < 0.06 && trace[end + 1].pitch.roundToInt() == note
            && trace[end + 1].sure == start.sure && kind(trace[end + 1]) == kind(start)) end++
        val left = x(start.at)
        drawRoundRect(kind(start).copy(alpha = if (start.sure) 0.45f else 0.15f), Offset(left, y(note + 0.5f) + 1), Size(maxOf(x(trace[end].at) - left, 3f), step - 2), CornerRadius(4.dp.toPx()))
        i = end + 1
    }
    i = from
    while (i < trace.size) {  // your pitch itself, in the colour of what it's near to
        path.rewind()
        path.moveTo(x(trace[i].at), y(trace[i].pitch))
        val start = i++
        while (i < trace.size && trace[i].at - trace[i - 1].at < 0.06 && abs(trace[i].pitch - trace[i - 1].pitch) < 2) {
            path.lineTo(x(trace[i].at), y(trace[i].pitch))
            if (kind(trace[i]) != kind(trace[start])) break
            i++
        }
        drawPath(path, kind(trace[start]), style = Stroke(3.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
    }
}

/** The line being sung, or about to be, what's been sung of it apart from what's to come, and the one after it. */
@Composable fun Lyrics(lyrics: List<Lyric>, now: Double, modifier: Modifier) = Column(modifier, Arrangement.spacedBy(6.dp)) {
    var at = -1
    for ((i, line) in lyrics.withIndex()) if (now >= minOf(line.start, maxOf(line.start - 1, if (i > 0) lyrics[i - 1].end else -9.0))) at = i else break
    val line = lyrics.getOrNull(at)?.takeUnless { now > it.end + 2 && at + 1 < lyrics.size }
    val coming = lyrics.drop(at + 1)
    if (line != null) {
        val cut = remember(line, line.words.count { it.start <= now }, line.words.lastOrNull { it.start <= now }?.letters?.lastOrNull { it.second <= now }) { sungOf(line, now) }
        Text(buildAnnotatedString {
            append(line.text.take(cut))
            withStyle(SpanStyle(colors.dim)) { append(line.text.drop(cut)) }
        }, Type.lyrics, lines = 3)
    } else coming.firstOrNull()?.let { Text(it.text, Type.lyrics, colors.dim, lines = 3) }
    coming.getOrNull(if (line == null) 1 else 0)?.let { Text(it.text, Type.strong, colors.dim, lines = 2) }
}

private val WORD = Regex("[\\p{L}\\p{N}]+(?:['’][\\p{L}\\p{N}]+)*")

/** How many characters of the line have been sung: whole words, and within one that's on several notes, some letters. */
private fun sungOf(line: Lyric, now: Double): Int {
    val sung = line.words.count { it.start <= now }
    if (sung == 0) return 0
    val written = WORD.findAll(line.text).toList()
    val word = written.getOrNull(sung - 1) ?: return line.text.length
    val letters = line.words[sung - 1].letters
    val said = letters.lastOrNull { it.second <= now }?.first ?: 0
    if (letters.isEmpty() || said >= letters.last().first) return written.getOrNull(sung)?.range?.first ?: line.text.length
    var seen = 0
    return word.range.first + (word.value.indices.firstOrNull { i -> seen >= said || (word.value[i].isLetterOrDigit() && ++seen > said) } ?: word.value.length)
}
