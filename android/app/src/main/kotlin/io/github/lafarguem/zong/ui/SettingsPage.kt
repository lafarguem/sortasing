package io.github.lafarguem.zong.ui

import android.text.format.DateUtils
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.unit.dp
import io.github.lafarguem.zong.Zong
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable fun SettingsPages(app: Zong, may: May, places: Places) {
    BackHandler(places.scanning) { places.scanning = false }
    if (places.scanning) ScanPage(app) { places.scanning = false } else SettingsPage(app, may, places)
}

@Composable private fun SettingsPage(app: Zong, may: May, places: Places) = Column(Modifier.fillMaxSize()) {
    val sync = app.sync
    Column(Modifier.weight(1f).padding(horizontal = EDGE)) {
        Text("Settings", Type.page, modifier = Modifier.padding(bottom = 16.dp))
        Setting("Your Mac", when {
            sync.link == null -> "Not paired"
            sync.refused -> "It doesn't know this phone anymore"
            sync.there -> "Connected"
            sync.synced > 0 -> "Synced ${DateUtils.getRelativeTimeSpanString(sync.synced, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS)}"
            else -> "Out of reach"
        }) {
            if (sync.link == null || sync.refused) Link("Pair") { may.seeing { places.scanning = true } } else Link("Unpair", onClick = sync::unpair)
        }
        val bytes by produceState(0L, app.songs.all, app.tracker.got) { value = withContext(Dispatchers.IO) { app.songs.bytes + app.tracker.bytes } }
        Setting("Storage", if (bytes >= 1_000_000_000) "%.1f GB".format(bytes / 1e9) else "${bytes / 1_000_000} MB") {}
    }
}

@Composable private fun Setting(name: String, value: String, action: @Composable () -> Unit) {
    val line = colors.line
    Row(Modifier.fillMaxWidth().drawBehind { drawRect(line, Offset(0f, size.height - 1), Size(size.width, 1f)) }.padding(vertical = 14.dp),
        Arrangement.SpaceBetween, Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) { Text(name, Type.strong); Text(value, Type.small, colors.dim) }
        action()
    }
}
