package local.orbit

import android.os.Build
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.Manifest
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.PhoneAndroid
import androidx.compose.material.icons.rounded.Public
import androidx.compose.material.icons.rounded.Backup
import androidx.compose.material.icons.rounded.TabletAndroid
import androidx.compose.material.icons.rounded.Apps
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material.icons.rounded.Dashboard
import androidx.compose.material.icons.rounded.LinkOff
import androidx.compose.material.icons.rounded.Mouse
import androidx.compose.material.icons.rounded.QrCodeScanner
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.PhotoLibrary
import androidx.compose.material.icons.rounded.Call
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.Explore
import androidx.compose.material.icons.rounded.SystemUpdate
import androidx.compose.material.icons.rounded.TouchApp
import androidx.compose.material.icons.rounded.Wallpaper
import androidx.compose.material.icons.rounded.Notifications
import androidx.compose.material.icons.rounded.NotificationsActive
import androidx.compose.material.icons.rounded.Sms
import androidx.compose.material.icons.rounded.SignalCellularAlt
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.Laptop
import kotlin.math.roundToInt
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

class MainActivity : ComponentActivity() {
    /** Debug builds only: `--es pair <orbit:// link>` pairs without a camera (tools/e2e.py), also while open. */
    private fun testPair(i: Intent?) {
        if (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE == 0) return
        // the Rust core, for tools/e2e.py: log this phone's pairing code, pair with a code, say yes to everything
        if (i?.hasExtra("core_yes") == true) Core.sayYes = i.getBooleanExtra("core_yes", false)
        if (i?.getBooleanExtra("core_code", false) == true) android.util.Log.i("OrbitCore", "code ${Core.pairLink()}")
        if (i?.hasExtra("core_away") == true) Core.setAway(i.getBooleanExtra("core_away", false))
        i?.getStringExtra("core_join")?.let { Core.join(it) { _, msg -> android.util.Log.i("OrbitCore", "join: $msg") } }
        // "<device id> <json>": ask that device; "<device id> <path>": send it a file (tools/two_phones.py)
        i?.getStringExtra("core_ask")?.split(" ", limit = 2)?.takeIf { it.size == 2 }?.let { (id, m) ->
            Core.request(id, org.json.JSONObject(m)) { r -> android.util.Log.i("OrbitCore", "answer: $r") }
        }
        i?.getStringExtra("core_send")?.split(" ", limit = 2)?.takeIf { it.size == 2 }?.let { (id, path) ->
            Core.sendUris(id, listOf(android.net.Uri.fromFile(java.io.File(path))))
        }
        if (i?.getBooleanExtra("core_id", false) == true) android.util.Log.i("OrbitCore", "me ${Core.node?.id()}")
        if (i?.hasExtra("backup") == true) PhotoBackup.set(i.getBooleanExtra("backup", false))
        i?.getStringExtra("notif_follow")?.let { id -> PhoneNotifs.follow(id, true) { android.util.Log.i("OrbitCore", "follow: $it") } }
        i?.getStringExtra("pair")?.let(PairInfo::parse)?.let { info ->
            getSharedPreferences("orbit", MODE_PRIVATE).edit().putBoolean("toured", true).apply()
            OrbitLink.pair(info) { _, msg -> OrbitLink.toast.value = msg }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        testPair(intent)
        if (intent.getBooleanExtra("notes", false)) OrbitLink.openNotes.value = true
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Orbit.load(this)
        Core.init(this)
        OrbitLink.init(this)
        PhoneSide.init(this)
        LinkService.start(this)
        Updates.check(this)
        if (intent?.getBooleanExtra("notes", false) == true) OrbitLink.openNotes.value = true
        // debug builds only: `am start -n local.orbit/.MainActivity --ez demo true` shows Home with a sample
        // laptop, for screenshots without pairing
        if (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0 &&
            intent.getBooleanExtra("demo", false)) {
            Demo.pc = intent.getBooleanExtra("pc", false)
            OrbitLink.demo()
            intent.getStringExtra("desk")?.let { f ->  // "face,ink,after": straight into Desk mode, for pictures of it
                val (face, ink, after) = f.split(",")
                DeskSetup.face(this, face); DeskSetup.ink(this, ink.toInt()); DeskSetup.after(this, after)
                startActivity(android.content.Intent(this, DeskActivity::class.java))
            }
            getSharedPreferences("orbit", MODE_PRIVATE).edit().putBoolean("toured", true).apply()  // no intro sheet
        }
        testPair(intent)
        // a charging phone turned sideways on the desk becomes Desk mode; only when this screen itself was turned
        val land = resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
        val plugged = registerReceiver(null, android.content.IntentFilter(android.content.Intent.ACTION_BATTERY_CHANGED))
            ?.getIntExtra(android.os.BatteryManager.EXTRA_PLUGGED, 0) ?: 0
        if (land && !wasLandscape && savedInstanceState != null && plugged != 0)
            startActivity(android.content.Intent(this, DeskActivity::class.java))
        wasLandscape = land
        setContent {
            val dark = Orbit.look.dark
            LaunchedEffect(dark) {
                val t = android.graphics.Color.TRANSPARENT
                val bars = if (dark) SystemBarStyle.dark(t) else SystemBarStyle.light(t, t)
                enableEdgeToEdge(statusBarStyle = bars, navigationBarStyle = bars)
            }
            OrbitTheme { OrbitApp() }
        }
    }

    override fun onPause() {
        super.onPause()
        if (!isChangingConfigurations) wasLandscape = true  // covered (pen, desk, another app): coming back sideways isn't a turn
    }

    companion object { private var wasLandscape = false }

    override fun onStart() {
        super.onStart()
        Watching.start(this)
        PhoneSide.stopRing() // opening Orbit answers "find my phone"
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus && getSharedPreferences("orbit", MODE_PRIVATE).getBoolean("clip_auto", true)) PhoneSide.offerClipboard()
        if (hasFocus) OrbitLink.wallpaperChanged()  // sent only if it differs from the last one sent
    }

