package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneControlsTest {
    @Test fun wifiListOnePerNameStrongestFirst() {
        val seen = listOf(Net("Home", -70, true, true), Net("Cafe", -50, false, false), Net("Home", -40, true, true),
            Net("", -30, false, false), Net("\u0000\u0000", -35, false, false))  // hidden networks
        assertEquals(listOf(Net("Home", -40, true, true), Net("Cafe", -50, false, false)), wifiList(seen))
        assertEquals(12, wifiList((1..20).map { Net("n$it", -it, true, false) }).size)
        assertEquals("n1", wifiList((1..20).map { Net("n$it", -it, true, false) }).first().ssid)
    }

    @Test fun signalBarsAndPasswords() {
        assertEquals(listOf(4, 3, 2, 1, 0), listOf(-50, -60, -70, -80, -95).map(::bars))
        assertTrue(secured("[WPA2-PSK-CCMP][RSN-PSK-CCMP][ESS]"))
        assertTrue(secured("[RSN-SAE-CCMP][ESS]"))
        assertFalse(secured("[ESS]"))
        assertFalse(secured("[RSN-OWE-CCMP][ESS]"))  // Enhanced Open: no password
    }

    @Test fun oldDownloadsAndInstallers() {
        val now = 2_000_000_000L
        assertTrue(staleDownload("Game.APK", now - 60, now))  // an installer, however new
        assertTrue(staleDownload("tax.pdf", now - 366L * 86400, now))
        assertFalse(staleDownload("tax.pdf", now - 300L * 86400, now))
    }
}
