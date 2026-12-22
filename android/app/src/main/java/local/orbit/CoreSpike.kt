package local.orbit

import android.content.Context
import android.content.Intent
import android.util.Log
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import uniffi.orbit_core.OrbitNode
import uniffi.orbit_core.startNode

/** Step-0 proof of the Rust core, debug builds only (called from MainActivity.testPair):
 *  `--ez core_listen true` logs this device's id; `--es core_ping <id>` pings another device by id.
 *  Read with `adb logcat -s OrbitCore`. */
object CoreSpike {
    private const val TAG = "OrbitCore"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var node: OrbitNode? = null

    fun handle(ctx: Context, i: Intent?) {
        val listen = i?.getBooleanExtra("core_listen", false) == true
        val target = i?.getStringExtra("core_ping")
        if (!listen && target == null) return
        scope.launch {
            runCatching {
                val t = System.currentTimeMillis()
                val n = node ?: startNode(File(ctx.filesDir, "core").path).also { node = it }
                Log.i(TAG, "id ${n.id()} (start ${System.currentTimeMillis() - t} ms)")
                if (listen) Log.i(TAG, "online ${n.online(15u)}")
                target?.let { id ->
                    for (p in n.ping(id, 5u)) Log.i(TAG, "connect ${p.connectMs} ms, ping ${p.ms} ms, ${if (p.direct) "direct" else "relay"}")
                }
            }.onFailure { Log.e(TAG, "failed: $it") }
        }
    }
}
