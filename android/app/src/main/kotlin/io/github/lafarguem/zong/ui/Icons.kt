package io.github.lafarguem.zong.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.Dp

/** An icon, drawn in a square of 24 with a line this thick. */
class Drawing(data: String, val thick: Float = 2.7f, val dot: Float? = null) {
    val path: Path = PathParser().parsePathString(data).toPath()
}

object Icons {
    val Record = Drawing("M2.8 12a9.2 9.2 0 1 0 18.4 0a9.2 9.2 0 1 0 -18.4 0", dot = 5.4f)
    val Library = Drawing("M4.5 4v16M10 4v16M15 4.6l4.4 15")
    val Tune = Drawing("M7.4 2.6v6.6a4.6 4.6 0 0 0 9.2 0V2.6M12 13.8v7.6")
    val Sing = Drawing("M12 2.4a3.4 3.4 0 0 1 3.4 3.4v4.8a3.4 3.4 0 0 1 -6.8 0v-4.8a3.4 3.4 0 0 1 3.4 -3.4zM4.8 11a7.2 7.2 0 0 0 14.4 0M12 18.2v3.4")
    val Speaker = Drawing("M3.6 9.4v5.2h3.7l5.2 4.3v-13.8l-5.2 4.3zM16 9a4.3 4.3 0 0 1 0 6M18.7 6.2a8.2 8.2 0 0 1 0 11.6", 2.2f)
    val Start = Drawing("M5.5 5.5v13M18.5 5.5l-9 6.5l9 6.5z")
    val Plus = Drawing("M12 4.5v15M4.5 12h15")
    val Next = Drawing("M9 5l7 7l-7 7")
    val Back = Drawing("M15 5l-7 7l7 7")
    val Chevron = Drawing("M4 8l8 8l8 -8")
    val Play = Drawing("M7 4.5l12 7.5l-12 7.5z")
    val Bin = Drawing("M4 6.5h16M9 6.5v-3h6v3M6 6.5l1 14h10l1 -14M10 10.5v6M14 10.5v6", 2f)
    val Settings = Drawing("M3.5 7.5h8M17.5 7.5h3M3.5 16.5h3M12.5 16.5h8M11.5 7.5a3 3 0 1 0 6 0a3 3 0 1 0 -6 0M6.5 16.5a3 3 0 1 0 6 0a3 3 0 1 0 -6 0", 2.2f)
    val Pause = Drawing("M8 5v14M16 5v14", 4f)
}

@Composable fun Icon(drawing: Drawing, color: Color, size: Dp, modifier: Modifier = Modifier) = Canvas(modifier.size(size)) {
    scale(this.size.width / 24, Offset.Zero) {
        drawPath(drawing.path, color, style = Stroke(drawing.thick, cap = StrokeCap.Round, join = StrokeJoin.Round))
        drawing.dot?.let { drawCircle(color, it, Offset(12f, 12f)) }
    }
}