    override fun onStop() {
        Watching.stop()
        super.onStop()
    }
}

/** The screens that show or steer the computer. Android starts the next one before it stops the last, so they're
 *  counted: only when the last one goes does the link go to the background (which stops the computer's status). */
internal object Watching {
    private var n = 0
    fun start(ctx: android.content.Context) {
        Core.init(ctx); OrbitLink.init(ctx); PhoneSide.init(ctx)  // a screen Android brought back on its own starts them too
        if (n++ == 0) OrbitLink.onForeground(true)
    }
    fun stop() { if (--n == 0) OrbitLink.onForeground(false) }
}

private data class Tab(val label: String, val icon: androidx.compose.ui.graphics.vector.ImageVector)

private val TABS = listOf(
    Tab("Home", Icons.Rounded.Dashboard), Tab("Touchpad", Icons.Rounded.Mouse), Tab("Files", Icons.Rounded.Folder),
    Tab("Apps", Icons.Rounded.Apps), Tab("Commands", Icons.Rounded.Terminal),
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun OrbitApp() {
    val state by OrbitLink.state.collectAsState()
    val toast by OrbitLink.toast.collectAsState()
    val snack = remember { SnackbarHostState() }
    LaunchedEffect(toast) {
        toast?.let { snack.showSnackbar(it); OrbitLink.toast.value = null }
    }
    val mine by Core.devices.collectAsState()
    // opened before the link was up: the window had its focus already, so what was copied is offered now
    val activity = LocalContext.current as? android.app.Activity
    LaunchedEffect(state) {
        if (state == LinkState.Online && activity?.hasWindowFocus() == true && activity.getSharedPreferences("orbit", android.content.Context.MODE_PRIVATE).getBoolean("clip_auto", true))
            PhoneSide.offerClipboard()
    }
    if (state == LinkState.Unpaired) {
        Box(Modifier.fillMaxSize()) {
            if (mine.isEmpty()) PairScreen() else PhonesHome()  // no computer: the phone stands on its own
            SnackbarHost(snack, Modifier.align(Alignment.BottomCenter).navigationBarsPadding())
            CoreQuestion()
        }
        return
    }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val ctx = LocalContext.current
    val haptic = rememberHaptic()
    var settings by remember { mutableStateOf(false) }
    var notesOpen by remember { mutableStateOf(false) }
    val wantNotes by OrbitLink.openNotes.collectAsState()
    LaunchedEffect(wantNotes) { if (wantNotes) { notesOpen = true; OrbitLink.openNotes.value = false } }
    val prefs = remember { ctx.getSharedPreferences("orbit", android.content.Context.MODE_PRIVATE) }
    var tour by remember { mutableStateOf(!prefs.getBoolean("toured", false)) }  // once, right after pairing
    Box(Modifier.fillMaxSize().background(Orbit.Navy).wash(if (tab == 0) homeWash() else null))
    Scaffold(
        containerColor = Color.Transparent,
        snackbarHost = { SnackbarHost(snack) },
        topBar = { DeviceBar(state, { tab = 0 }) { settings = true } },
        bottomBar = {
            Column {
            androidx.compose.material3.HorizontalDivider(color = Orbit.Line)
            NavigationBar(containerColor = Orbit.look.nav) {
                TABS.forEachIndexed { i, t ->
                    NavigationBarItem(
                        selected = tab == i, onClick = { if (tab != i) haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); tab = i },
                        icon = { Icon(t.icon, t.label) }, label = { Text(t.label) },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = Orbit.look.pillInk, indicatorColor = Orbit.look.pill,
                            selectedTextColor = Orbit.Text, unselectedIconColor = Orbit.Dim,
                            unselectedTextColor = Orbit.Dim,
                        ),
                    )
                }
            }
            }
        },
    ) { pad ->
        Box(Modifier.padding(pad).consumeWindowInsets(pad).imePadding().fillMaxSize()) {  // the keyboard pushes the page up, not over it
            when (tab) {
                0 -> DashboardScreen(openMonitor = { tab = MONITOR }, openScreen = {
                    ctx.startActivity(android.content.Intent(ctx, ScreenActivity::class.java))
                })
                1 -> TouchpadScreen()
                2 -> FilesScreen()
                MONITOR -> MonitorScreen()
                3 -> AppsScreen()
                else -> CommandsScreen()
            }
        }
    }
    if (settings) SettingsSheet({ settings = false; tour = true }) { settings = false }
    if (notesOpen) NotesSheet { notesOpen = false }
    if (tour) TourSheet { tour = false; prefs.edit().putBoolean("toured", true).apply() }
    CoreQuestion()
    OrbitMenuLayer()  // over everything, in root coordinates like the card it flies from
}

