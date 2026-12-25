package io.github.lafarguem.zong.ui

import android.Manifest
import androidx.camera.compose.CameraXViewfinder
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.SurfaceRequest
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.lifecycle.awaitInstance
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.NotFoundException
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import io.github.lafarguem.zong.Zong
import kotlinx.coroutines.awaitCancellation
import java.util.concurrent.Executors

/** Looks for the code the Mac shows, to pair with it. */
@Composable fun ScanPage(app: Zong, onDone: () -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var seen by remember { mutableStateOf<SurfaceRequest?>(null) }
    var other by remember { mutableStateOf(false) }  // it's some other code
    LaunchedEffect(Unit) {
        if (context.checkSelfPermission(Manifest.permission.CAMERA) != android.content.pm.PackageManager.PERMISSION_GRANTED) return@LaunchedEffect onDone()
        val camera = ProcessCameraProvider.awaitInstance(context)
        val reading = Executors.newSingleThreadExecutor()
        val preview = Preview.Builder().build().apply { setSurfaceProvider { seen = it } }
        val codes = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
        var found = false
        codes.setAnalyzer(reading) { image ->
            val code = image.use(::read)
            if (code != null) context.mainExecutor.execute {
                if (!found && app.sync.pair(code)) { found = true; onDone() } else if (!found) other = true
            }
        }
        try { camera.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, preview, codes); awaitCancellation() } finally { camera.unbindAll(); reading.shutdown() }
    }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        seen?.let { CameraXViewfinder(it, Modifier.fillMaxSize()) }
        Canvas(Modifier.align(Alignment.Center).size(260.dp)) {
            val (long, thick) = 40.dp.toPx() to 5.dp.toPx()
            for (x in listOf(0f, size.width)) for (y in listOf(0f, size.height)) {
                drawLine(Color.White, Offset(x, y), Offset(if (x == 0f) long else x - long, y), thick, StrokeCap.Square)
                drawLine(Color.White, Offset(x, y), Offset(x, if (y == 0f) long else y - long), thick, StrokeCap.Square)
            }
        }
        Column(Modifier.align(Alignment.BottomStart).padding(horizontal = EDGE, vertical = 12.dp)) {
            Text(if (other) "That's another code" else "Scan the code on your Mac", Type.title, Color.White)
            Text("In Zong, open Phone.", Type.body, Color(0xFFD8D3C9))
            Link("Cancel", Modifier.padding(top = 12.dp), Color.White, onClick = onDone)
        }
    }
}

private val reader = MultiFormatReader().apply { setHints(mapOf(DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE), DecodeHintType.TRY_HARDER to true)) }

private fun read(image: ImageProxy): String? {
    val plane = image.planes[0]
    val bytes = ByteArray(plane.buffer.remaining()).also(plane.buffer::get)
    val seen = PlanarYUVLuminanceSource(bytes, plane.rowStride, image.height, 0, 0, image.width, image.height, false)
    return try { reader.decodeWithState(BinaryBitmap(HybridBinarizer(seen))).text } catch (_: NotFoundException) { null } finally { reader.reset() }
}
