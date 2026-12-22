package local.orbit

import org.junit.Assert.assertEquals
import org.junit.Test
import java.util.Calendar

class NotepadTest {
    @Test fun reminderTimesReadLikeACalendar() {
        val now = Calendar.getInstance().apply { set(2026, 11, 22, 10, 0, 0) }.timeInMillis
        assertEquals("Today 18:30", whenText(now + (8 * 60 + 30) * 60_000L, now))
        assertEquals("Tomorrow 9:00", whenText(now + 23 * 3_600_000L, now))
    }
}
