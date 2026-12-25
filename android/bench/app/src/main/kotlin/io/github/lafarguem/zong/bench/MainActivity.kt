package io.github.lafarguem.zong.bench

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** Starts the timing, and shows what it has found so far. `--es run pitch,demucs,whisper` starts it from adb. */
class MainActivity : Activity() {
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var results: TextView

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        results = TextView(this).apply { textSize = 14f }
        val start = Button(this).apply { text = "Time the models"; setOnClickListener { time("pitch,demucs,whisper") } }
        val under = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 48)
            addView(start)
            addView(results)
        }
        setContentView(ScrollView(this).apply { fitsSystemWindows = true; addView(under, MATCH_PARENT, MATCH_PARENT) })
        if (state == null) intent.getStringExtra("run")?.let(::time)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra("run")?.let(::time)
    }

    private fun time(what: String) { startForegroundService(Intent(this, Timing::class.java).putExtra("run", what)) }

    private val show = object : Runnable {
        override fun run() {
            results.text = Timing.file(this@MainActivity).takeIf { it.exists() }?.readText() ?: ""
            handler.postDelayed(this, 1000)
        }
    }
    override fun onResume() { super.onResume(); handler.post(show) }
    override fun onPause() { super.onPause(); handler.removeCallbacks(show) }
}