private const val MONITOR = 5  // not in the bottom bar: Home's System panel opens it

@Composable
private fun PairScreen() {
    val ctx = LocalContext.current
    var link by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var pairing by remember { mutableStateOf(false) }
    fun tryPair(text: String) {
        busy = true; error = null
        pairAny(text) { ok, msg -> busy = false; if (!ok) error = msg else OrbitLink.toast.value = msg }
    }
    val scanner = androidx.activity.compose.rememberLauncherForActivityResult(ScanContract()) { r ->
        r.contents?.let(::tryPair)  // null when the user backs out
    }
    Column(
        Modifier.fillMaxSize().background(Orbit.Hero).statusBarsPadding().navigationBarsPadding().imePadding()
            .verticalScroll(androidx.compose.foundation.rememberScrollState()).padding(28.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
    ) {
        Image(painterResource(R.drawable.orbit_logo), null, Modifier.size(96.dp).clip(RoundedCornerShape(28.dp)))
        Spacer(Modifier.height(24.dp))
        Text("Welcome to Orbit Link", style = MaterialTheme.typography.headlineMedium)
        Spacer(Modifier.height(8.dp))
        Text(
            "On the computer open Orbit Link → Settings → Pair phone, then scan the code.",
            color = Orbit.Dim, textAlign = TextAlign.Center,
        )
        Spacer(Modifier.height(28.dp))
        Button(
            onClick = {
                scanner.launch(ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setBeepEnabled(false)
                    .setOrientationLocked(false).setPrompt("Point at the code in Orbit Link on the computer"))
            },
            enabled = !busy, modifier = Modifier.fillMaxWidth().height(56.dp), shape = RoundedCornerShape(18.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Orbit.Indigo),
        ) {
            Icon(Icons.Rounded.QrCodeScanner, null)
            Spacer(Modifier.width(10.dp))
            Text(if (busy) "Pairing…" else "Scan QR code", style = MaterialTheme.typography.titleMedium)
        }
        Spacer(Modifier.height(18.dp))
        OutlinedTextField(
            value = link, onValueChange = { link = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
            label = { Text("…or paste the orbit:// link") }, shape = RoundedCornerShape(16.dp),
        )
        TextButton(onClick = { tryPair(link) }, enabled = link.isNotBlank() && !busy) { Text("Pair with link") }
        error?.let { Text(it, color = Orbit.Bad, textAlign = TextAlign.Center) }
        Spacer(Modifier.height(20.dp))
        androidx.compose.material3.OutlinedButton(onClick = { pairing = true }, modifier = Modifier.fillMaxWidth().height(52.dp),
            shape = RoundedCornerShape(16.dp)) { Text("No computer? Pair with a phone or tablet") }
    }
    if (pairing) PairDeviceSheet { pairing = false }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SettingsSheet(openTour: () -> Unit, onDismiss: () -> Unit) {
    val ctx = LocalContext.current
    val name by OrbitLink.laptopName.collectAsState()
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = Orbit.Surface) {
        Column(Modifier.verticalScroll(androidx.compose.foundation.rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 32.dp)) {
            Text("Paired with $name", style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(8.dp))
            val colors = ListItemDefaults.colors(containerColor = Color.Transparent)
            val update by Updates.available.collectAsState()
            update?.let { v ->
                ListItem(
                    headlineContent = { Text("Update to Orbit Link $v") },
                    supportingContent = { Text("Downloads the new version. Open it to install; your pairing stays.") },
                    leadingContent = { BadgeIcon(Icons.Rounded.SystemUpdate) }, colors = colors,
                    modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow {
                        ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(Updates.APK_URL)))
                    },
                )
            }
            if (OrbitLink.canReadWallpaper()) {
                ListItem(
                    headlineContent = { Text("Send wallpaper to the computer") },
                    supportingContent = { Text("Shown on the phone card in Orbit Link on the computer") },
                    leadingContent = { BadgeIcon(Icons.Rounded.Wallpaper) }, colors = colors,
                    modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { OrbitLink.sendWallpaper() },
                )
            } else {
                ListItem(
                    headlineContent = { Text("Allow wallpaper access") },
                    supportingContent = { Text(if (Build.VERSION.SDK_INT >= 30 && android.os.Environment.isExternalStorageManager())
                        "Also needs your photos: tap, then Permissions → Photos and videos → Allow all"
                        else "Android only shares the wallpaper with apps that have file access") },
                    leadingContent = { BadgeIcon(Icons.Rounded.Wallpaper) }, colors = colors,
                    modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow {
                        ctx.startActivity(Intent(
                            if (Build.VERSION.SDK_INT >= 30 && android.os.Environment.isExternalStorageManager()) Settings.ACTION_APPLICATION_DETAILS_SETTINGS
                            else Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:${ctx.packageName}")))
                    },
                )
            }
            ListItem(
                headlineContent = { Text("Feature tour") },
                supportingContent = { Text("A quick look at everything Orbit Link does") },
                leadingContent = { BadgeIcon(Icons.Rounded.Explore) }, colors = colors,
                modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow(openTour),
            )
            Computers(colors)
            MyDevices(colors)
            Section("Look")
            ThemePicker()
            Text("Home background", Modifier.padding(start = 16.dp, top = 14.dp, bottom = 8.dp), style = MaterialTheme.typography.titleSmall)
            Choice(listOf("music" to "Music", "wallpaper" to "Wallpaper", "plain" to "Plain"), Orbit.wash) { Orbit.setWash(ctx, it) }
            Section("Desk mode")
            LaunchedEffect(Unit) { DeskSetup.load(ctx) }
            Text("A tap on the clock opens", Modifier.padding(start = 16.dp, bottom = 8.dp), style = MaterialTheme.typography.titleSmall)
            Choice(DeskSetup.AFTER, DeskSetup.after) { DeskSetup.after(ctx, it) }
            Text(when (DeskSetup.after) { "deck" -> "Two knobs and a page of buttons for the computer"; "shelf" -> "The clock stays big, with a row of cards under it"; else -> "Music, battery and more beside the clock" },
                Modifier.padding(start = 16.dp, top = 8.dp), color = Orbit.Dim, style = MaterialTheme.typography.bodySmall)
            ListItem(headlineContent = { Text("Red in the dark") }, supportingContent = { Text("The clock turns dim red when the lights go out") }, colors = colors,
                trailingContent = { TickSwitch(DeskSetup.red) { DeskSetup.red(ctx, it) } })
            Section("Touch")
            ListItem(headlineContent = { Text("Vibrate on touch") }, supportingContent = { Text("A small buzz under your finger on buttons, bars and knobs") }, colors = colors,
                trailingContent = { TickSwitch(Haptics.on) { Haptics.set(ctx, it) } })
            Section("Touchpad")
            val speed by OrbitLink.pointerSpeed.collectAsState()
            Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Pointer speed", Modifier.width(110.dp))
                androidx.compose.material3.Slider(
                    value = speed, onValueChange = { OrbitLink.setPointerSpeed((it * 10).roundToInt() / 10f) },
                    valueRange = 0.4f..2f, modifier = Modifier.weight(1f),
                    colors = androidx.compose.material3.SliderDefaults.colors(thumbColor = Orbit.Text,  // as Volume on Home
                        activeTrackColor = Orbit.Text, inactiveTrackColor = Orbit.Line),
                )
                Text("${"%.1f".format(speed)}×", fontFamily = Orbit.Mono, modifier = Modifier.width(44.dp), textAlign = TextAlign.End)
            }
            Section("Phone features")
            PhoneFeatures(colors)
            ListItem(
                headlineContent = { Text("Forget this computer", color = Orbit.Bad) },
                supportingContent = { Text("You'll need to scan a new code to connect again") },
                leadingContent = { BadgeIcon(Icons.Rounded.LinkOff, Orbit.Bad) }, colors = colors,
                modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { OrbitLink.forget(); onDismiss() },
            )
        }
    }
}

fun Modifier.clickableRow(onClick: () -> Unit) = this.clickable(onClick = onClick)

/** Phones, tablets and computers paired with this phone directly (the core): pair more, or remove a lost one. */
@Composable
private fun MyDevices(colors: androidx.compose.material3.ListItemColors) {
    val all by Core.devices.collectAsState()
    val mine = all.filter { it.kind == "phone" || it.kind == "tablet" }  // computers are listed above, under Computers
    var pairing by remember { mutableStateOf(false) }
    var removing by remember { mutableStateOf<uniffi.orbit_core.Device?>(null) }
    Section("Phones and tablets")
    for (d in mine) ListItem(
        headlineContent = { Text(d.name) },
        supportingContent = { Text((if (d.online) "Connected" else "Not connected") + " · tap to remove") },
        leadingContent = { BadgeIcon(if (d.kind == "tablet") Icons.Rounded.TabletAndroid else Icons.Rounded.PhoneAndroid) },
        colors = colors, modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { removing = d },
    )
    ListItem(
        headlineContent = { Text("Pair a device") },
        supportingContent = { Text("Another phone, tablet or computer: show this phone's code, or scan theirs") },
        leadingContent = { BadgeIcon(Icons.Rounded.QrCodeScanner) }, colors = colors,
        modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { pairing = true },
    )
    val away by Core.away.collectAsState()
    ListItem(
        headlineContent = { Text("Away from home") },
        supportingContent = { Text("Reach your devices from other networks, if it's on there too. Goes through iroh's public servers: they can't read your data, but see your internet address") },
        leadingContent = { BadgeIcon(Icons.Rounded.Public) }, colors = colors,
        trailingContent = { TickSwitch(away) { Core.setAway(it) } },
    )
    if (pairing) PairDeviceSheet { pairing = false }
    removing?.let { d ->
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { removing = null },
            title = { Text("Remove ${d.name}?") },
            text = { Text("It's removed from all your devices and can't connect any more. Lost or sold it? This is the button.") },
            confirmButton = { TextButton(onClick = { Core.remove(d.id); removing = null }) { Text("Remove") } },
            dismissButton = { TextButton(onClick = { removing = null }) { Text("Keep") } },
            containerColor = Orbit.Surface,
        )
    }
}

