package local.orbit

import androidx.compose.foundation.background
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Apps
import androidx.compose.material.icons.rounded.Coffee
import androidx.compose.material.icons.rounded.Dashboard
import androidx.compose.material.icons.rounded.Mouse
import androidx.compose.material.icons.rounded.Notifications
import androidx.compose.material.icons.rounded.Share
import androidx.compose.material.icons.rounded.Speed
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

private data class Slide(val icon: ImageVector, val title: String, val text: String)

private val SLIDES = listOf(
    Slide(Icons.Rounded.Dashboard, "Your computer at a glance",
        "Home shows the computer with its wallpaper, battery and state. Lock it, put it to sleep, mute it or control what's playing."),
    Slide(Icons.Rounded.Notifications, "Your phone on the computer",
        "Notifications, texts, calls, photos and the clipboard show up in Orbit Link on the computer. Reply from the keyboard."),
    Slide(Icons.Rounded.Mouse, "A touchpad and keyboard",
        "Touchpad turns this phone into the computer's mouse and keyboard, from across the room."),
    Slide(Icons.Rounded.Speed, "What the computer is doing",
        "The icons under the computer on Home change the panel: battery, system, music, controls, notes. Tap System for the full monitor."),
    Slide(Icons.Rounded.Apps, "Its apps and your own buttons",
        "Open the computer's apps from here. In Commands, make buttons for anything: a command, a website, an app."),
    Slide(Icons.Rounded.Coffee, "Caffeine Mode",
        "In Home's drawer of shortcuts: keep the computer awake with the lid closed. Hold it to use this phone's hotspot too."),
    Slide(Icons.Rounded.Share, "Send anything",
        "Share → Orbit Link sends files and links to the computer. Notes on Home can be edited on both sides."),
)

/** A swipeable look at what the app does: once after pairing, and from Settings → Feature tour. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TourSheet(close: () -> Unit) {
    val pager = rememberPagerState { SLIDES.size }
    val scope = rememberCoroutineScope()
    val haptic = rememberHaptic()
    ModalBottomSheet(onDismissRequest = close, containerColor = Orbit.Surface,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 24.dp).padding(bottom = 28.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text("What Orbit Link can do", style = MaterialTheme.typography.titleMedium, color = Orbit.Dim)
            HorizontalPager(pager, Modifier.fillMaxWidth().height(260.dp)) { i ->
                val s = SLIDES[i]
                Column(Modifier.fillMaxWidth().padding(top = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    BadgeIcon(s.icon, tint = Orbit.Indigo, size = 64.dp)
                    Spacer(Modifier.height(18.dp))
                    Text(s.title, style = MaterialTheme.typography.titleLarge, textAlign = TextAlign.Center)
                    Spacer(Modifier.height(8.dp))
                    Text(s.text, color = Orbit.Dim, textAlign = TextAlign.Center)
                }
            }
            Row(Modifier.padding(vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                repeat(SLIDES.size) { i ->
                    Box(Modifier.size(if (i == pager.currentPage) 8.dp else 6.dp).clip(CircleShape)
                        .background(if (i == pager.currentPage) Orbit.Indigo else Orbit.Line))
                }
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = close) { Text("Skip", color = Orbit.Dim) }
                Spacer(Modifier.weight(1f))
                val last = pager.currentPage == SLIDES.size - 1
                Button(onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.SegmentTick)
                    if (last) close() else scope.launch { pager.animateScrollToPage(pager.currentPage + 1) }
                }, colors = ButtonDefaults.buttonColors(containerColor = Orbit.Indigo)) { Text(if (last) "Done" else "Next") }
            }
        }
    }
}
