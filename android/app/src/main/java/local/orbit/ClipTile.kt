package local.orbit

import android.annotation.SuppressLint
import android.app.Activity
import android.app.PendingIntent
import android.app.StatusBarManager
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.widget.Toast
import kotlinx.coroutines.delay
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** The "Send clipboard" tile in Quick Settings. Android lets only the app on screen read the clipboard, so the tile
 *  puts an unseen screen in front for that moment. */
class ClipTile : TileService() {
    override fun onStartListening() {
        qsTile?.run { state = Tile.STATE_INACTIVE; updateTile() }
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")  // the only way before Android 14
    override fun onClick() {
        val i = Intent(this, ClipSendActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        fun open() {
            if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_IMMUTABLE))
            else @Suppress("DEPRECATION") startActivityAndCollapse(i)
        }
        if (isLocked) unlockAndRun { open() } else open()
    }

    companion object {
        /** Asks Android to put the tile in Quick Settings (Android 13 on; before that the user drags it there). */
        fun add(ctx: Context) {
            if (Build.VERSION.SDK_INT < 33) return
            ctx.getSystemService(StatusBarManager::class.java).requestAddTileService(ComponentName(ctx, ClipTile::class.java),
                "Send clipboard", Icon.createWithResource(ctx, R.drawable.ic_stat_orbit), ctx.mainExecutor) { r ->
                if (r == StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ALREADY_ADDED) OrbitLink.toast.value = "The tile is already in Quick Settings"
            }
        }
    }
}

/** Reads the clipboard once it has the focus, sends it to the computer and leaves. */
class ClipSendActivity : Activity() {
    private var done = false

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus || done) return
        done = true
        Core.init(this); OrbitLink.init(this); PhoneSide.init(this)
        val text = runCatching {
            getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()
        }.getOrNull()
        val app = applicationContext
        fun say(s: String) = Toast.makeText(app, s, Toast.LENGTH_SHORT).show()
        if (text.isNullOrBlank()) { say("Nothing to send: copy some text first"); finish(); return }
        if (OrbitLink.state.value == LinkState.Unpaired) { say("Pair Orbit Link with a computer first"); finish(); return }
        OrbitLink.connect()  // nothing happens if it already is
        CoroutineScope(Dispatchers.Main).launch {
            val up = withTimeoutOrNull(6_000) { OrbitLink.state.first { it == LinkState.Online } } != null
            // not PhoneSide.offerClipboard: that skips what it sent before, and a tap means "send it now"
            if (up) PhoneSide.sendClip(text)
            say(if (up) "Copied to the computer's clipboard" else "Couldn't reach the computer")
            finish()
            delay(500)  // it has to go out first
            if (!OrbitLink.foreground) OrbitLink.onForeground(false)
        }
    }
}
