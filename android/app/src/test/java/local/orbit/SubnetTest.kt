package local.orbit

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SubnetTest {
    private fun ip(s: String) = s.split(".").map { it.toInt().toByte() }.toByteArray()

    @Test fun sameSubnet() {
        assertTrue(inPrefix(ip("192.168.43.1"), ip("192.168.43.77"), 24))
        assertTrue(inPrefix(ip("10.42.0.1"), ip("10.42.0.200"), 24))
        assertTrue(inPrefix(ip("172.20.10.1"), ip("172.20.10.14"), 28))
    }

    @Test fun otherSubnetOrFamily() {
        assertFalse(inPrefix(ip("192.168.43.1"), ip("192.168.1.20"), 24))
        assertFalse(inPrefix(ip("172.20.10.1"), ip("172.20.10.17"), 28))
        assertFalse(inPrefix(ip("10.0.0.1"), ByteArray(16), 8))
    }
}
