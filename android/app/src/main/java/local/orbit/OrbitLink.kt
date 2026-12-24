package local.orbit

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.drawable.BitmapDrawable
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.util.Base64
import androidx.core.content.edit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/** What the QR code on the laptop carries: orbit://pair?h=IP&p=PORT&f=SHA256&c=CODE&n=NAME */
/** A computer's pairing QR. `join`: its core pairing link (newer computers), used when the phone can't reach it directly. */
data class PairInfo(val host: String, val port: Int, val fp: String, val code: String, val name: String, val join: String = "") {
    companion object {
        fun parse(text: String): PairInfo? {
            val u = runCatching { Uri.parse(text.trim()) }.getOrNull() ?: return null
            if (u.scheme != "orbit" || u.host != "pair") return null
            val fp = u.getQueryParameter("f")?.lowercase() ?: return null
            if (!Regex("[0-9a-f]{64}").matches(fp)) return null
            return PairInfo(
                host = u.getQueryParameter("h") ?: return null,
                port = u.getQueryParameter("p")?.toIntOrNull() ?: return null,
                fp = fp,
                code = u.getQueryParameter("c") ?: return null,
                name = u.getQueryParameter("n") ?: "Laptop",
                join = u.getQueryParameter("j")?.takeIf { it.startsWith("orbit://join") } ?: "",
            )
        }
    }
}

enum class LinkState { Unpaired, Connecting, Online, Offline }

/** Single connection to orbitd on the laptop. Lives as long as the app process. */
object OrbitLink {
    private const val PREFS = "orbit"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var app: Context
    val ctx: Context get() = app
    private var ws: WebSocket? = null
    private var reconnect: Job? = null
    @Volatile private var misses = 0  // failed tries in a row: the background retry slows down (dropped)
    private val ids = AtomicInteger(1)
    private val pending = HashMap<Int, (JSONObject) -> Unit>()
    private val waiting = ArrayList<String>()  // asked while still connecting: sent once the computer has said hello
    var foreground = false
        private set
    /** True while LinkService runs: stay connected with the screen off. */
    @Volatile var keepAlive = false
    val online get() = state.value == LinkState.Online
    val pointerSpeed = MutableStateFlow(1f)

    val state = MutableStateFlow(LinkState.Unpaired)
    val laptopName = MutableStateFlow("")
    val stats = MutableStateFlow<JSONObject?>(null)
    /** The other phones linked to the same laptop: reachable through it (Peers). */
    val peers = MutableStateFlow<List<Peer>>(emptyList())
    /** Other computers this phone paired with (the current one is in host/port/fp/token/name): switch to any. */
    val computers = MutableStateFlow<List<JSONObject>>(emptyList())
    val apps = MutableStateFlow<List<JSONObject>>(emptyList())
    val commands = MutableStateFlow<List<JSONObject>>(emptyList())
    /** Notes shared with the laptop (the laptop keeps them). */
    val notes = MutableStateFlow<List<JSONObject>>(emptyList())
    val openNotes = MutableStateFlow(false)  // a note's reminder was tapped: show the notes
    val icons = MutableStateFlow<Map<String, Bitmap?>>(emptyMap())
    val toast = MutableStateFlow<String?>(null)
    /** The laptop's desktop wallpaper, drawn on the laptop on Home; refetched only when the laptop says it changed. */
    val lapWall = MutableStateFlow<Bitmap?>(null)
    /** Set when the phone put the laptop to sleep; cleared when the laptop says hello again. */
    val sleeping = MutableStateFlow(false)
    @Volatile private var wallAsked = ""

    fun init(context: Context) {
        if (::app.isInitialized) return
        app = context.applicationContext
        val p = prefs()
        laptopName.value = p.getString("name", "") ?: ""
        computers.value = p.getString("computers", null)?.let { runCatching { JSONArray(it).objects() }.getOrNull() } ?: emptyList()
        state.value = if (p.contains("token")) LinkState.Offline else LinkState.Unpaired
        pointerSpeed.value = p.getFloat("pointer_speed", 1f)
        PhotoBackup.init(app)
        scope.launch { lapWall.value = runCatching { android.graphics.BitmapFactory.decodeFile(wallFile().path) }.getOrNull() }
    }

    private fun wallFile() = java.io.File(app.filesDir, "lapwall.jpg")