/** The other computers this phone knows: switch with a tap, or add one by scanning its code. */
@Composable
private fun Computers(colors: androidx.compose.material3.ListItemColors) {
    val others by OrbitLink.computers.collectAsState()
    var busy by remember { mutableStateOf(false) }
    val scanner = androidx.activity.compose.rememberLauncherForActivityResult(ScanContract()) { r ->
        val info = r.contents?.let(PairInfo::parse) ?: return@rememberLauncherForActivityResult
        busy = true
        OrbitLink.pair(info) { _, msg -> busy = false; OrbitLink.toast.value = msg }
    }
    Section("Computers")
    for (c in others) ListItem(
        headlineContent = { Text(c.optString("name").ifEmpty { "Computer" }) },
        supportingContent = { Text("Tap to switch to it") },
        leadingContent = { BadgeIcon(Icons.Rounded.Laptop) }, colors = colors,
        modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { OrbitLink.switchTo(c.optString("fp")) },
    )
    ListItem(
        headlineContent = { Text(if (busy) "Pairing…" else "Add another computer") },
        supportingContent = { Text("Scan its code. This one stays paired; switch between them here or in the orbit menu") },
        leadingContent = { BadgeIcon(Icons.Rounded.QrCodeScanner) }, colors = colors,
        modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow {
            scanner.launch(ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setBeepEnabled(false)
                .setOrientationLocked(false).setPrompt("Point at the code in Orbit Link on the other computer"))
        },
    )
}

