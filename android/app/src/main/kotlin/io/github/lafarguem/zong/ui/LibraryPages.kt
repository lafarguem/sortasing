package io.github.lafarguem.zong.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animate
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.padding
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.PagerState
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.PointerInputScope
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import io.github.lafarguem.zong.library.Filed
import io.github.lafarguem.zong.library.Kind
import io.github.lafarguem.zong.library.Song
import io.github.lafarguem.zong.library.Stage
import io.github.lafarguem.zong.library.Take
import kotlin.math.roundToInt
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

@Composable fun LibraryPages(app: Zong, may: May, places: Places) {
    val lists = rememberPagerState { 2 }  // Songs, then Takes
    val scrolls = remember { listOf(LazyListState(), LazyListState()) }
    BackHandler(places.song != null) { places.song = null }
    val song = places.song
    when {
        song == null -> Lists(app, places, lists, scrolls)
        places.singing -> SingPage(app, may, places)
        else -> SongPage(app, places, app.songs[song])
    }
}

/** Your songs and your takes, side by side: swipe from one to the other, or tap its name. */
@Composable private fun Lists(app: Zong, places: Places, lists: PagerState, scrolls: List<LazyListState>) = Column(Modifier.fillMaxSize()) {
    val scope = rememberCoroutineScope()
    Row(Modifier.fillMaxWidth().height(60.dp).padding(horizontal = EDGE), Arrangement.spacedBy(18.dp), Alignment.CenterVertically) {
        for ((page, name) in listOf("Songs", "Takes").withIndex()) Box(Modifier.fillMaxHeight().tap { scope.launch { lists.animateScrollToPage(page) } }, Alignment.Center) {
            Text(name, Type.page, if (page == lists.targetPage) colors.fg else colors.dim)
        }
        Box(Modifier.weight(1f).offset(x = 11.dp), Alignment.CenterEnd) {
            if (lists.targetPage == 0) Box(Modifier.size(46.dp).tap { places.original = Adding(null) }.semantics { contentDescription = "Add a song" }, Alignment.Center) { Icon(Icons.Plus, colors.fg, 24.dp) }
        }
    }
    HorizontalPager(lists, Modifier.weight(1f), beyondViewportPageCount = 1) { page ->
        if (page == 0) Songs(app, places, scrolls[0]) else Takes(app, places, scrolls[1])
    }
    app.sync.getting?.let { (done, of) -> if (of > 1) Getting(done, of, Modifier.padding(horizontal = EDGE, vertical = 8.dp)) }
}

/** Songs are coming from the Mac. */
@Composable private fun Getting(done: Int, of: Int, modifier: Modifier) = Column(modifier) {
    Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { Text("Getting your songs…", Type.small, colors.dim); Text("$done of $of", Type.small, colors.dim) }
    Progress(done.toFloat() / of, Modifier.padding(top = 8.dp))
}

/** What's said where there's nothing yet, and how to pair with the Mac, if that's what's missing. */
@Composable private fun Nothing(app: Zong, places: Places, why: String) = Column(Modifier.padding(vertical = 24.dp), Arrangement.spacedBy(20.dp)) {
    Text(why, Type.body, colors.dim)
    if (app.sync.link == null) Slab("Pair with your Mac", Modifier.fillMaxWidth()) { places.tab = Tab.Settings }
}

@Composable private fun Takes(app: Zong, places: Places, scroll: LazyListState) {
    val here = app.takes.all.filter(Take::pending)
    val filed = remember(app.songs.all) { app.songs.all.flatMap(Song::takes).sortedByDescending(Filed::recorded) }
    LazyColumn(Modifier.fillMaxSize(), scroll) {
        if (here.isEmpty() && filed.isEmpty()) item { Box(Modifier.padding(horizontal = EDGE)) { Nothing(app, places, "No takes yet.") } }
        items(here, Take::id) { TakeRow(app, it) { places.take = Shown.Here(it.id) } }
        items(filed, { "${it.song}/${it.file}" }) { take ->
            Row(take.song, "Take ${take.number} · ${day(take.recorded)}${if (take.sungAlong) " · sung along" else ""}", take.rated.overall) {
                places.take = Shown.Filed(take.song, take.file)
            }
        }
    }
}

@Composable private fun Songs(app: Zong, places: Places, scroll: LazyListState) {
    var asked by rememberSaveable { mutableStateOf("") }
    LazyColumn(Modifier.fillMaxSize(), scroll) {
        item { Column(Modifier.padding(horizontal = EDGE).padding(bottom = 10.dp)) {
            if (app.songs.all.isEmpty()) Nothing(app, places, "No songs yet.") else Field(asked, "Find a song") { asked = it }
        } }
        items(app.songs.all.filter { it.title.contains(asked.trim(), ignoreCase = true) }, Song::title) { song ->
            val coming = app.originals.coming(song.title)
            Row(song.title, coming?.said() ?: takes(song), song.rating,
                urgent = coming?.stage == Stage.Unlike || coming?.stage == Stage.Failed) { places.song = song.title }
        }
    }
}