    private fun checkLapWall(id: String) {
        if (id.isEmpty() || id == prefs().getString("lapwall_id", "") || id == wallAsked) return
        wallAsked = id
        request(JSONObject().put("t", "lapwall").put("have", prefs().getString("lapwall_id", ""))) { r ->
            val data = r.optString("data")
            if (data.isEmpty()) return@request
            scope.launch {
                val bytes = Base64.decode(data, Base64.NO_WRAP)
                val bmp = android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: return@launch
                wallFile().writeBytes(bytes)
                prefs().edit { putString("lapwall_id", r.optString("id")) }
                lapWall.value = bmp
            }
        }
    }

    fun setPointerSpeed(v: Float) {
        pointerSpeed.value = v
        prefs().edit { putFloat("pointer_speed", v) }
    }

    private fun prefs() = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun onForeground(fg: Boolean) {
        foreground = fg
        Core.onScreen(fg)
        if (fg) misses = 0
        // the laptop's stats are only shown on screen: streaming them every 2 s in the background costs both batteries
        if (state.value == LinkState.Online) send(JSONObject().put("t", if (fg) "subscribe" else "unsubscribe"))
        if (fg) connect() else if (!keepAlive && !Mirror.wanted) disconnect() // without the service: no connection while closed
    }

    /** The phone was picked up: try at once, however long the wait between tries had grown. */
    fun wake() { misses = 0; if (keepAlive) connect() }

    // ---------- TLS with a pinned certificate ----------
    /** TLS that trusts only the paired laptop's certificate (the second screen reuses it). */

    fun pinnedTls(): SSLContext? {
        val fp = prefs().getString("fp", null) ?: return null
        return SSLContext.getInstance("TLS").apply { init(null, arrayOf(pinned(fp)), null) }
    }