@Composable
private fun Section(title: String) = Text(
    title, style = MaterialTheme.typography.titleSmall, color = Orbit.Dim,
    modifier = Modifier.padding(start = 16.dp, top = 18.dp, bottom = 8.dp),
)

@Composable
private fun ThemePicker() {
    val ctx = LocalContext.current
    Choice(listOf("system" to "System", "light" to "Light", "dark" to "Dark"), Orbit.mode) { Orbit.setMode(ctx, it) }
}

/** One of a few, side by side. */
@Composable
private fun Choice(options: List<Pair<String, String>>, picked: String, pick: (String) -> Unit) {
    val haptic = rememberHaptic()
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp).clip(RoundedCornerShape(Orbit.Radius))
        .background(Orbit.SurfaceHigh).padding(4.dp)) {
        options.forEach { (id, label) ->
            val on = picked == id
            Box(
                Modifier.weight(1f).clip(RoundedCornerShape(Orbit.Radius - 4.dp))
                    .background(if (on) Orbit.Surface else androidx.compose.ui.graphics.Color.Transparent)
                    .clickable { if (!on) haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); pick(id) }.padding(vertical = 10.dp),
                contentAlignment = Alignment.Center,
            ) { Text(label, color = if (on) Orbit.Text else Orbit.Dim, style = MaterialTheme.typography.labelLarge) }
        }
    }
}

