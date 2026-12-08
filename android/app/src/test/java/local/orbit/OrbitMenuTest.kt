package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI

class OrbitMenuTest {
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
