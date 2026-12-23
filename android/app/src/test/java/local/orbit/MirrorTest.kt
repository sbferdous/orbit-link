package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MirrorTest {
    @Test fun skipsToTheNextCompletePicture() {
        val g = FrameGate(100)
        assertTrue(g.pass(key = false, queued = 100))
        assertFalse(g.pass(key = false, queued = 101))
        assertFalse(g.pass(key = false, queued = 0))  // caught up, but this picture builds on a skipped one
        assertFalse(g.pass(key = true, queued = 500))
        assertTrue(g.pass(key = true, queued = 0))
        assertTrue(g.pass(key = false, queued = 0))
    }

    @Test fun noticesAnEncoderThatCantKeepUp() {
        val l = Lag()
        repeat(7) { assertFalse(l.behind(400)) }
        assertFalse(l.behind(40))  // a short hiccup doesn't count
        repeat(7) { assertFalse(l.behind(400)) }
        assertTrue(l.behind(400))
        repeat(20) { assertFalse(l.behind(9_000_000)) }
    }

    @Test fun backspaceDeletesWhatWasJustTyped() {
        var t = 0L
        val ty = Typed { t }
        listOf("b", "a", "t", "😀").forEach(ty::remember)
        assertEquals(2, ty.takeLast())  // the emoji is two chars
        assertEquals(1, ty.takeLast())
        t += 4000
        assertEquals(null, ty.takeLast())  // too long ago: read the field instead
        ty.remember("x"); ty.clear()
        assertEquals(null, ty.takeLast())
    }

    @Test fun fitsTheScreen() {
        assertEquals(720 to 1600, fit(1080, 2400, 1600))
        assertEquals(1600 to 720, fit(2400, 1080, 1600))
        assertEquals(1080 to 2400, fit(1080, 2400, 3840))  // never enlarged
    }

    @Test fun editsAtTheCursor() {
        assertEquals("abXc" to 3, edit("abc", 2, 2, "X", false))
        assertEquals("ac" to 1, edit("abc", 2, 2, "", true))
        assertEquals("c" to 0, edit("abc", 0, 2, "", true))
        assertEquals("" to 0, edit("😀", 2, 2, "", true))  // a whole emoji, not half of one
        assertEquals("abc" to 0, edit("abc", 0, 0, "", true))
    }
}

class CameraTest {
    @org.junit.Test fun standsUpright() {  // the usual sensors: back 90, front 270
        val eq = { a: Int, b: Int -> org.junit.Assert.assertEquals(a, b) }
        eq(90, upright(90, 0, false)); eq(0, upright(90, 90, false)); eq(180, upright(90, 270, false))
        eq(270, upright(270, 0, true)); eq(0, upright(270, 90, true)); eq(180, upright(270, 270, true))
    }

    @org.junit.Test fun picksWide() {
        val s = listOf(1920 to 1080, 1440 to 1080, 1280 to 720, 960 to 720, 640 to 480)
        org.junit.Assert.assertEquals(1280 to 720, cameraSize(s, 1280))
        org.junit.Assert.assertEquals(1920 to 1080, cameraSize(s, 1920))
        org.junit.Assert.assertEquals(640 to 480, cameraSize(s, 640))
    }
}
