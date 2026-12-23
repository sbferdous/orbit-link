package local.orbit

import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import java.util.zip.Inflater
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket

/**
 * A small VNC (RFB 3.8) client for the laptop's second screen, so no other app is needed.
 * Speaks exactly what Orbit's wayvnc offers: VeNCrypt X509Plain (TLS with the pinned Orbit certificate,
 * then user + password), ZRLE / CopyRect / Raw pixels, and DesktopSize when the laptop resizes the screen.
 * Plain Kotlin (no Android types) so it can be tested on the laptop against the real wayvnc.
 */
class Rfb(
    private val host: String, private val port: Int,
    private val user: String, private val password: String,
    private val tls: SSLContext,
) {
    interface Listener {
        fun resized(w: Int, h: Int)
        fun updated(x: Int, y: Int, w: Int, h: Int)
        fun done()
    }

    var width = 0; private set
    var height = 0; private set
    @Volatile var pixels = IntArray(0); private set
    var name = ""; private set
    private lateinit var inp: DataInputStream
    private lateinit var out: DataOutputStream
    private var sock: Socket? = null
    private val inflater = Inflater()
    private var zbuf = ByteArray(1 shl 16)
    @Volatile private var closed = false

    /** Handshake; throws IOException with a readable message when the laptop refuses. */
    fun connect() {
        val raw = Socket()
        raw.connect(InetSocketAddress(host, port), 5000)
        raw.soTimeout = 15_000
        raw.tcpNoDelay = true
        sock = raw
        var i = DataInputStream(BufferedInputStream(raw.getInputStream()))
        var o = DataOutputStream(BufferedOutputStream(raw.getOutputStream()))
        val ver = ByteArray(12).also { i.readFully(it) }
        if (!String(ver).startsWith("RFB 003.")) throw IOException("Not a VNC server")
        o.write("RFB 003.008\n".toByteArray()); o.flush()
        val n = i.readUnsignedByte()
        if (n == 0) throw IOException(reason(i))
        val types = ByteArray(n).also { i.readFully(it) }.map { it.toInt() and 0xff }
        if (19 !in types) throw IOException("The computer's screen sharing doesn't offer encryption")
        o.writeByte(19); o.flush()
        i.readUnsignedByte(); i.readUnsignedByte() // VeNCrypt 0.2
        o.writeByte(0); o.writeByte(2); o.flush()
        if (i.readUnsignedByte() != 0) throw IOException("VeNCrypt version refused")
        val k = i.readUnsignedByte()
        val subs = (0 until k).map { i.readInt() }
        if (262 !in subs) throw IOException("The computer doesn't offer certificate login")
        o.writeInt(262); o.flush()
        if (i.readUnsignedByte() != 1) throw IOException("Certificate login refused")
        val s = tls.socketFactory.createSocket(raw, host, port, true) as SSLSocket
        s.startHandshake() // the pinned trust manager rejects any certificate but Orbit's
        sock = s
        i = DataInputStream(BufferedInputStream(s.inputStream, 1 shl 16))
        o = DataOutputStream(BufferedOutputStream(s.outputStream))
        val u = user.toByteArray(); val p = password.toByteArray()
        o.writeInt(u.size); o.writeInt(p.size); o.write(u); o.write(p); o.flush()
        if (i.readInt() != 0) throw IOException("The computer refused the password; turn the second screen off and on")
        o.writeByte(1); o.flush() // shared
        width = i.readUnsignedShort(); height = i.readUnsignedShort()
        i.skipBytes(16)
        name = String(ByteArray(i.readInt()).also { i.readFully(it) })
        pixels = IntArray(width * height)
        // 32-bit little-endian true colour, red at bit 16: each pixel reads straight into an ARGB int
        o.writeByte(0); o.write(ByteArray(3))
        o.writeByte(32); o.writeByte(24); o.writeByte(0); o.writeByte(1)
        o.writeShort(255); o.writeShort(255); o.writeShort(255)
        o.writeByte(16); o.writeByte(8); o.writeByte(0); o.write(ByteArray(3))
        val encs = intArrayOf(16, 1, 0, -223) // ZRLE, CopyRect, Raw, DesktopSize
        o.writeByte(2); o.writeByte(0); o.writeShort(encs.size); encs.forEach { o.writeInt(it) }
        o.flush()
        inp = i; out = o
        s.soTimeout = 0
        request(false)
    }

    private fun reason(i: DataInputStream) = String(ByteArray(i.readInt()).also { i.readFully(it) })

    fun request(incremental: Boolean) = send {
        writeByte(3); writeByte(if (incremental) 1 else 0)
        writeShort(0); writeShort(0); writeShort(width); writeShort(height)
    }

    /** buttons: 1 left, 2 middle, 4 right, 8 wheel up, 16 wheel down. */
    fun pointer(buttons: Int, x: Int, y: Int) = send {
        writeByte(5); writeByte(buttons)
        writeShort(x.coerceIn(0, maxOf(0, width - 1))); writeShort(y.coerceIn(0, maxOf(0, height - 1)))
    }

    fun key(keysym: Int, down: Boolean) = send {
        writeByte(4); writeByte(if (down) 1 else 0); writeShort(0); writeInt(keysym)
    }

    fun tap(keysym: Int) { key(keysym, true); key(keysym, false) }

    private fun send(block: DataOutputStream.() -> Unit) {
        if (closed || !::out.isInitialized) return
        try {
            synchronized(out) { out.block(); out.flush() }
        } catch (_: IOException) { close() }
    }

    /** Reads server messages until the connection ends; call on its own thread after connect(). */
    fun run(l: Listener) {
        try {
            while (!closed) {
                when (val t = inp.readUnsignedByte()) {
                    0 -> { update(l); request(true) }
                    1 -> { inp.skipBytes(3); val n = inp.readUnsignedShort(); inp.skipBytes(n * 6) }
                    2 -> Unit // bell
                    3 -> { inp.skipBytes(3); val n = inp.readInt(); if (n > 0) inp.skipBytes(n) else inp.skipBytes(-n) }
                    else -> throw IOException("Unexpected message $t")
                }
            }
        } catch (_: Exception) { // a dropped link or garbled data: end cleanly, the viewer offers to reconnect
        } finally {
            close()
            l.done()
        }
    }

    private fun update(l: Listener) {
        inp.skipBytes(1)
        val n = inp.readUnsignedShort()
        repeat(n) {
            val x = inp.readUnsignedShort(); val y = inp.readUnsignedShort()
            val w = inp.readUnsignedShort(); val h = inp.readUnsignedShort()
            when (val enc = inp.readInt()) {
                0 -> raw(x, y, w, h)
                1 -> copy(x, y, w, h, inp.readUnsignedShort(), inp.readUnsignedShort())
                16 -> zrle(x, y, w, h)
                -223 -> { width = w; height = h; pixels = IntArray(w * h); l.resized(w, h); return }
                else -> throw IOException("Unsupported encoding $enc")
            }
            l.updated(x, y, w, h)
        }
    }

    private fun raw(x: Int, y: Int, w: Int, h: Int) {
        val row = ByteArray(w * 4)
        for (r in 0 until h) {
            inp.readFully(row)
            val base = (y + r) * width + x
            for (c in 0 until w) {
                val b = c * 4
                pixels[base + c] = argb(row[b], row[b + 1], row[b + 2])
            }
        }
    }

    private fun copy(x: Int, y: Int, w: Int, h: Int, sx: Int, sy: Int) {
        val tmp = IntArray(w * h)
        for (r in 0 until h) System.arraycopy(pixels, (sy + r) * width + sx, tmp, r * w, w)
        for (r in 0 until h) System.arraycopy(tmp, r * w, pixels, (y + r) * width + x, w)
    }

    private fun zrle(x: Int, y: Int, w: Int, h: Int) {
        val len = inp.readInt()
        val comp = ByteArray(len).also { inp.readFully(it) }
        inflater.setInput(comp)
        var size = 0
        while (true) {
            if (size == zbuf.size) zbuf = zbuf.copyOf(zbuf.size * 2)
            val got = inflater.inflate(zbuf, size, zbuf.size - size)
            size += got
            if (got == 0 && (inflater.needsInput() || inflater.finished())) break
        }
        ZrleTiles(zbuf, size).decode(pixels, width, x, y, w, h)
    }

    fun close() {
        closed = true
        runCatching { sock?.close() }
    }

    companion object {
        fun argb(b: Byte, g: Byte, r: Byte) =
            (0xff shl 24) or ((r.toInt() and 0xff) shl 16) or ((g.toInt() and 0xff) shl 8) or (b.toInt() and 0xff)

        // X11 keysyms for the keys a terminal needs
        const val ESC = 0xff1b; const val TAB = 0xff09; const val ENTER = 0xff0d; const val BACKSPACE = 0xff08
        const val LEFT = 0xff51; const val UP = 0xff52; const val RIGHT = 0xff53; const val DOWN = 0xff54
        const val PGUP = 0xff55; const val PGDN = 0xff56; const val HOME = 0xff50; const val END = 0xff57
        const val CTRL = 0xffe3; const val ALT = 0xffe9; const val DELETE = 0xffff

        /** A typed character -> its keysym (Latin-1 as is, everything else as Unicode keysym). */
        fun keysym(c: Int) = when (c) {
            '\n'.code, '\r'.code -> ENTER
            '\t'.code -> TAB
            8 -> BACKSPACE
            in 0x20..0xff -> c
            else -> 0x01000000 or c
        }
    }
}

