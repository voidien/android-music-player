package app.encore.tv

import androidx.media3.common.util.UnstableApi
import org.junit.Assert.assertEquals
import org.junit.Test

@UnstableApi
class KeepBehindTest {
    private val mb = 1L shl 20
    private val s = 1_000_000L

    @Test
    fun roomToSpareKeepsTwentySecondsBehind() {
        // (a 1080p file: 20 s behind and a minute ahead fit in the memory)
        assertEquals(20 * s, KeepBehind.behindUs(80 * mb, 10 * s))
        assertEquals(20 * s, KeepBehind.behindUs(0, 0))
    }

    @Test
    fun plentyAheadKeepsItAllEvenWhenTheMemoryIsFull() {
        assertEquals(20 * s, KeepBehind.behindUs(140 * mb, 30 * s))
        assertEquals(20 * s, KeepBehind.behindUs(140 * mb, Long.MAX_VALUE))   // (the whole file loaded)
    }

    @Test
    fun memoryFullWithLittleAheadLetsGoOfWhatsBehind() {
        // (a big 4K file: what's ahead comes first)
        assertEquals(5 * s, KeepBehind.behindUs(140 * mb, 20 * s))
        assertEquals(0L, KeepBehind.behindUs(140 * mb, 14 * s))
        assertEquals(0L, KeepBehind.behindUs(KeepBehind.BUDGET_BYTES, 0))
    }

    @Test
    fun nearlyFullIsNinetyPercentOfMediasOwnBudget() {
        val full = KeepBehind.BUDGET_BYTES * 9 / 10
        assertEquals(20 * s, KeepBehind.behindUs(full - 1, 0))
        assertEquals(0L, KeepBehind.behindUs(full, 0))
    }
}
