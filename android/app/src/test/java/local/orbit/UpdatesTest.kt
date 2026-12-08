package local.orbit

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdatesTest {
    @Test fun compares_versions() {
        assertTrue(Updates.newer("v0.1.2", "0.1.1"))
        assertTrue(Updates.newer("0.1.10", "0.1.9"))
        assertTrue(Updates.newer("v1.0", "0.9.9"))
        assertFalse(Updates.newer("v0.1.1", "0.1.1"))
        assertFalse(Updates.newer("v0.1.0", "0.1.1"))
        assertFalse(Updates.newer("v0.1.1-rc1", "0.1.1"))
    }
}
