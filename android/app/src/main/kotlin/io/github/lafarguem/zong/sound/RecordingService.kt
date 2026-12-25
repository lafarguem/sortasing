package io.github.lafarguem.zong.sound

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.os.IBinder
import android.os.PowerManager
import io.github.lafarguem.zong.MainActivity
import io.github.lafarguem.zong.R
import io.github.lafarguem.zong.Zong

/** Keeps the app going while a take is recorded, with the phone locked or in another app, and says so in a notification that
 * can stop it. */
class RecordingService : Service() {
    private val awake by lazy { getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "zong:recording") }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, id: Int): Int {
        val app = application as Zong
        val recording = app.recorder.now
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel("recording", "Recording", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, javaClass).setAction(STOP), PendingIntent.FLAG_IMMUTABLE)
        startForeground(1, Notification.Builder(this, "recording").setSmallIcon(R.drawable.recording)
            .setContentTitle(recording?.take?.song ?: "Recording").setColor(getColor(R.color.hot)).setColorized(true)
            .setWhen(recording?.take?.started ?: System.currentTimeMillis()).setUsesChronometer(true).setShowWhen(true).setOngoing(true)
            .setCategory(Notification.CATEGORY_STOPWATCH).setVisibility(Notification.VISIBILITY_PUBLIC)
            .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE).setContentIntent(open)
            .addAction(Notification.Action.Builder(Icon.createWithResource(this, R.drawable.recording), "Stop", stop).build())
            .build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        if (intent?.action == STOP) app.singing.finish()
        if (app.recorder.now == null) stopSelf() else if (!awake.isHeld) awake.acquire(6 * 3600_000L)
        return START_NOT_STICKY
    }

    override fun onDestroy() { if (awake.isHeld) awake.release() }

    private companion object { const val STOP = "stop" }
}
