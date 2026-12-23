package local.orbit

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.InsertDriveFile
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.Audiotrack
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Image
import androidx.compose.material.icons.rounded.Movie
import androidx.compose.material.icons.rounded.PhotoLibrary
import androidx.compose.material.icons.rounded.RadioButtonUnchecked
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap

/** One file on its way, either direction. `done` is bytes so far; size < 0 = unknown. */
data class Transfer(
    val id: String, val name: String, val size: Long, val up: Boolean, val folder: String,
    val done: Long = 0, val state: Int = GOING, val uri: Uri? = null, val start: Long = System.currentTimeMillis(),
    val end: Long = 0,
) {
    companion object { const val GOING = 0; const val DONE = 1; const val FAILED = 2 }
}

/** Every transfer this session, newest first, for the Files tab. Progress is published at most ~8 times a second. */
object Transfers {
    val list = MutableStateFlow<List<Transfer>>(emptyList())
    val queued = MutableStateFlow(0)
    private val bytes = ConcurrentHashMap<String, Long>()
    @Volatile private var shown = 0L

    private fun edit(f: (List<Transfer>) -> List<Transfer>) = synchronized(this) { list.value = f(list.value) }

    fun begin(id: String, name: String, size: Long, up: Boolean, folder: String) =
        edit { listOf(Transfer(id, name, size, up, folder)) + it.take(499) }

    fun progress(id: String, done: Long) {
        bytes[id] = done
        val now = System.currentTimeMillis()
        if (now - shown < 120) return
        shown = now
        publish()
    }

    private fun publish() = edit { l -> l.map { t -> bytes[t.id]?.let { t.copy(done = it) } ?: t } }

    fun finish(id: String, ok: Boolean, uri: Uri? = null) {
        val got = bytes.remove(id)
        edit { l ->
            l.map { t ->
                if (t.id != id) t else t.copy(done = got ?: t.done, state = if (ok) Transfer.DONE else Transfer.FAILED,
                    uri = uri, end = System.currentTimeMillis())
            }
        }
    }

    fun clear() = edit { l -> l.filter { it.state == Transfer.GOING } }

    // ---- phone -> laptop: one at a time, in the order picked ----
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val jobs = Channel<suspend () -> Unit>(Channel.UNLIMITED).also { ch ->
        scope.launch { for (j in ch) { runCatching { j() }; queued.value -= 1 } }
    }

    private fun enqueue(job: suspend () -> Unit) { queued.value += 1; jobs.trySend(job) }

    fun send(uris: List<Uri>, to: String) = uris.forEach { u -> enqueue { PhoneSide.sendFile(u, to = to) } }
    fun sendToPhone(uris: List<Uri>, peer: String) = uris.forEach { u -> enqueue { PhoneSide.sendFile(u, peer = peer) } }

    /** A whole folder picked on the phone: every file inside, keeping the folder's shape on the laptop. */
    fun sendTree(ctx: Context, tree: Uri, to: String) = enqueue {
        val files = walk(ctx, tree)
        val root = files.firstOrNull()?.second?.substringBefore('/') ?: return@enqueue
        var sent = 0
        for ((uri, dir, nameSize) in files) if (PhoneSide.sendFile(uri, dir, to, nameSize)) sent++
        OrbitLink.send(JSONObject().put("t", "files_done").put("name", root).put("n", sent))
    }

    /** (document, its folder path from the picked folder down, name to size) for every file in a picked tree. */
    private fun walk(ctx: Context, tree: Uri): List<Triple<Uri, String, Pair<String, Long>>> {
        val out = ArrayList<Triple<Uri, String, Pair<String, Long>>>()
        val cols = arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE, DocumentsContract.Document.COLUMN_SIZE)
        val rootId = DocumentsContract.getTreeDocumentId(tree)
        val rootName = ctx.contentResolver.query(DocumentsContract.buildDocumentUriUsingTree(tree, rootId), cols, null, null, null)
            ?.use { if (it.moveToFirst()) it.getString(1) else null } ?: "Folder"
        fun dive(id: String, dir: String, depth: Int) {
            if (depth > 16 || out.size >= 10_000) return
            ctx.contentResolver.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, id), cols, null, null, null)?.use { c ->
                while (c.moveToNext()) {
                    val name = c.getString(1) ?: continue
                    if (c.getString(2) == DocumentsContract.Document.MIME_TYPE_DIR) dive(c.getString(0), "$dir/$name", depth + 1)
                    else out += Triple(DocumentsContract.buildDocumentUriUsingTree(tree, c.getString(0)), dir,
                        name to (if (c.isNull(3)) -1L else c.getLong(3)))
                }
            }
        }
        dive(rootId, rootName, 0)
        return out
    }
}