    private fun pinned(fp: String) = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
                throw CertificateException("client certs not used")

            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                val got = MessageDigest.getInstance("SHA-256").digest(chain[0].encoded)
                    .joinToString("") { "%02x".format(it) }
                if (!MessageDigest.isEqual(got.toByteArray(), fp.toByteArray())) {
                    throw CertificateException("laptop certificate changed")
                }
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }

    private fun client(fp: String, host: String? = null): OkHttpClient {
        val tm = pinned(fp)
        val ssl = SSLContext.getInstance("TLS").apply { init(null, arrayOf(tm), null) }
        return OkHttpClient.Builder()
            .apply { host?.let(::wifiFor)?.let { socketFactory(it.socketFactory) } }
            .sslSocketFactory(ssl.socketFactory, tm)
            .hostnameVerifier { _, _ -> true } // identity comes from the pinned fingerprint, not a hostname
            .connectTimeout(4, TimeUnit.SECONDS)
            .pingInterval(30, TimeUnit.SECONDS)
            .build()
    }

    fun pair(info: PairInfo, done: (Boolean, String) -> Unit) {
        val was = state.value
        state.value = LinkState.Connecting
        /** It didn't work: back to the computer paired before, if there is one. */
        fun failed() {
            if (prefs().getString("token", null) == null) state.value = LinkState.Unpaired
            else if (ws != null) state.value = was
            else { state.value = LinkState.Offline; connect() }
        }
        val req = Request.Builder().url("wss://${info.host}:${info.port}/").build()
        var viaCore: String? = null  // the computer's core id, when pairing went through a tunnel
        fun ask(socket: WebSocket) {
            socket.send(JSONObject().put("t", "pair").put("code", info.code)
                .put("name", "${Build.MANUFACTURER.replaceFirstChar { it.uppercase() }} ${Build.MODEL}").toString())
        }
        val listener = object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) = ask(webSocket)

            override fun onMessage(webSocket: WebSocket, text: String) {
                val m = JSONObject(text)
                webSocket.close(1000, null)
                if (m.optBoolean("ok") && m.optString("token").isNotEmpty()) {
                    disconnect()
                    remember(except = info.fp)  // the computer paired before stays, one tap away
                    prefs().edit {
                        putString("host", info.host); putInt("port", info.port); putString("fp", info.fp)
                        putString("token", m.getString("token")); putString("name", m.optString("host", info.name))
                        remove("far")
                        viaCore?.let { putString("core_id", it) } ?: remove("core_id")  // else it says its own at hello
                    }
                    laptopName.value = m.optString("host", info.name)
                    done(true, "Paired with ${laptopName.value}")
                    connect()
                    LinkService.start(app)
                } else {
                    failed()
                    done(false, "The code was wrong or expired. Make a new one on the computer.")
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (viaCore == null && info.join.isNotEmpty()) return pairOverCore(info, this, { viaCore = it }, ::ask, ::failed, done)
                failed()
                done(false, "Couldn't reach the computer: ${t.message ?: "network error"}")
            }
        }
        client(info.fp).newWebSocket(req, listener)
    }

    /**
     * The computer isn't on this network: join it through the core with the QR's link (its owner says yes there),
     * then pair the usual way, with the QR's code, inside a tunnel. Works wherever both have internet.
     */
    private fun pairOverCore(info: PairInfo, listener: WebSocketListener, via: (String) -> Unit, ask: (WebSocket) -> Unit,
                             failed: () -> Unit, done: (Boolean, String) -> Unit) {
        val id = Uri.parse(info.join).getQueryParameter("i") ?: ""
        Core.join(info.join) { ok, msg ->
            if (!ok) {
                failed()
                return@join done(false, msg)
            }
            scope.launch {
                val s = CoreSocket(listener)
                val t = runCatching { Core.node!!.openTunnel(id, s) }.getOrNull()
                if (t == null) {
                    failed()
                    return@launch done(false, "Couldn't reach the computer")
                }
                via(id)
                s.tunnel = t
                ask(s)
            }
        }
    }

    fun host(): String = prefs().getString("host", "") ?: ""

    /** Debug builds only (see MainActivity): pretend a laptop is connected, for screenshots. */
    fun demo() = Demo.start()

    fun forget() {
        disconnect()
        prefs().edit { listOf("host", "port", "fp", "token", "name", "far", "wall_hash", "core_id").forEach(::remove) } // keep theme and pointer speed
        laptopName.value = ""
        stats.value = null
        state.value = LinkState.Unpaired
        computers.value.firstOrNull()?.let { switchTo(it.optString("fp")) }  // another paired computer takes over
    }

    /** The current computer joins the list of others (unless it's `except`, being paired again). */
    private fun remember(except: String = "") {
        val p = prefs()
        val fp = p.getString("fp", null)
        val list = computers.value.filter { it.optString("fp") != fp && it.optString("fp") != except }.toMutableList()
        if (fp != null && fp != except && p.getString("token", null) != null) list.add(0, JSONObject().apply {
            put("host", p.getString("host", "")); put("port", p.getInt("port", 47391)); put("fp", fp)
            put("token", p.getString("token", "")); put("name", p.getString("name", "")); put("far", p.getString("far", ""))
            put("core_id", p.getString("core_id", ""))
        })
        saveComputers(list)
    }

    private fun saveComputers(list: List<JSONObject>) {
        computers.value = list
        prefs().edit { putString("computers", JSONArray(list).toString()) }
    }

    /** Show another paired computer: this one is remembered, that one connects. */
    fun switchTo(fp: String) {
        val c = computers.value.firstOrNull { it.optString("fp") == fp } ?: return
        disconnect()
        remember()
        saveComputers(computers.value.filter { it.optString("fp") != fp })
        prefs().edit {
            putString("host", c.optString("host")); putInt("port", c.optInt("port", 47391)); putString("fp", fp)
            putString("token", c.optString("token")); putString("name", c.optString("name")); remove("wall_hash")
            c.optString("far").takeIf { it.isNotEmpty() }?.let { putString("far", it) } ?: remove("far")
            c.optString("core_id").takeIf { it.isNotEmpty() }?.let { putString("core_id", it) } ?: remove("core_id")
        }
        laptopName.value = c.optString("name")
        stats.value = null
        lapWall.value = null
        state.value = LinkState.Offline
        connect()
    }

    @Synchronized fun connect() {
        val p = prefs()
        val token = p.getString("token", null) ?: return
        if (ws != null) return
        state.value = LinkState.Connecting
        val listener = listener(token)
        val cid = p.getString("core_id", null)
        if (cid != null) {  // the computer is in my devices: reach it by its key, from anywhere
            val s = CoreSocket(listener)
            ws = s
            scope.launch {
                kotlinx.coroutines.withTimeoutOrNull(5_000) { Core.started.await() }  // just opened: it starts in ~0.2 s
                val core = Core.node
                val t = if (core == null) null
                    else kotlinx.coroutines.withTimeoutOrNull(10_000) { runCatching { core.openTunnel(cid, s) }.getOrNull() }
                synchronized(this@OrbitLink) {
                    if (ws !== s) return@launch t?.end() ?: Unit  // disconnected meanwhile
                    if (t == null) { ws = null; return@launch websocket(token, listener) }  // an older computer, or not reachable that way
                    s.tunnel = t
                }
                hello(s, token)
            }
            return
        }
        websocket(token, listener)
    }

    @Synchronized private fun websocket(token: String, listener: WebSocketListener) {
        if (ws != null) return
        val p = prefs()
        val fp = p.getString("fp", "")!!
        val req = Request.Builder().url("wss://${p.getString("host", "")}:${p.getInt("port", 47391)}/").build()
        ws = client(fp, p.getString("host", "")).newWebSocket(req, listener)
    }

    private fun hello(socket: WebSocket, token: String) {
        scope.launch {  // the app may have just opened: its core id is how the computer offers to move it over
            kotlinx.coroutines.withTimeoutOrNull(5_000) { Core.started.await() }
            socket.send(JSONObject().put("t", "hello").put("token", token).put("bin", true).put("core", Core.node?.id() ?: "").toString())
        }
    }

    private fun listener(token: String) = object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) = hello(webSocket, token)

            // thrown to OkHttp, one bad message (or a full disk) would end the link: log it and keep going
            override fun onMessage(webSocket: WebSocket, text: String) {
                runCatching { handle(webSocket, JSONObject(text)) }.onFailure { android.util.Log.w("OrbitLink", "a message failed", it) }
            }

            override fun onMessage(webSocket: WebSocket, bytes: okio.ByteString) {  // a file chunk: 12-byte id, then data
                if (bytes.size > 12) runCatching { PhoneSide.chunk(bytes.substring(0, 12).utf8(), bytes.toByteArray(), 12) }
                    .onFailure { android.util.Log.w("OrbitLink", "a file chunk failed", it) }
            }

            // the computer closing its end: answer, or OkHttp never reports it closed and the app believes in a dead link
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
                dropped(webSocket, false)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = dropped(webSocket, true)

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = dropped(webSocket, false)
        }

    private fun handle(socket: WebSocket, m: JSONObject) {
        if (m.has("from")) {  // another phone's, passed on by the laptop: only what Peers allows, never the laptop's own kinds
            when {
                m.has("rid") -> { val rid = m.getInt("rid"); scope.launch { send((Peers.refusal(m) ?: PhoneSide.answer(m)).put("re", rid)) } }
                m.has("id") -> synchronized(pending) { pending.remove(m.optInt("id")) }?.invoke(m)  // its answer to us
                m.optString("t") in setOf("file_begin", "file_chunk", "file_end") ->
                    if (m.optString("t") != "file_begin" || PhoneSide.peerFileOk(m)) PhoneSide.fileEvent(m.apply { remove("dir") })
            }
            return
        }
        when (m.optString("t")) {
            "hello" -> if (m.optBoolean("ok")) {
                laptopBin = m.optBoolean("bin")
                movedToCore(m.optString("core_id"), m.optString("core"))
                prefs().edit { m.optString("far").takeIf { it.isNotEmpty() }?.let { putString("far", it) } ?: remove("far") }
                state.value = LinkState.Online
                synchronized(pending) { waiting.toList().also { waiting.clear() } }.forEach { socket.send(it) }
                // what the computer really has, so a lost or overwritten copy there is sent again
                if (m.has("wall_have")) prefs().edit { putString("wall_hash", m.optString("wall_have")) }
                misses = 0
                sleeping.value = false
                wallAsked = "" // a fetch cut off by the last disconnect may be retried
                PhoneSide.init(app)
                PhoneSide.onConnected()
                if (foreground) send(JSONObject().put("t", "subscribe"))
                // only real lists: a request cut off by a dropped link answers {ok: false}, which must not empty anything
                request(JSONObject().put("t", "commands")) { r -> if (r.has("commands")) commands.value = r.optJSONArray("commands").objects() }
                request(JSONObject().put("t", "notes")) { r -> if (r.has("notes")) { notes.value = r.optJSONArray("notes").objects(); Clock.notes(notes.value) } }
                request(JSONObject().put("t", "apps")) { r -> if (r.has("apps")) apps.value = r.optJSONArray("apps").objects() }
                scope.launch { sendWallpaperIfChanged() }
                PhotoBackup.kick()
            } else if (socket === ws) {  // a late answer on an old connection must not undo a newer pairing
                toast.value = "${laptopName.value.ifEmpty { "This computer" }} no longer knows the phone. Pair again."
                forget()
            }
            "stats" -> { stats.value = m; checkLapWall(m.optString("wall")) }
            "peers" -> peers.value = m.optJSONArray("phones").objects().map {
                Peer(it.optString("id"), it.optString("name"), it.optInt("battery", -1), it.optBoolean("charging"))
            }
            "alert" -> PhoneSide.alert(m.optString("title"), m.optString("text"))
            "board_ink", "board_erase", "board_clear" -> WhiteBoard.event(m)
            "notes" -> {
                notes.value = m.optJSONArray("notes").objects()
                Clock.notes(notes.value)
                notes.value.firstOrNull { it.optString("id") == m.optString("fresh") }?.let {
                    PhoneSide.alert("Note from your computer", it.optString("title").ifBlank { it.optString("text") })
                }
            }
            "file_begin", "file_chunk", "file_end" -> PhoneSide.fileEvent(m)
            "touch", "nav", "type" -> Mirror.input(m)
            else -> if (m.has("rid")) {
                val rid = m.getInt("rid")
                scope.launch { send((Peers.refusal(m) ?: PhoneSide.answer(m)).put("re", rid)) }
            } else {
                val cb = synchronized(pending) { pending.remove(m.optInt("id", -1)) }
                cb?.invoke(m)
                if (cb == null && m.optString("t") == "ack" && !m.optBoolean("ok", true)) {
                    toast.value = m.optString("msg").ifEmpty { "The computer couldn't do that" }
                }
            }
        }
    }

    /** The computer runs the core: join its group with the private code it gave (once), then use the tunnel. */
    private fun movedToCore(id: String, code: String) {
        if (id.isEmpty() || prefs().getString("core_id", null) == id) return
        if (code.isEmpty()) {  // no code: it says I'm already one of its devices; believe it only if it's one of mine
            if (Core.node?.devices()?.any { it.id == id } == true) prefs().edit { putString("core_id", id) }
            return
        }
        Core.join(code) { ok, msg ->
            if (ok) prefs().edit { putString("core_id", id) } else android.util.Log.w("OrbitLink", "core: $msg")
        }
    }

    private fun dropped(socket: WebSocket, failed: Boolean) {
        if (ws !== socket) return
        ws = null
        forgetLive()
        PhoneSide.dropAllIncoming()
        Mirror.stop(app)  // nobody is watching any more
        if (state.value == LinkState.Unpaired) return
        state.value = LinkState.Offline
        if (!foreground && !keepAlive) return
        reconnect?.cancel()
        reconnect = scope.launch {
            // shortcut: once on the Tailscale address it stays there while that works, even back home (a bit slower)
            if (failed && !rediscover()) prefs().getString("far", null)?.let { far -> prefs().edit { putString("host", far) } }
            // in the background a laptop that's away shouldn't drain the phone: 2.5 s, 5, 10 … then once a minute
            // (a network change or opening the app still tries at once)
            delay(if (!foreground) minOf(60_000L, 2500L shl minOf(misses, 5)) else if (failed && misses == 0) 300L else 2500L)
            if (failed) misses++
            if ((foreground || keepAlive) && ws == null) connect()
        }
    }

    fun disconnect() {
        reconnect?.cancel()
        ws?.close(1000, null)
        ws = null
        forgetLive()
        PhoneSide.dropAllIncoming()  // the closed socket's own callback no longer cleans up (ws is null by then)
        Mirror.stop(app)
        if (state.value != LinkState.Unpaired) state.value = LinkState.Offline
    }

    /** The link is gone: nobody waits for an answer that won't come, and no old song stays on the cards. */
    private fun forgetLive() {
        peers.value = emptyList()
        stats.value?.let { stats.value = JSONObject(it.toString()).apply { remove("media") } }
        val lost = synchronized(pending) { waiting.clear(); pending.values.toList().also { pending.clear() } }
        if (lost.isNotEmpty()) scope.launch { lost.forEach { it(gone()) } }
    }

    private fun gone() = JSONObject().put("ok", false).put("msg", "The computer isn't connected")

    /** The laptop's IP may have changed: ask the LAN, and accept only a reply carrying our pinned fingerprint. */
    private fun rediscover(): Boolean {
        val fp = prefs().getString("fp", null) ?: return false
        // unbound first (covers the phone's own hotspot), then from each Wi-Fi network itself: on a Wi-Fi
        // without internet Android sends unbound traffic over mobile data instead
        val nets = listOf<android.net.Network?>(null) + wifiNetworks()
        return nets.any { net -> runCatching { ask(fp, net) }.getOrDefault(false) }
    }

    private fun ask(fp: String, net: android.net.Network?): Boolean = DatagramSocket().use { s ->
        net?.bindSocket(s)
        s.broadcast = true
        val q = "ORBIT?".toByteArray()
        for (to in broadcastTargets()) runCatching { s.send(DatagramPacket(q, q.size, to, 47392)) }
        val end = System.currentTimeMillis() + 1000
        while (true) {  // read every answer: another Orbit laptop on the network may reply first
            s.soTimeout = (end - System.currentTimeMillis()).toInt().takeIf { it > 0 } ?: return false
            val pkt = DatagramPacket(ByteArray(1024), 1024)
            runCatching { s.receive(pkt) }.onFailure { return false }
            val r = runCatching { JSONObject(String(pkt.data, 0, pkt.length)) }.getOrNull() ?: continue
            if (r.optString("fp") == fp) {
                prefs().edit { putString("host", pkt.address.hostAddress); putInt("port", r.optInt("port", 47391)) }
                return true
            }
        }
        @Suppress("UNREACHABLE_CODE") false
    }

    private fun wifiNetworks(): List<android.net.Network> = runCatching {
        val cm = app.getSystemService(android.net.ConnectivityManager::class.java)
        @Suppress("DEPRECATION") cm.allNetworks.filter {
            cm.getNetworkCapabilities(it)?.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI) == true
        }
    }.getOrDefault(emptyList())

    /** The Wi-Fi network the laptop's address is on, so the link uses it even when Android prefers mobile data. */
    private fun wifiFor(host: String): android.net.Network? = runCatching {
        val cm = app.getSystemService(android.net.ConnectivityManager::class.java)
        val addr = InetAddress.getByName(host).address
        wifiNetworks().firstOrNull { n ->
            cm.getLinkProperties(n)?.linkAddresses?.any { inPrefix(it.address.address, addr, it.prefixLength) } == true
        }
    }.getOrNull()

    /**
     * Where to ask: 255.255.255.255, which Android sends out of the default network only, and each local
     * network's own broadcast address. When the phone is the hotspot the laptop has joined, the default
     * network is mobile data, so only the hotspot's own address reaches the laptop.
     */
    private fun broadcastTargets(): List<InetAddress> = listOf(InetAddress.getByName("255.255.255.255")) + runCatching {
        java.net.NetworkInterface.getNetworkInterfaces().toList().filter { it.isUp && !it.isLoopback }
            .flatMap { i -> i.interfaceAddresses.mapNotNull { it.broadcast } }
    }.getOrDefault(emptyList())

    // ---------- requests ----------
    fun send(m: JSONObject) {
        if (Demo.on) return Demo.sent(m)
        ws?.send(m.toString())
    }

    @Volatile var laptopBin = false  // the laptop takes file chunks as binary frames
    private const val QUEUE = 1L * 1024 * 1024  // of a file, waiting to go out

    /** A binary file chunk: `head` (the 12-byte id) then n bytes of buf; waits like sendQueued. */
    suspend fun sendBytes(head: ByteArray, buf: ByteArray, n: Int): Boolean {
        val frame = okio.Buffer().write(head).write(buf, 0, n).readByteString()
        while (true) {
            val s = ws ?: return false
            if (s.queueSize() < QUEUE) return s.send(frame)
            delay(10)
        }
    }

    /** Video: bytes still waiting to go out, and one picture on its way (never waits; see FrameGate). */
    fun queued() = ws?.queueSize() ?: 0L
    fun sendFrame(frame: okio.ByteString) { ws?.send(frame) }

    /** For big transfers: wait while OkHttp's outgoing buffer is full instead of failing. */
    suspend fun sendQueued(m: JSONObject): Boolean {
        while (true) {
            val s = ws ?: return false
            if (s.queueSize() < QUEUE) return s.send(m.toString())
            delay(10)
        }
    }

    fun request(m: JSONObject, cb: (JSONObject) -> Unit) {
        if (Demo.on) { Demo.answer(m)?.let { r -> android.os.Handler(android.os.Looper.getMainLooper()).post { cb(r) } }; return }
        val id = ids.getAndIncrement()
        synchronized(pending) {
            pending[id] = cb
            m.put("id", id)
            // the computer ignores all but hello until it's said: sent before, a card would wait for its next refresh
            if (state.value == LinkState.Connecting) { waiting.add(m.toString()); return }
        }
        if (ws?.send(m.toString()) != true) synchronized(pending) { pending.remove(id) }?.let { scope.launch { it(gone()) } }
    }

    fun act(m: JSONObject, ok: String? = null) = request(m) { r ->
        toast.value = if (r.optBoolean("ok", true)) ok else r.optString("msg").ifEmpty { "The computer couldn't do that" }
    }

    fun icon(name: String) {
        if (name.isEmpty() || icons.value.containsKey(name)) return
        icons.value = icons.value + (name to null)
        request(JSONObject().put("t", "icon").put("icon", name)) { r ->
            val png = r.optString("png", "")
            if (png.isNotEmpty() && png != "null") {
                val bytes = Base64.decode(png, Base64.DEFAULT)
                val bmp = android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                icons.value = icons.value + (name to bmp)
            }
        }
    }

    // ---------- wallpaper ----------
    fun canReadWallpaper() = Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager() &&
        // from Android 14 the picture also counts as a photo: with all files but not all photos, reading it throws
        (Build.VERSION.SDK_INT < 34 || app.checkSelfPermission("android.permission.READ_MEDIA_IMAGES") == android.content.pm.PackageManager.PERMISSION_GRANTED)

    @Suppress("MissingPermission")
    private fun wallpaper(): Bitmap? {
        if (!canReadWallpaper()) return null
        val d = runCatching {  // forget first: Android keeps the last one it loaded, which may be the old wallpaper
            android.app.WallpaperManager.getInstance(app).run { forgetLoadedWallpaper(); drawable }
        }.getOrNull() ?: return null
        return (d as? BitmapDrawable)?.bitmap ?: Bitmap.createBitmap(
            d.intrinsicWidth.coerceAtLeast(1), d.intrinsicHeight.coerceAtLeast(1), Bitmap.Config.ARGB_8888
        ).also { b -> Canvas(b).let { d.setBounds(0, 0, it.width, it.height); d.draw(it) } }
    }

    /** This phone's own wallpaper, small, for the orbit menu's sun; null without wallpaper access. */
    val ownWall = MutableStateFlow<Bitmap?>(null)
    fun loadOwnWall() = scope.launch {
        val src = wallpaper() ?: return@launch
        val k = minOf(1f, 480f / src.width)
        ownWall.value = Bitmap.createScaledBitmap(src, (src.width * k).toInt().coerceAtLeast(1), (src.height * k).toInt().coerceAtLeast(1), true)
    }

    private fun sendWallpaperIfChanged(force: Boolean = false) {
        val src = wallpaper() ?: return
        val scale = minOf(1f, 1080f / src.width)
        val bmp = Bitmap.createScaledBitmap(src, (src.width * scale).toInt(), (src.height * scale).toInt(), true)
        val out = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.JPEG, 85, out)
        val bytes = out.toByteArray()
        val hash = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        if (!force && prefs().getString("wall_hash", "") == hash) return
        request(JSONObject().put("t", "wallpaper").put("data", Base64.encodeToString(bytes, Base64.NO_WRAP))) { r ->
            if (r.optBoolean("ok")) prefs().edit { putString("wall_hash", hash) }
            if (force) toast.value = if (r.optBoolean("ok")) "Wallpaper sent" else "The computer refused the image"
        }
    }

    fun sendWallpaper() = scope.launch { sendWallpaperIfChanged(force = true) }

    /** The phone's wallpaper changed: the laptop draws it on its phone, so send the new one. */
    fun wallpaperChanged() { if (ownWall.value != null) loadOwnWall(); if (online) scope.launch { sendWallpaperIfChanged() } }
}

/** Whether two addresses share their first `bits` bits (the same subnet). */
internal fun inPrefix(a: ByteArray, b: ByteArray, bits: Int): Boolean {
    if (a.size != b.size || bits > a.size * 8) return false
    for (i in 0 until bits) {
        val m = 0x80 ushr (i % 8)
        if ((a[i / 8].toInt() and m) != (b[i / 8].toInt() and m)) return false
    }
    return true
}

internal fun JSONArray?.objects(): List<JSONObject> =
    if (this == null) emptyList() else (0 until length()).map { getJSONObject(it) }
