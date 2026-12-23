package local.orbit

import android.app.AlarmManager
import android.content.pm.ActivityInfo
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Alarm
import androidx.compose.material.icons.rounded.Laptop
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.ScreenShare
import androidx.compose.material.icons.rounded.Timer
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** The laptop's own commands that fit on the deck: the ones that ask first (sleep, restart, shut down) stay off it,
 *  so a knock on the desk can't switch the laptop off. */
fun deckCommands(cmds: List<JSONObject>, max: Int = 7) = cmds.filter { !it.optBoolean("confirm") }.take(max)

/** Desk mode: the phone on its stand next to the laptop. Swipe between a glance screen (clock, laptop, music,
 *  timer) and a deck of big buttons for the laptop. Opened from the coffee cup, or by turning a charging phone sideways. */
class DeskActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Orbit.load(this)
        zoomInAndOut()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        setContent { OrbitTheme { DeskScreen() } }
    }
}

@Composable
private fun DeskScreen() {
    val pager = rememberPagerState { 2 }
    Box(Modifier.fillMaxSize().background(Orbit.Navy)) {
        HorizontalPager(pager, Modifier.fillMaxSize()) { page -> if (page == 0) Glance() else Deck() }
        Row(Modifier.align(Alignment.BottomCenter).padding(bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            repeat(2) { i ->
                Box(Modifier.height(5.dp).width(if (pager.currentPage == i) 14.dp else 5.dp).clip(CircleShape)
                    .background(if (pager.currentPage == i) Orbit.Text else Orbit.Line))
            }
        }
    }
}

@Composable
private fun Mini(modifier: Modifier = Modifier, content: @Composable () -> Unit) =
    Box(modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Orbit.Surface)
        .border(1.dp, Orbit.Line, RoundedCornerShape(16.dp)).padding(horizontal = 14.dp, vertical = 11.dp)) { content() }

@Composable
private fun Label(icon: ImageVector, text: String, end: String = "") = Row(verticalAlignment = Alignment.CenterVertically) {
    Icon(icon, null, tint = Orbit.Dim, modifier = Modifier.size(15.dp))
    Spacer(Modifier.width(6.dp))
    Text(text, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f), maxLines = 1)
    if (end.isNotEmpty()) Text(end, color = Orbit.Dim, fontFamily = Orbit.Mono, style = MaterialTheme.typography.labelMedium)
}

@Composable
private fun Glance() {
    val ctx = LocalContext.current
    val stats by OrbitLink.stats.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { now = System.currentTimeMillis(); delay(1000 - now % 1000) } }
    val time = SimpleDateFormat(if (android.text.format.DateFormat.is24HourFormat(ctx)) "HH:mm" else "h:mm", Locale.getDefault())
    Row(Modifier.fillMaxSize().padding(start = 40.dp, end = 20.dp, top = 18.dp, bottom = 22.dp),
        horizontalArrangement = Arrangement.spacedBy(16.dp)) {
        Column(Modifier.weight(1.15f).fillMaxHeight(), verticalArrangement = Arrangement.SpaceBetween) {
            Text(SimpleDateFormat("EEEE, d MMMM", Locale.getDefault()).format(Date(now)), color = Orbit.Dim,
                style = MaterialTheme.typography.titleSmall)
            val (h, m) = time.format(Date(now)).split(":")
            val accent = Orbit.Indigo
            Text(androidx.compose.ui.text.buildAnnotatedString {
                append(h)
                withStyle(androidx.compose.ui.text.SpanStyle(color = accent)) { append(":") }
                append(m)
            }, fontFamily = Orbit.Mono, fontSize = 104.sp, fontWeight = FontWeight.Light, letterSpacing = (-6).sp, maxLines = 1)
            // any app's next alarm: Android tells it without asking for a permission
            val alarm = ctx.getSystemService(AlarmManager::class.java)?.nextAlarmClock?.triggerTime
            Mini {
                Column {
                    Label(Icons.Rounded.Alarm, "Next alarm")
                    Text(alarm?.let { SimpleDateFormat("EEE ", Locale.getDefault()).format(Date(it)) + time.format(Date(it)) } ?: "None set",
                        style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 3.dp))
                }
            }
        }
        Column(Modifier.weight(1f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterVertically)) {
            val st = stats
            val bat = st?.optJSONObject("battery")
            Mini {
                Column {
                    Label(Icons.Rounded.Laptop, st?.optString("model")?.ifEmpty { null } ?: "Laptop",
                        if (st == null) "offline" else "${bat?.optInt("pct")?.let { "$it% · " } ?: ""}CPU ${st.optInt("cpu")}%")
                    Spacer(Modifier.height(8.dp))
                    Bar((bat?.optInt("pct") ?: st?.optInt("cpu") ?: 0) / 100f, Orbit.Indigo)
                }
            }
            val media = st?.optJSONObject("media")
            if (media != null && media.optString("title").isNotEmpty()) Mini {
                val playing = media.optString("status") == "Playing"
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(media.optString("title"), style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(media.optString("artist"), color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, maxLines = 1,
                            overflow = TextOverflow.Ellipsis)
                    }
                    Box(Modifier.size(40.dp).clip(CircleShape).background(Orbit.Indigo)
                        .clickable(onClickLabel = "Play or pause") {
                            OrbitLink.send(JSONObject().put("t", "media").put("player", media.optString("player")).put("a", "PlayPause"))
                        }, contentAlignment = Alignment.Center) {
                        Icon(if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, null, tint = Orbit.OnAccent)
                    }
                }
            }
            Clock.runningTimer(ctx)?.let { (end, name) ->
                Mini {
                    val left = ((end - now) / 1000).coerceAtLeast(0)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.weight(1f)) { Label(Icons.Rounded.Timer, name.ifEmpty { "Timer" }) }
                        Text("%02d:%02d".format(left / 60, left % 60), fontFamily = Orbit.Mono, style = MaterialTheme.typography.titleLarge)
                    }
                }
            }
        }
    }
}

