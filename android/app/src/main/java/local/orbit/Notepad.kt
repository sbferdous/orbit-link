package local.orbit

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.StickyNote2
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Checklist
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Image
import androidx.compose.material.icons.rounded.NotificationsActive
import androidx.compose.material.icons.rounded.PushPin
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.json.JSONArray
import org.json.JSONObject
import java.util.Calendar

/*
 * The notes shared with the computer, on the phone: titles, text, checklists with a reminder, and pictures
 * added on the computer. The computer keeps them (desktop/orbitd.py clean_note), so changes need it connected.
 */

private fun save(n: JSONObject) = OrbitLink.send(JSONObject().put("t", "note_save").put("note", n))

/** A note's name in a list: its title, else its first line, else its first checklist item. */
internal fun noteTitle(n: JSONObject) = n.optString("title").ifBlank { n.optString("text").lineSequence().firstOrNull().orEmpty() }
    .ifBlank { n.optJSONArray("items")?.optJSONObject(0)?.optString("text").orEmpty() }.ifBlank { "Note" }

private fun JSONArray?.items() = (0 until (this?.length() ?: 0)).mapNotNull { this!!.optJSONObject(it) }

@Composable
fun Notepad(start: String? = null) {
    val notes by OrbitLink.notes.collectAsState()
    val state by OrbitLink.state.collectAsState()
    var open by remember { mutableStateOf(start) }  // the open note's id (a new one gets its id here)
    val online = state == LinkState.Online
    open?.let { id ->
        NoteEditor(notes.firstOrNull { it.optString("id") == id } ?: JSONObject().put("id", id), online) { open = null }
        return
    }
    val sorted = notes.sortedWith(compareByDescending<JSONObject> { it.optBoolean("pinned") }.thenByDescending { it.optLong("time") })
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.AutoMirrored.Rounded.StickyNote2, null, tint = Orbit.Violet, modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("Notes", style = MaterialTheme.typography.titleMedium)
                Text(if (online) "Shared with your computer" else "Connect to your computer to change notes",
                    color = Orbit.Dim, style = MaterialTheme.typography.labelSmall)
            }
            IconButton(onClick = { open = java.util.UUID.randomUUID().toString().replace("-", "").take(12) }, enabled = online) {
                Icon(Icons.Rounded.Add, "New note")
            }
        }
        if (sorted.isEmpty()) Text("No notes yet. Notes, lists and reminders you write here also show on your computer.",
            color = Orbit.Dim, modifier = Modifier.padding(vertical = 16.dp))
        Column(Modifier.heightIn(max = 520.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            sorted.take(100).forEach { n -> NoteRow(n) { open = n.optString("id") } }
        }
    }
}

@Composable
private fun NoteRow(n: JSONObject, onOpen: () -> Unit) {
    val items = n.optJSONArray("items").items()
    val body = n.optString("text").let { if (n.optString("title").isBlank()) it.substringAfter('\n', "") else it }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Orbit.SurfaceHigh)
        .clickable(onClickLabel = "Open note", onClick = onOpen).padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (n.optBoolean("pinned")) Icon(Icons.Rounded.PushPin, "Pinned", tint = Orbit.Violet, modifier = Modifier.size(14.dp).padding(end = 2.dp))
            Text(noteTitle(n), fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                textDecoration = if (n.optBoolean("done")) TextDecoration.LineThrough else null,
                color = if (n.optBoolean("done")) Orbit.Dim else Orbit.Text)
        }
        if (body.isNotBlank()) Text(body.trim(), color = Orbit.Dim, maxLines = 2, overflow = TextOverflow.Ellipsis,
            style = MaterialTheme.typography.bodySmall)
        val chips = listOfNotNull(
            items.takeIf { it.isNotEmpty() }?.let { Icons.Rounded.Checklist to "${it.count { i -> i.optBoolean("done") }}/${it.size}" },
            n.optLong("remind").takeIf { it > 0 && !n.optBoolean("reminded") }?.let { Icons.Rounded.NotificationsActive to whenText(it * 1000) },
            n.optJSONArray("images")?.length()?.takeIf { it > 0 }?.let { Icons.Rounded.Image to "$it" },
        )
        if (chips.isNotEmpty()) Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            chips.forEach { (icon, label) ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(icon, null, tint = Orbit.Dim, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(label, color = Orbit.Dim, style = MaterialTheme.typography.labelSmall, fontFamily = Orbit.Mono)
                }
            }
        }
    }
}

