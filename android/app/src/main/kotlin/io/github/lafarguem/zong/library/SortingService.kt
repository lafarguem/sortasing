package io.github.lafarguem.zong.library

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PowerManager
import androidx.compose.runtime.snapshotFlow
import io.github.lafarguem.zong.MainActivity
import io.github.lafarguem.zong.R
import io.github.lafarguem.zong.Zong
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.launch

/** Keeps the app going while takes are sorted, with the phone locked or in another app. */
class SortingService : Service() {
    private val awake by lazy { getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "zong:sorting") }

    private val scope = MainScope()
    private var telling: Job? = null  // the notification how it goes

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, id: Int): Int {
        val app = application as Zong
        val notifications = getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(NotificationChannel("sorting", "Sorting", NotificationManager.IMPORTANCE_LOW))
        startForeground(NOTIFICATION, notification(told(app)), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROCESSING)
        if (!awake.isHeld) awake.acquire(LONGEST)
        app.sorter.soon()
        if (!app.sorter.busy) stopSelf()
        else if (telling == null) telling = scope.launch {
            snapshotFlow { told(app) }.conflate().collect { notifications.notify(NOTIFICATION, notification(it)); delay(1000) }  // Android drops those that come too often
        }
        return START_STICKY  // the app may be closed meanwhile, for its memory: it goes on once there's some
    }

    /** What the notification says: `percent` is null when that's not known yet. */
    private data class Told(val title: String, val text: String?, val percent: Int?)

    private fun told(app: Zong): Told {
        if (!app.models.ready) return Told("Downloading the models", null, (app.models.got * 100).toInt())
        val take = app.takes.all.find { it.state == State.Filing && it.macId == null }
        app.originals.coming.find { it.stage == Stage.Getting || it.stage == Stage.Listening }?.takeIf { take == null }?.let {
            return Told(it.title, if (it.stage == Stage.Getting) "Downloading the original" else "Listening to the original", (app.originals.progress(it) * 100).toInt())
        }
        val waiting = app.takes.all.count { it.state == State.Kept }
        return Told(take?.song?.let { "Rating $it" } ?: "Sorting your take", if (waiting > 0) "$waiting more waiting" else null,
            take?.let(app.takes::progress)?.let { (it * 100).toInt() })
    }

    private fun notification(told: Told): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "sorting").setSmallIcon(R.drawable.recording).setContentTitle(told.title).setContentText(told.text)
            .setSubText(told.percent?.let { "$it%" }).setProgress(100, told.percent ?: 0, told.percent == null)
            .setOnlyAlertOnce(true).setOngoing(true).setContentIntent(open).build()
    }

    /** Android gives it 6 hours a day. */
    override fun onTimeout(id: Int, type: Int) { (application as Zong).sorter.stop(); stopSelf() }

    override fun onDestroy() { scope.cancel(); if (awake.isHeld) awake.release() }

    private companion object {
        const val LONGEST = 6 * 3600_000L
        const val NOTIFICATION = 2
    }
}
