package io.github.lafarguem.zong.ui

import android.text.format.DateFormat
import android.text.format.DateUtils
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.State
import io.github.lafarguem.zong.library.Take
import io.github.lafarguem.zong.library.stamp
import io.github.lafarguem.zong.library.stamped
import io.github.lafarguem.zong.sound.Use
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

/** What the app may do: each asks first if it has to, and goes on if you agree. */
interface May {
    fun can(permission: String): Boolean
    var refused: String?  // the permission you just didn't give, until that's been explained
    fun settings()  // opens Android's, for the app
    fun listening(then: () -> Unit)
    fun recording(then: () -> Unit)
    fun seeing(then: () -> Unit)
}

@Composable fun RecordPage(app: Zong, may: May, places: Places) = Column(Modifier.fillMaxSize()) {
    RecordButton(14.dp, 24.dp, Modifier.weight(1f).fillMaxWidth().padding(start = EDGE, end = EDGE, top = 12.dp), onClick = { may.recording { app.recorder.start() } }) {
        Box(Modifier.size(132.dp).border(10.dp, colors.hot, CircleShape).padding(18.dp).background(colors.hot, CircleShape))
    }
    Box(Modifier.padding(horizontal = EDGE, vertical = 8.dp)) { Microphones(app.microphone, Use.Record, Modifier.fillMaxWidth(), up = true) }
    Box(Modifier.fillMaxWidth().height(84.dp)) { Latest(app, places) }
}

/** The latest take: what's become of it. */
@Composable private fun Latest(app: Zong, places: Places) {
    val here = app.takes.all.firstOrNull { it.pending }
    val filed = app.songs.all.flatMap { it.takes }.maxByOrNull { it.recorded }
    if (here != null && (filed == null || stamp(here.started) >= filed.recorded)) TakeRow(app, here) { places.take = Shown.Here(here.id) }
    else if (filed != null) Row(filed.song, "Take ${filed.number} · ${day(filed.recorded)}", filed.rated.overall) {
        places.take = Shown.Filed(filed.song, filed.file)
    }
}

@Composable fun TakeRow(app: Zong, take: Take, onClick: () -> Unit) = Row(when (take.state) {
    State.Recording, State.Kept, State.Waiting -> take.song ?: "Waiting"
    State.Filing -> if (take.song == null) "Sorting…" else "Rating…"
    State.Question -> "Which song is this?"
    State.Failed -> couldnt(take)
    State.Filed -> take.song ?: "Unsorted"
}, "${time(take.started)} · ${clock(take.seconds.toInt())}", take.rated?.overall, urgent = take.state == State.Question || take.state == State.Failed, progress = if (take.state == State.Filing) app.takes.progress(take) ?: 0f else null, onClick = onClick)

/** Its song may be known: then it's only that it can't be rated. */
fun couldnt(take: Take) = if (take.song == null) "Couldn't be sorted" else "Couldn't be rated"

/** A take or a song, in a list. `progress`: how much of sorting it is done, meanwhile. */
@Composable fun Row(name: String, under: String, rating: Double?, urgent: Boolean = false, progress: Float? = null, onClick: () -> Unit) = Box {
    Row(Modifier.fillMaxWidth().tap(onClick = onClick).padding(horizontal = EDGE, vertical = 11.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(name, Type.name, lines = 1)
            Text(under, Type.small, if (urgent) colors.far else colors.dim, lines = 1)
        }
        if (rating != null) Text(outOfTen(rating), Type.figures)
    }
    if (progress != null) Progress(progress, Modifier.align(Alignment.BottomCenter).padding(horizontal = EDGE))
}

@Composable fun time(at: Long): String {
    val context = LocalContext.current
    val hour = DateFormat.getTimeFormat(context).format(Date(at))
    return if (DateUtils.isToday(at)) hour else "${date(at)} $hour"
}

private fun date(at: Long): String {
    val that = Calendar.getInstance().apply { timeInMillis = at }
    val thisYear = that.get(Calendar.YEAR) == Calendar.getInstance().get(Calendar.YEAR)
    return SimpleDateFormat(DateFormat.getBestDateTimePattern(Locale.getDefault(), if (thisYear) "d MMM" else "d MMM yyyy"), Locale.getDefault()).format(Date(at))
}

/** When a take in the library was recorded. */
@Composable fun day(recorded: String): String = stamped(recorded)?.let { time(it) } ?: recorded
