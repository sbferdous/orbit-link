package local.orbit

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import org.json.JSONObject
import androidx.compose.ui.hapticfeedback.HapticFeedbackType

/** Bytes -> "9.1 GB" / "612 MB". */
fun human(b: Long): String = when {
    b >= 1_000_000_000 -> "%.1f GB".format(b / 1e9)
    b >= 1_000_000 -> "${b / 1_000_000} MB"
    b >= 1_000 -> "${b / 1_000} KB"
    else -> "$b B"
}

/** What btop shows, from the laptop: asked every 2 s, only while this tab is open. */
@Composable
fun MonitorScreen() {
    var sample by remember { mutableStateOf<JSONObject?>(null) }
    val hist = remember { mutableStateListOf<Float>() }
    val memHist = remember { mutableStateListOf<Float>() }
    var paused by remember { mutableStateOf(false) }
    var byMem by remember { mutableStateOf(false) }
    var picked by remember { mutableStateOf(-1) }
    val haptic = rememberHaptic()
    LaunchedEffect(paused) {
        while (!paused) {
            OrbitLink.request(JSONObject().put("t", "top")) { r ->
                if (r.has("cores")) {
                    sample = r
                    hist.add(r.optDouble("cpu").toFloat())
                    while (hist.size > 60) hist.removeAt(0)
                    r.optJSONObject("mem")?.let { m -> memHist.add(100f * m.optLong("used") / maxOf(1L, m.optLong("total"))) }
                    while (memHist.size > 60) memHist.removeAt(0)
                }
            }
            delay(2000)
        }
    }
    val s = sample
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 4.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Monitor", style = MaterialTheme.typography.titleLarge)
                if (s != null) {
                    val up = s.optLong("uptime")
                    Text(listOf(s.optString("host"), "up ${up / 3600}h ${up % 3600 / 60}m", "${s.optInt("tasks")} tasks").filter { it.isNotEmpty() }.joinToString(" · "),
                        color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                }
            }
            IconButton(onClick = { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); paused = !paused }) {
                Icon(if (paused) Icons.Rounded.PlayArrow else Icons.Rounded.Pause, if (paused) "Resume" else "Pause", tint = Orbit.Dim)
            }
        }
        if (s == null) { Text("Asking the computer…", color = Orbit.Dim); return@Column }

        Card(Modifier.fillMaxWidth()) {
            Column {
                val t = s.optJSONObject("temp")
                val load = s.optJSONArray("load")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("CPU", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f))
                    Text(listOfNotNull(t?.optInt("cpu")?.takeIf { it > 0 }?.let { "$it °C" },
                        load?.let { "load ${it.optString(0)} ${it.optString(1)} ${it.optString(2)}" }).joinToString(" · "),
                        fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim)
                }
                Text("${s.optDouble("cpu").toInt()}%", fontFamily = Orbit.Mono, fontSize = 24.sp, fontWeight = FontWeight.W500)
                Graph(hist, Orbit.Indigo)
                val cores = s.optJSONArray("cores")
                if (cores != null) Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    (0 until cores.length()).chunked(4).forEach { row ->
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            row.forEach { i ->
                                Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically) {
                                    Text("$i", fontFamily = Orbit.Mono, fontSize = 9.sp, color = Orbit.Dim, modifier = Modifier.width(12.dp))
                                    Bar(cores.optInt(i) / 100f, Orbit.Indigo)
                                }
                            }
                            repeat(4 - row.size) { Spacer(Modifier.weight(1f)) }
                        }
                    }
                }
            }
        }
        val mem = s.optJSONObject("mem") ?: JSONObject()
        Card(Modifier.fillMaxWidth()) {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Memory", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f))
                    Text("swap ${human(mem.optLong("swap_used"))} / ${human(mem.optLong("swap_total"))}",
                        fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim)
                }
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(human(mem.optLong("used")), fontFamily = Orbit.Mono, fontSize = 24.sp, fontWeight = FontWeight.W500)
                    Text(" of ${human(mem.optLong("total"))}", color = Orbit.Dim, style = MaterialTheme.typography.labelSmall,
                        modifier = Modifier.padding(bottom = 4.dp))
                }
                Graph(memHist, Orbit.Text)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val net = s.optJSONObject("net") ?: JSONObject()
            val disk = s.optJSONObject("disk") ?: JSONObject()
            Card(Modifier.weight(1f)) {
                Column {
                    Text("Network", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                    Text("↓ ${human(net.optLong("rx"))}/s", fontFamily = Orbit.Mono, fontSize = 14.sp)
                    Text("↑ ${human(net.optLong("tx"))}/s", fontFamily = Orbit.Mono, fontSize = 14.sp, color = Orbit.Dim)
                    Text("Disk", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 8.dp))
                    Text("R ${human(disk.optLong("read"))}/s · W ${human(disk.optLong("write"))}/s", fontFamily = Orbit.Mono,
                        fontSize = 11.sp, color = Orbit.Dim)
                }
            }
        }
        s.optJSONArray("disks")?.let { ds ->
            val seen = HashSet<Long>()
            for (i in 0 until ds.length()) {
                val d = ds.getJSONObject(i)
                if (!seen.add(d.optLong("total") * 31 + d.optLong("used"))) continue // one filesystem, many mounts
                Card(Modifier.fillMaxWidth()) {
                    Column {
                        Row {
                            Text("Disk ${d.optString("mount")}", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                            Text("${human(d.optLong("used"))} / ${human(d.optLong("total"))}", fontFamily = Orbit.Mono,
                                fontSize = 11.sp, color = Orbit.Dim)
                        }
                        Spacer(Modifier.height(6.dp))
                        Bar(d.optLong("used").toFloat() / maxOf(1L, d.optLong("total")), Orbit.Text)
                    }
                }
            }
        }
        Card(Modifier.fillMaxWidth()) {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Processes", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f))
                    listOf(false to "CPU", true to "Memory").forEach { (m, label) ->
                        Text(label, fontSize = 11.sp, fontWeight = FontWeight.W600,
                            color = if (byMem == m) Orbit.Navy else Orbit.Dim,
                            modifier = Modifier.padding(start = 6.dp).clip(RoundedCornerShape(6.dp))
                                .background(if (byMem == m) Orbit.Text else Orbit.SurfaceHigh)
                                .clickable { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); byMem = m }.padding(horizontal = 8.dp, vertical = 3.dp))
                    }
                }
                val procs = s.optJSONArray("procs")
                val list = (0 until (procs?.length() ?: 0)).map { procs!!.getJSONObject(it) }
                    .sortedByDescending { if (byMem) it.optLong("mem").toDouble() else it.optDouble("cpu") }.take(25)
                list.forEach { p ->
                    val pid = p.optInt("pid")
                    if (pid == picked) {
                        Row(Modifier.fillMaxWidth().padding(vertical = 4.dp).clip(RoundedCornerShape(8.dp))
                            .background(Orbit.Indigo.copy(alpha = .12f)).padding(horizontal = 8.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically) {
                            Text("${p.optString("name")} · $pid", fontFamily = Orbit.Mono, fontSize = 11.sp, maxLines = 1,
                                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                            if (p.optBoolean("own")) {
                                Chip("End", false) { kill(pid, false); picked = -1 }
                                Chip("Force quit", true) { kill(pid, true); picked = -1 }
                            } else Text("not yours", color = Orbit.Dim, fontSize = 11.sp)
                        }
                    } else Row(
                        Modifier.fillMaxWidth().clickable { haptic.performHapticFeedback(HapticFeedbackType.ContextClick); picked = pid }.padding(vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(p.optString("name"), fontFamily = Orbit.Mono, fontSize = 11.sp, maxLines = 1,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                        Text("%.1f".format(p.optDouble("cpu")), fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim,
                            modifier = Modifier.width(44.dp))
                        Text(human(p.optLong("mem")), fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim,
                            modifier = Modifier.width(60.dp))
                    }
                }
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

private fun kill(pid: Int, force: Boolean) =
    OrbitLink.act(JSONObject().put("t", "kill").put("pid", pid).put("force", force), if (force) "Force quit" else "Asked it to quit")

@Composable
private fun Chip(label: String, primary: Boolean, onClick: () -> Unit) {
    val haptic = rememberHaptic()
    Text(label, fontSize = 11.sp, fontWeight = FontWeight.W600, color = if (primary) Orbit.OnAccent else Orbit.Text,
    modifier = Modifier.padding(start = 6.dp).clip(RoundedCornerShape(6.dp))
        .background(if (primary) Orbit.Indigo else Orbit.SurfaceHigh)
        .clickable { haptic.performHapticFeedback(HapticFeedbackType.Confirm); onClick() }
        .padding(horizontal = 9.dp, vertical = 4.dp))
}

/** A percentage over the last two minutes, as a filled line. */
@Composable
private fun Graph(values: List<Float>, acc: androidx.compose.ui.graphics.Color) {
    Canvas(Modifier.fillMaxWidth().height(64.dp).padding(top = 6.dp)) {
        if (values.size < 2) return@Canvas
        val step = size.width / 59f
        val x0 = size.width - step * (values.size - 1)
        fun y(v: Float) = size.height * (1f - (v / 100f).coerceIn(0f, 1f))
        val line = Path().apply {
            values.forEachIndexed { i, v -> if (i == 0) moveTo(x0, y(v)) else lineTo(x0 + i * step, y(v)) }
        }
        val fill = Path().apply {
            addPath(line)
            lineTo(size.width, size.height)
            lineTo(x0, size.height)
            close()
        }
        drawPath(fill, Brush.verticalGradient(listOf(acc.copy(alpha = .4f), acc.copy(alpha = 0f))))
        drawPath(line, acc, style = Stroke(width = 1.6.dp.toPx()))
    }
}