/**
 * Files, both ways. Top: send from the phone (files, photos, a whole folder) into the laptop folder open below.
 * Middle: what's moving, with speed. Bottom: the laptop's home folder; tick files or folders and get them.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FilesScreen() {
    val ctx = LocalContext.current
    val haptic = LocalHapticFeedback.current
    val link by OrbitLink.state.collectAsState()
    val transfers by Transfers.list.collectAsState()
    val queued by Transfers.queued.collectAsState()
    var path by rememberSaveable { mutableStateOf("") }  // "" = the laptop's Downloads/Orbit
    var dir by remember { mutableStateOf<JSONObject?>(null) }
    var picked by remember { mutableStateOf(setOf<String>()) }
    var error by remember { mutableStateOf<String?>(null) }
    fun load(p: String = path) {
        OrbitLink.request(JSONObject().put("t", "lfiles").put("path", p)) { r ->
            if (r.optBoolean("ok")) { dir = r; path = r.optString("path"); error = null }
            else error = r.optString("msg").ifEmpty { "Couldn't open that folder" }
        }
    }
    LaunchedEffect(link) { if (link == LinkState.Online) load() }
    val upDone = transfers.count { it.up && it.state != Transfer.GOING }
    LaunchedEffect(upDone, queued) { if (queued == 0 && upDone > 0 && link == LinkState.Online) load() }  // show what arrived

    val here = dir?.optString("path") ?: ""
    val files = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { Transfers.send(it, here) }
    val media = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(500)) { Transfers.send(it, here) }
    val tree = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { it?.let { t -> Transfers.sendTree(ctx, t, here) } }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Card(Modifier.fillMaxWidth()) {
                Column {
                    Text("Send to the computer", style = MaterialTheme.typography.titleSmall)
                    Text("Into ${here.substringAfterLast('/').ifEmpty { "Downloads/Orbit" }}", color = Orbit.Dim,
                        style = MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Spacer(Modifier.height(12.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Pill(Modifier.weight(1f), Icons.Rounded.UploadFile, "Files", primary = true) { files.launch(arrayOf("*/*")) }
                        Pill(Modifier.weight(1f), Icons.Rounded.PhotoLibrary, "Photos") {
                            media.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
                        }
                        Pill(Modifier.weight(1f), Icons.Rounded.Folder, "Folder") { tree.launch(null) }
                    }
                }
            }
        }
        if (transfers.isNotEmpty()) item { TransfersCard(transfers, queued) }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Crumbs(here, dir?.optString("home") ?: "", Modifier.weight(1f)) { load(it); picked = emptySet() }
                IconButton(onClick = { load() }) { Icon(Icons.Rounded.Refresh, "Refresh", tint = Orbit.Dim) }
            }
        }
        error?.let { e -> item { Text(e, color = Orbit.Bad) } }
        val items = dir?.optJSONArray("items").objects()
        if (dir != null && items.isEmpty()) item { Text("Nothing here yet", color = Orbit.Dim, modifier = Modifier.padding(8.dp)) }
        items(items, key = { it.optString("name") }) { f ->
            val full = "$here/${f.optString("name")}"
            val isDir = f.optBoolean("dir")
            val on = full in picked
            fun toggle() { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); picked = if (on) picked - full else picked + full }
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(Orbit.Radius)).background(if (on) Orbit.SurfaceHigh else Orbit.Surface)
                    .combinedClickable(onLongClick = ::toggle) {
                        if (picked.isNotEmpty() || !isDir) toggle() else { load(full); picked = emptySet() }
                    }.padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                BadgeIcon(kindIcon(f.optString("name"), isDir), if (isDir) Orbit.Violet else Orbit.Text, 36.dp)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(f.optString("name"), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text((if (isDir) "Folder" else human(f.optLong("size"))) + " · " + ago(f.optLong("mtime")),
                        color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                }
                Icon(if (on) Icons.Rounded.CheckCircle else Icons.Rounded.RadioButtonUnchecked, if (on) "Picked" else "Pick",
                    tint = if (on) Orbit.Violet else Orbit.Line, modifier = Modifier.size(22.dp).clip(CircleShape).clickable(onClick = ::toggle))
            }
        }
        item { Spacer(Modifier.height(if (picked.isEmpty()) 8.dp else 72.dp)) }
    }
    if (picked.isNotEmpty()) Box(Modifier.fillMaxSize().padding(16.dp), contentAlignment = Alignment.BottomCenter) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Pill(Modifier.weight(1f), Icons.Rounded.Close, "Clear") { picked = emptySet() }
            Pill(Modifier.weight(2f), Icons.Rounded.Download, "Get ${picked.size} to phone", primary = true) {
                OrbitLink.request(JSONObject().put("t", "lpull").put("paths", JSONArray(picked.toList()))) { r ->
                    OrbitLink.toast.value = if (r.optBoolean("ok")) "Getting ${r.optInt("n")} files · Download/Orbit"
                    else r.optString("msg").ifEmpty { "The computer couldn't send those" }
                }
                picked = emptySet()
            }
        }
    }
}