@Composable
private fun Deck() {
    val ctx = LocalContext.current
    val haptic = LocalHapticFeedback.current
    val stats by OrbitLink.stats.collectAsState()
    val cmds by OrbitLink.commands.collectAsState()
    val media = stats?.optJSONObject("media")
    val playing = media?.optString("status") == "Playing"
    data class Key(val icon: ImageVector, val label: String, val sub: String, val on: Boolean, val act: () -> Unit)
    val keys = listOf(Key(if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play / pause",
        media?.optString("title")?.ifEmpty { null } ?: "music on the laptop", playing) {
        OrbitLink.send(JSONObject().put("t", "media").put("player", media?.optString("player") ?: "").put("a", "PlayPause"))
    }) + deckCommands(cmds).map { c ->
        Key(commandIcon(c.optString("icon")), c.optString("name"), "on the laptop", false) {
            OrbitLink.act(JSONObject().put("t", "run").put("cmd", c.optString("id")), "${c.optString("name")}: done")
        }
    } + Key(Icons.Rounded.ScreenShare, "Screen", "see the laptop", false) {
        ctx.startActivity(android.content.Intent(ctx, ScreenActivity::class.java).putExtra("view", true))
    }
    val shown = keys.take(8)
    Column(Modifier.fillMaxSize().padding(start = 40.dp, end = 16.dp, top = 14.dp, bottom = 22.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        // always two rows of four, so a few keys keep their shape instead of stretching
        for (row in (shown + List(8 - shown.size) { null }).chunked(4)) Row(Modifier.weight(1f).fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for (k in row) {
                if (k == null) { Spacer(Modifier.weight(1f)); continue }
                val shape = RoundedCornerShape(18.dp)
                Column(Modifier.weight(1f).fillMaxHeight().clip(shape).background(if (k.on) Orbit.Indigo else Orbit.Surface)
                    .border(if (k.on) 0.dp else 1.dp, Orbit.Line, shape)
                    .clickable(onClickLabel = k.label) { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); k.act() }
                    .padding(12.dp), verticalArrangement = Arrangement.SpaceBetween) {
                    Icon(k.icon, null, tint = if (k.on) Orbit.OnAccent else Orbit.Text, modifier = Modifier.size(26.dp))
                    Column {
                        Text(k.label, color = if (k.on) Orbit.OnAccent else Orbit.Text, style = MaterialTheme.typography.titleSmall,
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(k.sub, color = if (k.on) Orbit.OnAccent.copy(alpha = .7f) else Orbit.Dim,
                            style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}
