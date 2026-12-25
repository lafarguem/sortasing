package io.github.lafarguem.zong

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.LaunchedEffect
import io.github.lafarguem.zong.ui.May
import io.github.lafarguem.zong.ui.Shell
import io.github.lafarguem.zong.ui.Theme

class MainActivity : ComponentActivity(), May {
    private val app get() = application as Zong
    private var then: (() -> Unit)? = null
    private val asking = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { given ->
        val go = then.also { then = null }
        if (given.filterKeys { it != Manifest.permission.POST_NOTIFICATIONS }.values.all { it }) go?.invoke()
    }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val clear = SystemBarStyle.auto(0, 0)
        enableEdgeToEdge(clear, clear)
        window.isNavigationBarContrastEnforced = false
        setContent {
            LaunchedEffect(app.singing.playing) {  // the screen stays on while you sing
                if (app.singing.playing) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
            Theme { Shell(app, this) }
        }
    }

    override fun onStart() {
        super.onStart()
        app.sync.start()
    }

    override fun onStop() {
        super.onStop()
        app.sync.stop()
        if (!app.singing.recording) {
            app.singing.pause()
            app.tracker.unload()
        }
    }

    override fun can(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    override fun listening(then: () -> Unit) = having(listOf(Manifest.permission.RECORD_AUDIO), then)
    override fun recording(then: () -> Unit) = having(listOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS), then)
    override fun seeing(then: () -> Unit) = having(listOf(Manifest.permission.CAMERA), then)

    private fun having(permissions: List<String>, then: () -> Unit) {
        val missing = permissions.filterNot(::can)
        // Without the notifications, a take is recorded all the same: they're only asked for along with the microphone.
        if (missing.isEmpty() || missing == listOf(Manifest.permission.POST_NOTIFICATIONS)) return then()
        this.then = then
        asking.launch(missing.toTypedArray())
    }
}
