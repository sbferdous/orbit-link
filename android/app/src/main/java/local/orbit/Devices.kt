package local.orbit

import android.graphics.Bitmap
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Laptop
import androidx.compose.material.icons.rounded.QrCodeScanner
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.google.zxing.BarcodeFormat
import com.journeyapps.barcodescanner.BarcodeEncoder
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import kotlinx.coroutines.delay

/** Pairs with whatever code was scanned or pasted: another device's (orbit://join) or a computer's (orbit://pair). */
fun pairAny(text: String, done: (Boolean, String) -> Unit) {
    val t = text.trim()
    if (t.startsWith("orbit://join")) { Core.join(t, done); return }
    val info = PairInfo.parse(t) ?: return done(false, "That isn't an Orbit Link pairing code")
    OrbitLink.pair(info, done)
}

fun scanOptions(prompt: String): ScanOptions = ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE)
    .setBeepEnabled(false).setOrientationLocked(false).setPrompt(prompt)

/** This phone's pairing code, for any other phone, tablet or computer to scan; or scan theirs. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PairDeviceSheet(close: () -> Unit) = ModalBottomSheet(onDismissRequest = close, containerColor = Orbit.Surface) {
    var link by remember { mutableStateOf(Core.pairLink()) }
    var busy by remember { mutableStateOf(false) }
    val mine by Core.devices.collectAsState()
    val before = remember { mine.size }
    LaunchedEffect(Unit) {
        while (link == null) { delay(300); link = Core.pairLink() }  // the core is still starting
        while (true) { delay(240_000); link = Core.pairLink() }  // a code works for 5 minutes
    }
    LaunchedEffect(mine.size) { if (mine.size > before) close() }  // someone scanned it and was added
    val scanner = rememberLauncherForActivityResult(ScanContract()) { r ->
        r.contents?.let { busy = true; pairAny(it) { ok, msg -> busy = false; OrbitLink.toast.value = msg; if (ok) close() } }
    }
    val qr: Bitmap? = remember(link) { link?.let { runCatching { BarcodeEncoder().encodeBitmap(it, BarcodeFormat.QR_CODE, 720, 720) }.getOrNull() } }
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp).padding(bottom = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Text("Pair a device", style = MaterialTheme.typography.titleLarge)
        Text("On the other phone, tablet or computer open Orbit Link, choose Pair a device → Scan, and point it here.",
            color = Orbit.Dim, textAlign = TextAlign.Center)
        Box(Modifier.size(260.dp).clip(RoundedCornerShape(20.dp)).background(Color.White).padding(14.dp)
            .semantics { contentDescription = "Pairing code" }, contentAlignment = Alignment.Center) {
            if (qr != null) Image(qr.asImageBitmap(), null, Modifier.fillMaxSize())
            else Text("Getting ready…", color = Color.Black)
        }
        Text("Works once, for 5 minutes. You'll be asked before anyone is added.", color = Orbit.Dim,
            style = MaterialTheme.typography.labelMedium, textAlign = TextAlign.Center)
        OutlinedButton(onClick = { scanner.launch(scanOptions("Point at the code on the other device")) }, enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(16.dp)) {
            Icon(Icons.Rounded.QrCodeScanner, null)
            Spacer(Modifier.size(10.dp))
            Text(if (busy) "Pairing…" else "Scan its code instead")
        }
    }
}

/** "Add … ?" and "May … ?": the core waits for the owner's answer. */
@Composable
fun CoreQuestion() {
    val q by Core.question.collectAsState()
    val cur = q ?: return
    fun answer(a: Boolean) { cur.answer.complete(a); Core.question.compareAndSet(cur, null) }
    AlertDialog(
        onDismissRequest = {},  // a real answer only: not by tapping beside it
        title = { Text(cur.title) },
        text = { Text(cur.text) },
        confirmButton = { TextButton(onClick = { answer(true) }) { Text(cur.yes) } },
        dismissButton = { TextButton(onClick = { answer(false) }) { Text(cur.no) } },
        containerColor = Orbit.Surface,
    )
}

/** Home for a phone with no computer: its other devices, and pairing more. */
@Composable
fun PhonesHome() {
    var pairing by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    val scanner = rememberLauncherForActivityResult(ScanContract()) { r ->
        r.contents?.let { busy = true; pairAny(it) { _, msg -> busy = false; OrbitLink.toast.value = msg } }
    }
    LaunchedEffect(Unit) { Core.connectAll() }
    Column(Modifier.fillMaxSize().background(Orbit.Navy).statusBarsPadding().navigationBarsPadding()
        .verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Text("My devices", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(top = 8.dp, start = 4.dp))
        OtherPhones()
        Button(onClick = { pairing = true }, modifier = Modifier.fillMaxWidth().height(56.dp), shape = RoundedCornerShape(18.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Orbit.Indigo)) {
            Icon(Icons.Rounded.Add, null)
            Spacer(Modifier.size(10.dp))
            Text("Pair another device", style = MaterialTheme.typography.titleMedium)
        }
        Card(Modifier.fillMaxWidth()) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Have a computer?", style = MaterialTheme.typography.titleSmall)
                Text("Install Orbit Link on it, open Settings → Pair phone, then scan its code.", color = Orbit.Dim)
                OutlinedButton(onClick = { scanner.launch(scanOptions("Point at the code in Orbit Link on the computer")) },
                    enabled = !busy, shape = RoundedCornerShape(16.dp)) {
                    Icon(Icons.Rounded.Laptop, null)
                    Spacer(Modifier.size(8.dp))
                    Text(if (busy) "Pairing…" else "Scan a computer's code")
                }
            }
        }
        Spacer(Modifier.height(8.dp))
    }
    if (pairing) PairDeviceSheet { pairing = false }
}