@Composable private fun Gone(places: Places) { LaunchedEffect(Unit) { places.song = null } }

@Composable private fun SongPage(app: Zong, places: Places, song: Song?) {
    if (song == null) return Gone(places)
    val line = colors.line
    val scroll = rememberLazyListState()
    var titled by remember { mutableIntStateOf(Int.MAX_VALUE) }  // how tall its name is
    val (from, over) = with(LocalDensity.current) { 44.dp.toPx() to 72.dp.toPx() }
    val past by remember(from, over) { derivedStateOf {  // from when its last line starts to go, to a little after it's gone
        if (scroll.firstVisibleItemIndex > 0) 1f else ((scroll.firstVisibleItemScrollOffset - (titled - from).coerceAtLeast(0f)) / over).coerceIn(0f, 1f)
    } }
    Returning(scroll, { shown ->
        Back { places.song = null }
        Text(song.title, Type.name, modifier = Modifier.graphicsLayer { alpha = shown(); translationY = (1 - shown()) * 16.dp.toPx() }, lines = 1)
    }, { past }) { LazyColumn(Modifier.fillMaxSize(), scroll, PaddingValues(top = BAR)) {
        item {
            Column(Modifier.padding(horizontal = EDGE)) {
                Text(song.title, Type.page, modifier = Modifier.onSizeChanged { titled = it.height })
                Text(takes(song), Type.body, colors.dim, Modifier.padding(top = 6.dp))
                Ratings(song, places.kind, { places.kind = it }, Modifier.padding(top = 28.dp)) { places.take = Shown.Filed(song.title, it.file) }
                if (song.canSing) Slab("Sing along", Modifier.fillMaxWidth().padding(top = 32.dp), colors.hot, app.recorder.now == null, Icons.Sing) {
                    app.singing.open(song.title)
                    places.singing = true
                }
                OriginalRow(app, places, song, Modifier.padding(top = if (song.canSing) 12.dp else 32.dp))
                if (song.takes.isNotEmpty()) Text("Takes", Type.name, modifier = Modifier.padding(top = 28.dp, bottom = 6.dp))
            }
        }
        items(song.takes.reversed(), Filed::file) { take ->
            Row(Modifier.fillMaxWidth().padding(horizontal = EDGE).drawBehind { drawRect(line, Offset(0f, size.height - 1), Size(size.width, 1f)) }
                .tap { places.take = Shown.Filed(song.title, take.file) }.height(68.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Take ${take.number}", Type.strong)
                    Text("${day(take.recorded)}${if (take.sungAlong) " · sung along" else ""}", Type.small, colors.dim, lines = 1)
                }
                take.rated.overall?.let { Text(outOfTen(it), Type.figures) }
            }
        }
        item { Box(Modifier.height(24.dp)) }
    } }
}

private val BAR = 44.dp

/** A page with a bar at its top, which goes away with what's scrolled and comes back as soon as it's scrolled the other way.
 * As what the page starts with goes `past`, from 0 to 1, the bar says what it is: it's told how far that has appeared. */
@Composable private fun Returning(scroll: LazyListState, bar: @Composable RowScope.(shown: () -> Float) -> Unit, past: () -> Float, page: @Composable () -> Unit) {
    val high = with(LocalDensity.current) { BAR.toPx() }
    val scope = rememberCoroutineScope()
    var away by remember { mutableFloatStateOf(0f) }  // how much of it is out of sight, in pixels
    val moving = remember(high) { object : NestedScrollConnection {
        var settling: Job? = null

        override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
            settling?.cancel()
            away = (away - consumed.y).coerceIn(0f, high)
            return Offset.Zero
        }

        override suspend fun onPostFling(consumed: Velocity, available: Velocity): Velocity {
            val room = scroll.firstVisibleItemIndex > 0 || scroll.firstVisibleItemScrollOffset >= high  // else there would be nothing in its place
            if (away > 0f && away < high) settling = scope.launch { animate(away, if (room && away > high / 2) high else 0f, animationSpec = quick()) { at, _ -> away = at } }
            return Velocity.Zero
        }
    } }
    val shown = animateFloatAsState(past(), spring(Spring.DampingRatioNoBouncy, 400f), label = "past")  // it follows the finger, and takes its time after a fling
    val (bg, line) = colors.bg to colors.line
    Box(Modifier.fillMaxSize().clipToBounds().nestedScroll(moving)) {
        page()
        Row(Modifier.offset { IntOffset(0, if (scroll.canScrollBackward) -away.roundToInt() else 0) }.fillMaxWidth().height(BAR)
            .drawBehind {
                drawRect(bg)
                drawRect(line, Offset(0f, size.height - 1), Size(size.width, 1f), alpha = shown.value)
            }
            .pointerInput(Unit) {}  // what's under it isn't tapped through it
            .padding(horizontal = EDGE), verticalAlignment = Alignment.CenterVertically) { bar { shown.value } }
    }
}

