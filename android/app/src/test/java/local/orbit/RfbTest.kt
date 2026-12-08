package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

class RfbTest {
    private fun cp(r: Int, g: Int, b: Int) = byteArrayOf(b.toByte(), g.toByte(), r.toByte())
    private fun argb(r: Int, g: Int, b: Int) = (0xff shl 24) or (r shl 16) or (g shl 8) or b

    @Test fun solidTile() {
        val px = IntArray(4 * 3)
        ZrleTiles(byteArrayOf(1) + cp(10, 20, 30), 4).decode(px, 4, 0, 0, 4, 3)
        assert(px.all { it == argb(10, 20, 30) })
    }

    @Test fun packedPaletteTile() {
        // 2 colours, 1 bit per pixel, rows padded to a byte: row0 = 1010, row1 = 0101
        val d = byteArrayOf(2) + cp(255, 0, 0) + cp(0, 0, 255) + byteArrayOf(0b10100000.toByte(), 0b01010000)
        val px = IntArray(8)
        ZrleTiles(d, d.size).decode(px, 4, 0, 0, 4, 2)
        val red = argb(255, 0, 0); val blue = argb(0, 0, 255)
        assertEquals(listOf(blue, red, blue, red, red, blue, red, blue), px.toList())
    }

    @Test fun plainRleTile() {
        // 5 green then 1 white in a 3x2 tile; run lengths are stored minus one
        val d = byteArrayOf(128.toByte()) + cp(0, 255, 0) + byteArrayOf(4) + cp(255, 255, 255) + byteArrayOf(0)
        val px = IntArray(6)
        ZrleTiles(d, d.size).decode(px, 3, 0, 0, 3, 2)
        assertEquals(List(5) { argb(0, 255, 0) } + argb(255, 255, 255), px.toList())
    }

    @Test fun paletteRleTile() {
        val d = byteArrayOf((128 + 2).toByte()) + cp(1, 2, 3) + cp(4, 5, 6) + byteArrayOf(0x81.toByte(), 2, 0)
        val px = IntArray(4)
        ZrleTiles(d, d.size).decode(px, 4, 0, 0, 4, 1)
        assertEquals(listOf(argb(4, 5, 6), argb(4, 5, 6), argb(4, 5, 6), argb(1, 2, 3)), px.toList())
    }

    @Test fun keysyms() {
        assertEquals(Rfb.ENTER, Rfb.keysym('\n'.code))
        assertEquals('a'.code, Rfb.keysym('a'.code))
        assertEquals(0x010009A4, Rfb.keysym(0x09A4)) // Bengali letter
    }

    /** Against the real wayvnc: ORBIT_VNC=host:port:user:password ORBIT_VNC_PNG=/path.png */
    @Test fun liveScreen() {
        val spec = System.getenv("ORBIT_VNC") ?: ""
        assumeTrue("set ORBIT_VNC to run", spec.isNotEmpty())
        val (host, port, user, pass) = spec.split(":", limit = 4)
        val trustAll = object : X509TrustManager { // test only, on the laptop itself
            override fun checkClientTrusted(c: Array<X509Certificate>, a: String) {}
            override fun checkServerTrusted(c: Array<X509Certificate>, a: String) {}
            override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
        }
        val tls = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trustAll), null) }
        val rfb = Rfb(host, port.toInt(), user, pass, tls)
        rfb.connect()
        var updates = 0
        val t = Thread {
            rfb.run(object : Rfb.Listener {
                override fun resized(w: Int, h: Int) {}
                override fun updated(x: Int, y: Int, w: Int, h: Int) { updates++ }
                override fun done() {}
            })
        }
        t.start()
        Thread.sleep(3000)
        rfb.pointer(0, 10, 10)
        rfb.close()
        t.join(3000)
        println("screen ${rfb.width}x${rfb.height} '${rfb.name}' updates=$updates")
        assert(updates > 0)
        System.getenv("ORBIT_VNC_PNG")?.let { path ->
            val img = java.awt.image.BufferedImage(rfb.width, rfb.height, java.awt.image.BufferedImage.TYPE_INT_RGB)
            img.setRGB(0, 0, rfb.width, rfb.height, rfb.pixels, 0, rfb.width)
            javax.imageio.ImageIO.write(img, "png", java.io.File(path))
        }
    }
}
