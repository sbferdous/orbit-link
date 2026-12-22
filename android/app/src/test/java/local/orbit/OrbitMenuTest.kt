package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI

class OrbitMenuTest {
    @Test fun phonesAreDrawnInTheirOwnDesign() {  // the same answers as desktop/phones.py's selftest
        assertEquals("island", PhoneDesign.of("Apple", "iPhone 15 Pro").cut)
        assertEquals("island", PhoneDesign.of("Apple", "iPhone15,2").cut)
        assertEquals("notch", PhoneDesign.of("Apple", "iPhone14,7").cut)
        assertEquals("notch", PhoneDesign.of("Apple", "iPhone 14 Plus").cut)
        assertEquals("notch", PhoneDesign.of("Apple", "iPhone 16e").cut)
        assertTrue(PhoneDesign.of("Apple", "iPhone SE").home && PhoneDesign.of("Apple", "iPhone14,6").home)
        assertEquals(.16f, PhoneDesign.of("", "Google Pixel 8").corner)
        assertEquals(.05f, PhoneDesign.of("samsung", "SM-S928B").corner)
        assertEquals(.12f, PhoneDesign.of("samsung", "SM-S921B").corner)
        assertEquals("waterdrop", PhoneDesign.of("samsung", "SM-A057F").cut)
        assertEquals("hole", PhoneDesign.of("samsung", "SM-A556B").cut)
        assertTrue(PhoneDesign.of("motorola", "motorola edge 50 pro").corner > PhoneDesign.of("motorola", "moto g84 5G").corner)
        assertEquals("hole-left", PhoneDesign.of("OnePlus", "CPH2581").cut)
        assertEquals("hole", PhoneDesign.of("OnePlus", "CPH2653").cut)
        assertEquals("hole-left", PhoneDesign.of("Nothing", "A063").cut)
    }

    @Test fun anAlarmRingsAtTheNextTimeTheClockShowsIt() {
        val c = java.util.Calendar.getInstance().apply { set(2026, 11, 22, 10, 0, 0); set(java.util.Calendar.MILLISECOND, 0) }
        val now = c.timeInMillis
        assertEquals(now + 90 * 60_000L, Clock.nextAt(now, 11, 30))  // later today
        assertEquals(now + 24 * 3_600_000L, Clock.nextAt(now, 10, 0))  // the same minute: tomorrow
        assertEquals(now + 23 * 3_600_000L, Clock.nextAt(now, 9, 0))
    }

    @Test fun springSettlesWithASmallOvershoot() {
        val s = Spring(0f, 1f, 0.0)
        assertEquals(0f, s.value(-1.0))
        assertEquals(1f, s.value(3.0), 1e-3f)
        assertTrue((0..100).maxOf { s.value(it / 100.0) } > 1f)
    }

    @Test fun facingPutsThatPlanetInFrontAndStraightAhead() {
        for (th in listOf(0.0, 1.0, 4.0)) {
            val near = view(th, 3.0, facing(th), CAM_PITCH)
            assertEquals(0.0, near[0], 1e-9)
            for (k in 0 until 63) assertTrue(near[2] <= view(th + k / 10.0, 3.0, facing(th), CAM_PITCH)[2] + 1e-9)
        }
    }

    @Test fun innerPlanetsAreFaster() {
        assertTrue(orbitSpeed(0) > orbitSpeed(1) && orbitSpeed(1) > orbitSpeed(4))
        assertEquals(2 * PI, orbitSpeed(0) * YEAR, 1e-9)
    }
}