/** ZRLE tile data (already inflated) -> pixels. CPIXELs are 3 bytes (b, g, r) for Orbit's 32-bit format. */
class ZrleTiles(private val d: ByteArray, private val end: Int) {
    private var p = 0
    private fun u8(): Int { if (p >= end) throw java.io.IOException("ZRLE data ended early"); return d[p++].toInt() and 0xff }
    private fun cpixel(): Int { val v = Rfb.argb(d[p], d[p + 1], d[p + 2]); p += 3; return v }
    private fun runLength(): Int { var n = 1; while (true) { val b = u8(); n += b; if (b != 255) return n } }

    fun decode(px: IntArray, stride: Int, x0: Int, y0: Int, w: Int, h: Int) {
        val pal = IntArray(128)
        var ty = 0
        while (ty < h) {
            val th = minOf(64, h - ty)
            var tx = 0
            while (tx < w) {
                val tw = minOf(64, w - tx)
                val base = (y0 + ty) * stride + x0 + tx
                val sub = u8()
                when {
                    sub == 0 -> for (r in 0 until th) for (c in 0 until tw) px[base + r * stride + c] = cpixel()
                    sub == 1 -> { val v = cpixel(); for (r in 0 until th) java.util.Arrays.fill(px, base + r * stride, base + r * stride + tw, v) }
                    sub in 2..16 -> {
                        for (k in 0 until sub) pal[k] = cpixel()
                        val bits = if (sub == 2) 1 else if (sub <= 4) 2 else 4
                        val mask = (1 shl bits) - 1
                        for (r in 0 until th) {
                            var byte = 0; var left = 0
                            for (c in 0 until tw) {
                                if (left == 0) { byte = u8(); left = 8 }
                                left -= bits
                                px[base + r * stride + c] = pal[(byte shr left) and mask]
                            }
                        }
                    }
                    sub == 128 -> fill(px, stride, base, tw, th) { cpixel() to runLength() }
                    sub >= 130 -> {
                        val n = sub - 128
                        for (k in 0 until n) pal[k] = cpixel()
                        fill(px, stride, base, tw, th) {
                            val idx = u8()
                            if (idx and 128 != 0) pal[idx and 127] to runLength() else pal[idx] to 1
                        }
                    }
                    else -> throw java.io.IOException("Bad ZRLE subencoding $sub")
                }
                tx += 64
            }
            ty += 64
        }
    }

    private inline fun fill(px: IntArray, stride: Int, base: Int, tw: Int, th: Int, next: () -> Pair<Int, Int>) {
        var i = 0
        val total = tw * th
        while (i < total) {
            val (v, n) = next()
            repeat(minOf(n, total - i)) { px[base + (i / tw) * stride + i % tw] = v; i++ }
        }
    }
}
