package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class HomeTest {
    @Test fun shortcutsKeepTheUsersOrderAndDropGoneOnes() {
        val known = listOf("lock", "sleep", "pen", "mine")
        assertEquals(listOf("pen", "lock") to listOf("sleep", "mine"), shortcutOrder("pen,gone,lock,pen", known))
        assertEquals(listOf("lock", "sleep", "pen"), shortcutOrder(null, known).first)  // the starting set, without your own commands
        assertEquals(emptyList<String>(), shortcutOrder("", known).first)               // everything taken out stays out
        assertEquals(2, shortcutOrder("lock,sleep,pen", known, max = 2).first.size)
    }

    @Test fun draggedButtonLandsInTheCellUnderTheFinger() {
        assertEquals(0, cellAt(-20f, -5f, 100f, 80f, 4, 10)); assertEquals(6, cellAt(250f, 90f, 100f, 80f, 4, 10))
        assertEquals(9, cellAt(390f, 900f, 100f, 80f, 4, 10)); assertEquals(3, cellAt(5000f, 10f, 100f, 80f, 4, 10))
    }

    @Test fun waveSwellsRoundTheFingerOnly() {
        val rest = waveGoal(20, 44, .5f, 0f, 0f)
        assertEquals(.40f, rest, 1e-4f); assertEquals(.26f, waveGoal(40, 44, .5f, 0f, 0f), 1e-4f)
        assertTrue(waveGoal(21, 44, .5f, 1f, 0f) > .9f); assertEquals(.40f, waveGoal(0, 44, .5f, 1f, 0f), 1e-3f)
    }

    @Test fun coloursStayReadable() {
        val white = IntArray(64) { -1 }; val vivid = IntArray(64) { 0xFFFF2200.toInt() }
        for (px in listOf(white, vivid, IntArray(64) { 0xFF000000.toInt() })) {
            washColours(px, 8, true).forEach { assertTrue(maxOf(it.red, it.green, it.blue) <= .51f) }     // dark enough for light text
            washColours(px, 8, false).forEach { assertTrue(minOf(it.red, it.green, it.blue) >= .5f) }     // light enough for dark text
        }
        assertEquals(3, washColours(vivid, 8, true).size)
    }

    @Test fun hoursRead() { assertEquals("2 h 40 min", hoursText(160)); assertEquals("45 min", hoursText(45)) }
}

class UptimeTest {
    @org.junit.Test fun reads() {
        org.junit.Assert.assertEquals("42" to "min on", upFor(42 * 60 + 5))
        org.junit.Assert.assertEquals("5:12" to "h on", upFor(18_720))
        org.junit.Assert.assertEquals("3" to "days on", upFor(3 * 86_400 + 9))
    }
}

/** A request's "id" is its own number (OrbitLink.request sets it), so nothing may travel under that name. */
class RequestIdTest {
    @org.junit.Test fun nobodyUsesIt() {
        val bad = java.io.File("src/main/java").walk().filter { it.extension == "kt" }.flatMap { f ->
            f.readLines().filter { Regex("""\b(request|act)\(.*put\("id",""").containsMatchIn(it) && "Core.request" !in it }.map { "${f.name}: ${it.trim()}" }
        }.toList()
        org.junit.Assert.assertEquals(emptyList<String>(), bad)
    }
}
