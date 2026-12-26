package io.github.lafarguem.zong.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import java.util.Locale

@Immutable
class Colors(val bg: Color, val fg: Color, val dim: Color, val soft: Color, val line: Color, val echo2: Color, val echo3: Color,
             val ok: Color, val near: Color, val far: Color, val key: Color,  // key: the rows of a piano's black keys
             val front: Color, val shade: Color) {  // front: what's in front of the pages, and its shadow on them
    val hot = Color(0xFFFF4B33)
    val ink = Color(0xFF1B0906)  // on what's hot
}

private val Light = Colors(Color(0xFFF7F4EE), Color(0xFF1B1916), Color(0xFF6D675D), Color(0xFFECE7DD), Color(0xFFDDD7CA), Color(0xFFFB9A8B),
    Color(0xFFF6C9C1), Color(0xFF23804A), Color(0xFF8F7000), Color(0xFFC8301B), Color(0xFFECE7DD),
    Color(0xFFFFFFFF), Color(0x1F1B1916))
private val Dark = Colors(Color(0xFF151412), Color(0xFFF3EEE4), Color(0xFFA19A8E), Color(0xFF211F1C), Color(0xFF2E2B27), Color(0xFF8F2726),
    Color(0xFF4A1718), Color(0xFF4FB87B), Color(0xFFD9B23C), Color(0xFFFF6A55), Color(0xFF0E0D0C),
    Color(0xFF2B2824), Color(0x8C000000))

val LocalColors = staticCompositionLocalOf { Dark }
val colors @Composable get() = LocalColors.current

@Composable fun Theme(content: @Composable () -> Unit) =
    CompositionLocalProvider(LocalColors provides if (isSystemInDarkTheme()) Dark else Light, content = content)

/** The app's lettering: heavy and tight when it's large, plain when it's small. */
object Type {
    private fun heavy(size: Int, line: Float = 1.1f) = TextStyle(fontSize = size.sp, lineHeight = (size * line).sp, fontWeight = FontWeight(800),
        letterSpacing = (-0.035).em, fontFeatureSettings = "tnum")
    val huge = heavy(150, 1f)
    val figure = heavy(76, 1f)
    val page = heavy(40, 1.05f)
    val title = heavy(30)
    val name = heavy(23)
    val lyrics = heavy(20, 1.2f)
    val figures = heavy(24)
    val body = TextStyle(fontSize = 16.sp, lineHeight = 22.sp)
    val strong = TextStyle(fontSize = 16.sp, lineHeight = 22.sp, fontWeight = FontWeight(600))
    val small = TextStyle(fontSize = 14.sp, lineHeight = 19.sp, fontFeatureSettings = "tnum")
}

@Composable fun Text(text: String, style: TextStyle = Type.body, color: Color = colors.fg, modifier: Modifier = Modifier, lines: Int = Int.MAX_VALUE) =
    BasicText(text, modifier, style.copy(color = color), maxLines = lines, overflow = TextOverflow.Ellipsis)

@Composable fun Text(text: AnnotatedString, style: TextStyle = Type.body, color: Color = colors.fg, modifier: Modifier = Modifier, lines: Int = Int.MAX_VALUE) =
    BasicText(text, modifier, style.copy(color = color), maxLines = lines, overflow = TextOverflow.Ellipsis)

/** To be tapped: it fades a little under the finger. */
fun Modifier.tap(enabled: Boolean = true, onClick: () -> Unit) = composed {
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    graphicsLayer { alpha = if (pressed) 0.6f else 1f }.clickable(source, null, enabled, role = Role.Button, onClick = onClick)
}

fun clock(seconds: Int) = "${seconds / 60}:${"%02d".format(seconds % 60)}"

/** A rating, as the Mac writes it. */
fun outOfTen(rating: Double) = "%.1f".format(Locale.US, rating)