@Composable
private fun TransfersCard(list: List<Transfer>, queued: Int) {
    val ctx = LocalContext.current
    val going = list.filter { it.state == Transfer.GOING }
    var all by remember { mutableStateOf(false) }
    Card(Modifier.fillMaxWidth()) {
        Column {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(if (going.isEmpty() && queued == 0) "Transfers" else "Moving files", style = MaterialTheme.typography.titleSmall)
                    val speed = going.sumOf { rate(it) }
                    Text(
                        if (going.isEmpty() && queued == 0) "${list.count { it.state == Transfer.DONE }} done" +
                            list.count { it.state == Transfer.FAILED }.let { if (it > 0) " · $it failed" else "" }
                        else "${human(speed)}/s" + if (queued > 1) " · ${queued - 1} waiting" else "",
                        color = Orbit.Dim, style = MaterialTheme.typography.labelMedium,
                    )
                }
                if (going.isEmpty()) IconButton(onClick = { Transfers.clear() }) { Icon(Icons.Rounded.Close, "Clear the list", tint = Orbit.Dim) }
            }
            (if (all) list else list.take(6)).forEach { t ->
                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable(enabled = t.uri != null) {
                    runCatching {
                        ctx.startActivity(Intent(Intent.ACTION_VIEW, t.uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
                    }.onFailure { OrbitLink.toast.value = "No app here opens that file" }
                }.padding(vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(when (t.state) { Transfer.DONE -> Icons.Rounded.CheckCircle; Transfer.FAILED -> Icons.Rounded.ErrorOutline
                        else -> if (t.up) Icons.Rounded.ArrowUpward else Icons.Rounded.ArrowDownward },
                        null, tint = when (t.state) { Transfer.DONE -> Orbit.Ok; Transfer.FAILED -> Orbit.Bad; else -> Orbit.Violet },
                        modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(t.name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
                        if (t.state == Transfer.GOING && t.size > 0) {
                            Spacer(Modifier.height(4.dp))
                            Bar((t.done.toFloat() / t.size).coerceIn(0f, 1f), Orbit.Indigo)
                        }
                    }
                    Spacer(Modifier.width(10.dp))
                    Text(when (t.state) {
                        Transfer.GOING -> if (t.size > 0) "${t.done * 100 / t.size}%" else human(t.done)
                        Transfer.FAILED -> "Failed"
                        else -> human(t.done)
                    }, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                }
            }
            if (list.size > 6) Text(if (all) "Show less" else "Show all ${list.size}", color = Orbit.Violet,
                style = MaterialTheme.typography.labelLarge, modifier = Modifier.clickable { all = !all }.padding(top = 6.dp))
        }
    }
}

/** Home › Downloads › Orbit: each part opens that folder. */
@Composable
private fun Crumbs(path: String, home: String, modifier: Modifier, open: (String) -> Unit) {
    val rel = if (home.isNotEmpty() && path.startsWith(home)) path.removePrefix(home).trim('/') else ""
    val parts = rel.split('/').filter { it.isNotEmpty() }
    Row(modifier.horizontalScroll(rememberScrollState()), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Rounded.FolderOpen, null, tint = Orbit.Violet, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(6.dp))
        Text("Home", style = MaterialTheme.typography.titleSmall, color = if (parts.isEmpty()) Orbit.Text else Orbit.Dim,
            modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable { open(home) }.padding(4.dp))
        parts.forEachIndexed { i, p ->
            Text("›", color = Orbit.Dim)
            Text(p, style = MaterialTheme.typography.titleSmall, color = if (i == parts.lastIndex) Orbit.Text else Orbit.Dim,
                modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable {
                    open(home + "/" + parts.take(i + 1).joinToString("/"))
                }.padding(4.dp))
        }
    }
}

private fun rate(t: Transfer): Long {
    val ms = System.currentTimeMillis() - t.start
    return if (ms < 300) 0 else t.done * 1000 / ms
}

private fun ago(s: Long): String {
    val d = System.currentTimeMillis() / 1000 - s
    return when {
        d < 60 -> "just now"
        d < 3600 -> "${d / 60} min ago"
        d < 86400 -> "${d / 3600} h ago"
        d < 86400 * 30 -> "${d / 86400} d ago"
        else -> java.text.DateFormat.getDateInstance(java.text.DateFormat.MEDIUM).format(java.util.Date(s * 1000))
    }
}

private fun kindIcon(name: String, dir: Boolean): ImageVector = when {
    dir -> Icons.Rounded.Folder
    name.substringAfterLast('.', "").lowercase() in setOf("jpg", "jpeg", "png", "gif", "webp", "heic", "svg", "bmp") -> Icons.Rounded.Image
    name.substringAfterLast('.', "").lowercase() in setOf("mp4", "mkv", "webm", "mov", "avi") -> Icons.Rounded.Movie
    name.substringAfterLast('.', "").lowercase() in setOf("mp3", "flac", "ogg", "opus", "wav", "m4a") -> Icons.Rounded.Audiotrack
    else -> Icons.AutoMirrored.Rounded.InsertDriveFile
}