private fun takes(song: Song) = when (song.takes.size) { 0 -> "No takes yet"; 1 -> "1 take"; else -> "${song.takes.size} takes" }

/** Which take the rating of a song is: the latest of those the graph shows. */
private fun which(song: Song, headline: Filed) = when {
    headline == song.takes.last() -> "Latest"
    song.takes.takeLastWhile { it != headline }.any { it.sungAlong == headline.sungAlong } -> "Take ${headline.number}"  // a later one isn't rated yet
    headline.sungAlong -> "Latest sung along"
    else -> "Latest on your own"
}

/** How it rates, beside how its takes did: a line, with a diamond for those sung along. Touched, it says how the take nearest rated:
 * tapping that again opens it. */
@Composable private fun Ratings(song: Song, kind: Kind, onKind: (Kind) -> Unit, modifier: Modifier, onOpen: (Filed) -> Unit) {
    val every = remember(song.takes) { song.takes.filter { it.rated.overall != null } }
    val mixed = Kind.mixed(every)
    val rated = remember(every, kind) { kind.of(every) }
    var touched by remember(rated) { mutableStateOf<Filed?>(null) }
    val headline = rated.lastOrNull() ?: return
    val shown = headline.rated.overall!!
    if (every.size < 2) return Text(outOfTen(shown), Type.figure, modifier = modifier)
    val (dim, hot, bg) = Triple(colors.dim, colors.hot, colors.bg)
    val (fg, rule) = colors.fg to colors.line
    val (written, said) = rememberTextMeasurer() to Type.strong.copy(color = colors.fg, fontFeatureSettings = "tnum")
    fun PointerInputScope.nearest(x: Float): Filed {
        val edge = 8.dp.toPx()
        return rated[((x - edge) / (size.width - 2 * edge) * (rated.size - 1)).roundToInt().coerceIn(rated.indices)]
    }
    Column(modifier) {
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(24.dp), Alignment.CenterVertically) {
            Column {
                Text(outOfTen(shown), Type.figure)
                Text(which(song, headline), Type.small, colors.dim)
            }
            Canvas(Modifier.weight(1f).height(128.dp).semantics { contentDescription = "Ratings" }.pointerInput(rated) { detectTapGestures { at -> nearest(at.x).let { if (it == touched) onOpen(it) else touched = it } } }
                .pointerInput(rated) { detectHorizontalDragGestures { event, _ -> event.consume(); touched = nearest(event.position.x) } }) {
                val (least, most) = rated.minOf { it.rated.overall!! } to rated.maxOf { it.rated.overall!! }
                val reach = maxOf(1.5, (most - least) / 2)
                val edge = 8.dp.toPx()
                val top = 24.dp.toPx()  // what's said of the one touched is over them
                fun place(take: Filed) = Offset(if (rated.size == 1) size.width / 2 else edge + (size.width - 2 * edge) * rated.indexOf(take) / (rated.size - 1),
                    ((size.height + top) / 2 - ((size.height - top) / 2 - edge) * (take.rated.overall!! - (least + most) / 2) / reach).toFloat())
                touched?.let { take ->
                    val (x, score) = place(take).x to written.measure(outOfTen(take.rated.overall!!), said)
                    drawLine(rule, Offset(x, top), Offset(x, size.height), 2.dp.toPx())
                    drawText(score, topLeft = Offset((x - score.size.width / 2).coerceIn(0f, size.width - score.size.width), 0f))
                }
                val path = Path()
                rated.map(::place).forEachIndexed { i, at -> if (i == 0) path.moveTo(at.x, at.y) else path.lineTo(at.x, at.y) }
                drawPath(path, dim, style = Stroke(2.dp.toPx()))
                fun shape(take: Filed, radius: Dp) = Path().apply {
                    val (at, along) = place(take) to (mixed && take.sungAlong)
                    val r = radius.toPx() * if (along) 1.3f else 1f  // a diamond looks as large as a circle then
                    if (along) { moveTo(at.x, at.y - r); lineTo(at.x + r, at.y); lineTo(at.x, at.y + r); lineTo(at.x - r, at.y); close() }
                    else addOval(Rect(at, r))
                }
                for (take in rated) {
                    if (take == headline) drawPath(shape(take, 6.dp), hot)
                    else if (rated.size <= 14 || (mixed && take.sungAlong)) shape(take, if (rated.size <= 14) 4.dp else 2.dp).let {
                        drawPath(it, bg)
                        drawPath(it, dim, style = Stroke(2.dp.toPx()))
                    }
                }
                touched?.let { drawPath(shape(it, 6.dp), fg) }
            }
        }
        if (mixed) Row(Modifier.fillMaxWidth().padding(top = 4.dp), Arrangement.spacedBy(20.dp, Alignment.End)) {
            for (one in Kind.entries) Box(Modifier.heightIn(min = 44.dp).tap { onKind(one) }.semantics { selected = one == kind }, Alignment.Center) {
                Text(one.said, Type.small.copy(fontWeight = FontWeight(600)), if (one == kind) colors.fg else colors.dim)
            }
        }
    }
}
