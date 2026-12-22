package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Test

class LyricsTest {
    @Test fun timedLinesAreReadInOrder() {  // the same cases as desktop/player.py's selftest
        val lines = Lyrics.parse("[00:01.00] one\n[ar: someone]\n[00:03.5]two\n[00:10.00][01:02.25] three\nno time")
        assertEquals(listOf(1000L to "one", 3500L to "two", 10000L to "three", 62250L to "three"), lines)
        assertEquals(listOf(-1, 0, 0, 1, 3), listOf(0L, 1000L, 3499L, 3500L, 99999L).map { Lyrics.lineAt(lines, it) })
        assertEquals(-1, Lyrics.lineAt(emptyList(), 5))
    }
}
