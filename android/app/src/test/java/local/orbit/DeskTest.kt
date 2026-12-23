package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.math.PI

class DeskTest {
    @Test fun timeInWords() {
        assertEquals("It’s *half* past *ten*", spoken(10, 30))
        assertEquals("It’s nearly *quarter* to *one*", spoken(12, 43))
        assertEquals("It’s nearly *twelve* o’clock", spoken(23, 58))
        assertEquals("It’s just gone *three* o’clock", spoken(15, 2))
        for (h in 0..23) for (m in 0..59) assertFalse(spoken(h, m).contains("null"))
    }

    @Test fun sunrise() {
        val zones = sequenceOf("Asia/Dhaka 23.7 90.4", "Europe/London 51.5 -0.1")
        val (lat, lon) = zonePlace(zones, "Asia/Dhaka")!!
        val (up, down) = sunTimes(ZonedDateTime.of(2026, 12, 23, 12, 0, 0, 0, ZoneId.of("Asia/Dhaka")), lat, lon)!!
        assertEquals(6.62, up, .08); assertEquals(17.27, down, .08)  // 6:37 and 17:16
        assertNull(sunTimes(ZonedDateTime.of(2026, 12, 23, 12, 0, 0, 0, ZoneId.of("UTC")), 78.2, 15.6))  // polar night
        assertNull(zonePlace(zones, "Mars/Base"))
    }

    @Test fun banglaDigits() = assertEquals("১০:০৭", bangla("10:07"))

    @Test fun nightHasAGap() {
        assertTrue(nightNow(1f, false)); assertFalse(nightNow(5f, false)); assertTrue(nightNow(5f, true)); assertFalse(nightNow(9f, true))
    }

    @Test fun knobGoesTheShortWay() {
        assertEquals(100 / 270f * 90, knobTurn(0f, (PI / 2).toFloat()), .1f)
        assertTrue(knobTurn(3.1f, -3.1f) in 0f..4f)  // over the seam, not all the way back
    }
}