/** "Today 18:30", "Tomorrow 9:00" or "Mon 24 Dec 9:00". */
internal fun whenText(ms: Long, now: Long = System.currentTimeMillis()): String {
    val c = Calendar.getInstance().apply { timeInMillis = ms }
    val today = Calendar.getInstance().apply { timeInMillis = now }
    val days = ((startOfDay(c) - startOfDay(today)) / 86_400_000.0).let { Math.round(it).toInt() }
    val time = "%d:%02d".format(c.get(Calendar.HOUR_OF_DAY), c.get(Calendar.MINUTE))
    return when (days) {
        0 -> "Today $time"
        1 -> "Tomorrow $time"
        else -> "%ta %<te %<tb $time".format(c)
    }
}

private fun startOfDay(c: Calendar) = (c.clone() as Calendar).apply {
    set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
}.timeInMillis

@Composable
private fun NoteEditor(start: JSONObject, online: Boolean, close: () -> Unit) {
    val ctx = LocalContext.current
    val haptic = rememberHaptic()
    // the note as edited here; a save goes out 0.7 s after the last change, and once more on the way out
    var title by remember { mutableStateOf(start.optString("title")) }
    var text by remember { mutableStateOf(start.optString("text")) }
    val items = remember { mutableStateListOf<Pair<String, Boolean>>().apply {
        addAll(start.optJSONArray("items").items().map { it.optString("text") to it.optBoolean("done") }) } }
    var remind by remember { mutableStateOf(start.optLong("remind").takeIf { !start.optBoolean("reminded") } ?: 0L) }
    var pinned by remember { mutableStateOf(start.optBoolean("pinned")) }
    var newItem by remember { mutableStateOf("") }
    var changed by remember { mutableStateOf(0) }
    fun current() = JSONObject(start.toString()).put("title", title.trim()).put("text", text)
        .put("items", JSONArray(items.map { JSONObject().put("text", it.first).put("done", it.second) }))
        .put("remind", remind).put("pinned", pinned)  // the computer clears "reminded" when the time changes
    fun edited() { changed++ }
    LaunchedEffect(changed) {
        if (changed == 0) return@LaunchedEffect
        delay(700)
        if (online) save(current())
        changed = 0
    }
    // however it is left (Back, the sheet swiped down, the phone turned), what was typed last is saved
    val canSave by rememberUpdatedState(online)
    DisposableEffect(Unit) { onDispose { if (changed > 0 && canSave) save(current()) } }
    androidx.activity.compose.BackHandler(onBack = close)
    Column(Modifier.verticalScroll(rememberScrollState())) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = close) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back to the notes") }
            Spacer(Modifier.weight(1f))
            IconButton(onClick = { pinned = !pinned; edited() }, enabled = online) {
                Icon(Icons.Rounded.PushPin, if (pinned) "Unpin" else "Pin to the top", tint = if (pinned) Orbit.Violet else Orbit.Dim)
            }
            IconButton(onClick = {
                val c = Calendar.getInstance().apply { if (remind > 0) timeInMillis = remind * 1000 else add(Calendar.HOUR_OF_DAY, 1) }
                android.app.DatePickerDialog(ctx, { _, y, m, d ->
                    android.app.TimePickerDialog(ctx, { _, h, min ->
                        c.set(y, m, d, h, min, 0)
                        remind = c.timeInMillis / 1000
                        edited()
                    }, c.get(Calendar.HOUR_OF_DAY), c.get(Calendar.MINUTE), android.text.format.DateFormat.is24HourFormat(ctx)).show()
                }, c.get(Calendar.YEAR), c.get(Calendar.MONTH), c.get(Calendar.DAY_OF_MONTH)).show()
            }, enabled = online) { Icon(Icons.Rounded.NotificationsActive, "Remind me", tint = if (remind > 0) Orbit.Violet else Orbit.Dim) }
            val id = start.optString("id")
            if (start.has("time")) IconButton(onClick = {  // only a note the computer has kept can be deleted
                changed = 0  // or leaving would bring it back
                OrbitLink.send(JSONObject().put("t", "note_delete").put("id", id))
                close()
            }, enabled = online) { Icon(Icons.Rounded.Delete, "Delete note", tint = Orbit.Dim) }
        }
        if (remind > 0) Row(Modifier.padding(start = 12.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Reminder · ${whenText(remind * 1000)}", color = Orbit.Violet, style = MaterialTheme.typography.labelMedium)
            TextButton(onClick = { remind = 0; edited() }, enabled = online) { Text("Remove", color = Orbit.Dim) }
        }
        OutlinedTextField(title, { title = it; edited() }, Modifier.fillMaxWidth(), enabled = online,
            placeholder = { Text("Title") }, singleLine = true, shape = RoundedCornerShape(12.dp),
            textStyle = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(text, { text = it; edited() }, Modifier.fillMaxWidth().heightIn(min = 120.dp), enabled = online,
            placeholder = { Text("Write something…") }, shape = RoundedCornerShape(12.dp))
        Spacer(Modifier.height(8.dp))
        items.toList().forEachIndexed { i, (t, done) ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(done, {
                    haptic.performHapticFeedback(if (it) HapticFeedbackType.ToggleOn else HapticFeedbackType.ToggleOff)
                    items[i] = t to it
                    edited()
                }, enabled = online, colors = CheckboxDefaults.colors(checkedColor = Orbit.Indigo, checkmarkColor = Orbit.OnAccent))
                Text(t, Modifier.weight(1f), color = if (done) Orbit.Dim else Orbit.Text,
                    textDecoration = if (done) TextDecoration.LineThrough else null)
                IconButton(onClick = { items.removeAt(i); edited() }, enabled = online) {
                    Icon(Icons.Rounded.Close, "Remove $t", tint = Orbit.Dim, modifier = Modifier.size(18.dp))
                }
            }
        }
        OutlinedTextField(newItem, { newItem = it }, Modifier.fillMaxWidth(), enabled = online,
            placeholder = { Text("Add to the list…") }, singleLine = true, shape = RoundedCornerShape(12.dp),
            leadingIcon = { Icon(Icons.Rounded.Checklist, null) },
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = {
                if (newItem.isNotBlank()) { items.add(newItem.trim().take(500) to false); newItem = ""; edited() }
            }))
        val images = start.optJSONArray("images")?.let { a -> (0 until a.length()).map { a.optString(it) } }.orEmpty()
        if (images.isNotEmpty()) Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            images.take(6).forEach { NoteImage(it) }
        }
    }
}

/** A picture added to a note on the computer, fetched once per screen. */
@Composable
private fun NoteImage(sha: String) {
    var bmp by remember(sha) { mutableStateOf<android.graphics.Bitmap?>(null) }
    LaunchedEffect(sha) {
        OrbitLink.request(JSONObject().put("t", "note_image").put("sha", sha)) { r ->
            val d = r.optString("jpeg")
            if (d.isNotEmpty()) bmp = android.util.Base64.decode(d, android.util.Base64.DEFAULT)
                .let { android.graphics.BitmapFactory.decodeByteArray(it, 0, it.size) }
        }
    }
    val b = bmp
    if (b != null) Image(b.asImageBitmap(), "Picture in this note", Modifier.size(72.dp).clip(RoundedCornerShape(10.dp)),
        contentScale = ContentScale.Crop)
}