/** A switch that is felt. */
@Composable
private fun TickSwitch(on: Boolean, set: (Boolean) -> Unit) {
    val haptic = rememberHaptic()
    androidx.compose.material3.Switch(on, { set(it); haptic.performHapticFeedback(if (it) HapticFeedbackType.ToggleOn else HapticFeedbackType.ToggleOff) })
}

/** One row per permission Orbit needs to replace KDE Connect; each grants with one tap. */
@Composable
private fun PhoneFeatures(colors: androidx.compose.material3.ListItemColors) {
    val ctx = LocalContext.current
    val prefs = ctx.getSharedPreferences("orbit", android.content.Context.MODE_PRIVATE)
    var tick by remember { mutableIntStateOf(0) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { tick++; PhotoBackup.kick() }
    fun has(vararg p: String) = tick >= 0 && p.all { PhoneSide.granted(it) }
    val restricted = "If Android says the setting is restricted: App info → ⋮ → Allow restricted settings"

    @Composable
    fun Feature(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, sub: String, ok: Boolean, onClick: () -> Unit) =
        ListItem(
            headlineContent = { Text(title) },
            supportingContent = { Text(if (ok) "On" else sub, color = if (ok) Orbit.Ok else Orbit.Dim) },
            leadingContent = { BadgeIcon(icon) }, colors = colors,
            trailingContent = { if (!ok) Text("Allow", color = Orbit.Violet, style = MaterialTheme.typography.labelLarge) },
            modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { if (!ok) onClick() },
        )

    Feature(Icons.Rounded.Notifications, "Notifications on the computer", "Needs notification access. $restricted",
        tick >= 0 && PhoneSide.listenerEnabled()) {
        ctx.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
    }
    val control by ControlService.on.collectAsState()
    Feature(Icons.Rounded.TouchApp, "Control from the computer", "Use the computer's mouse and keyboard on this phone while you share its " +
        "screen. It does nothing at other times. Turn on Orbit Link in the list that opens. $restricted", control) {
        ctx.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
    }
    Feature(Icons.Rounded.Sms, "Text messages on the computer", "Read and send SMS, show contact names",
        has(Manifest.permission.READ_SMS, Manifest.permission.SEND_SMS, Manifest.permission.READ_CONTACTS)) {
        ask.launch(arrayOf(Manifest.permission.READ_SMS, Manifest.permission.SEND_SMS, Manifest.permission.RECEIVE_SMS,
            Manifest.permission.READ_CONTACTS))
    }
    Feature(Icons.Rounded.PhotoLibrary, "Photos on the computer", "Your newest photos and screenshots on the computer's Home",
        has(PhoneControls.PHOTOS)) {
        ask.launch(arrayOf(PhoneControls.PHOTOS))
    }
    val link by OrbitLink.state.collectAsState()
    if (link != LinkState.Unpaired) {
        val backup by PhotoBackup.status.collectAsState()
        val on = tick >= 0 && PhotoBackup.wanted()
        val media = if (android.os.Build.VERSION.SDK_INT >= 33) arrayOf(PhoneControls.PHOTOS, "android.permission.READ_MEDIA_VIDEO")
            else arrayOf(PhoneControls.PHOTOS)
        fun turn(v: Boolean) {
            PhotoBackup.set(v)
            if (v && !has(*media)) ask.launch(media)
            tick++
        }
        ListItem(
            headlineContent = { Text("Back up photos to this computer") },
            supportingContent = {
                Text(if (on) "On · ${backup.ifEmpty { "over Wi-Fi" }}" else "Camera photos and videos go to the computer's " +
                    "Pictures folder by themselves, over Wi-Fi. Your own copy, no cloud.", color = if (on) Orbit.Ok else Orbit.Dim)
            },
            leadingContent = { BadgeIcon(Icons.Rounded.Backup) }, colors = colors,
            trailingContent = { TickSwitch(on, ::turn) },
            modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { turn(!on) },
        )
    }
    Feature(Icons.Rounded.Call, "Calls on the computer", "Recent and missed calls, call back from the computer",
        has(Manifest.permission.READ_CALL_LOG, Manifest.permission.CALL_PHONE)) {
        ask.launch(arrayOf(Manifest.permission.READ_CALL_LOG, Manifest.permission.CALL_PHONE))
    }
    var shares by remember { mutableStateOf(Peers.shares(ctx)) }
    ListItem(
        headlineContent = { Text("Share with my other phones") },
        supportingContent = {
            Text("Your other phones on the same computer may read and send this phone's texts, see its calls, " +
                "photos and files. Ringing it and sending it files or links works either way.", color = Orbit.Dim)
        },
        leadingContent = { BadgeIcon(Icons.Rounded.PhoneAndroid) }, colors = colors,
        trailingContent = { TickSwitch(shares) { shares = it; Peers.setShares(ctx, it) } },
        modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { shares = !shares; Peers.setShares(ctx, shares) },
    )
    Feature(Icons.Rounded.SignalCellularAlt, "Network type", "Show LTE / 5G on the computer", has(Manifest.permission.READ_PHONE_STATE)) {
        ask.launch(arrayOf(Manifest.permission.READ_PHONE_STATE))
    }
    Feature(Icons.Rounded.NotificationsActive, "Alerts from the computer", "Battery warnings, received files, find my phone",
        android.os.Build.VERSION.SDK_INT < 33 || has(Manifest.permission.POST_NOTIFICATIONS)) {  // a runtime permission only from 13
        ask.launch(arrayOf(Manifest.permission.POST_NOTIFICATIONS))
    }
    var bg by remember { mutableStateOf(LinkService.enabled(ctx)) }
    ListItem(
        headlineContent = { Text("Stay connected in the background") },
        supportingContent = { Text("Needed for notifications, messages and find my phone while Orbit Link is closed") },
        leadingContent = { BadgeIcon(Icons.Rounded.Sync) }, colors = colors,
        trailingContent = {
            TickSwitch(bg) {
                bg = it
                prefs.edit().putBoolean("background", it).apply()
                if (it) LinkService.start(ctx) else LinkService.stop(ctx)
            }
        },
    )
    var clip by remember { mutableStateOf(prefs.getBoolean("clip_auto", true)) }
    ListItem(
        headlineContent = { Text("Share clipboard") },
        supportingContent = { Text("Send what you copied to the computer when you open Orbit Link") },
        leadingContent = { BadgeIcon(Icons.Rounded.ContentPaste) }, colors = colors,
        trailingContent = { TickSwitch(clip) { clip = it; prefs.edit().putBoolean("clip_auto", it).apply() } },
    )
    ListItem(
        headlineContent = { Text("Send clipboard without opening the app") },
        supportingContent = {
            Text("Android lets an app read what you copied only while it is on screen. Copy, pull down Quick Settings and tap " +
                "Send clipboard." + if (android.os.Build.VERSION.SDK_INT >= 33) " Tap here to add that tile." else " Add it with the pencil there.")
        },
        leadingContent = { BadgeIcon(Icons.Rounded.ContentPaste) }, colors = colors,
        modifier = Modifier.clip(RoundedCornerShape(16.dp)).clickableRow { ClipTile.add(ctx) },
    )
}
