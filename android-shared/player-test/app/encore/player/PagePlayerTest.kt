package app.encore.player

import androidx.media3.common.util.UnstableApi
import app.encore.player.PagePlayer.Go
import org.junit.Assert.assertEquals
import org.junit.Test

/** Next and previous for both apps, as each did before they shared the player (run with Encore TV's unit tests). */
@UnstableApi
class PagePlayerTest {
    @Test
    fun musicNext() {
        // the next song held here first, then the page's queue; with the page closed and none held, nothing
        assertEquals(Go.HERE, PagePlayer.next(holdsQueue = true, hasNext = true, pageOpen = true))
        assertEquals(Go.HERE, PagePlayer.next(holdsQueue = true, hasNext = true, pageOpen = false))
        assertEquals(Go.PAGE, PagePlayer.next(holdsQueue = true, hasNext = false, pageOpen = true))
        assertEquals(Go.NOWHERE, PagePlayer.next(holdsQueue = true, hasNext = false, pageOpen = false))
    }

    @Test
    fun tvNext() {
        // always the page's: Encore TV's player holds one video
        assertEquals(Go.PAGE, PagePlayer.next(holdsQueue = false, hasNext = true, pageOpen = true))
        assertEquals(Go.PAGE, PagePlayer.next(holdsQueue = false, hasNext = false, pageOpen = true))
        assertEquals(Go.NOWHERE, PagePlayer.next(holdsQueue = false, hasNext = true, pageOpen = false))
        assertEquals(Go.NOWHERE, PagePlayer.next(holdsQueue = false, hasNext = false, pageOpen = false))
    }

    @Test
    fun musicPrevious() {
        assertEquals(Go.START, PagePlayer.previous(true, 5_001, hasPrevious = true, pageOpen = true))
        assertEquals(Go.PAGE, PagePlayer.previous(true, 5_000, hasPrevious = true, pageOpen = true))
        assertEquals(Go.PAGE, PagePlayer.previous(true, 0, hasPrevious = false, pageOpen = true))
        assertEquals(Go.HERE, PagePlayer.previous(true, 0, hasPrevious = true, pageOpen = false))
        assertEquals(Go.START, PagePlayer.previous(true, 0, hasPrevious = false, pageOpen = false))
    }

    @Test
    fun tvPrevious() {
        assertEquals(Go.START, PagePlayer.previous(false, 5_001, hasPrevious = false, pageOpen = true))
        // live (a Live TV channel): the page's, the channel before, however far in; with the page closed, the start
        assertEquals(Go.PAGE, PagePlayer.previous(false, 600_000, hasPrevious = false, pageOpen = true, live = true))
        assertEquals(Go.START, PagePlayer.previous(false, 600_000, hasPrevious = false, pageOpen = false, live = true))
        assertEquals(Go.PAGE, PagePlayer.previous(false, 5_000, hasPrevious = false, pageOpen = true))
        assertEquals(Go.START, PagePlayer.previous(false, 0, hasPrevious = true, pageOpen = false))
        assertEquals(Go.START, PagePlayer.previous(false, 0, hasPrevious = false, pageOpen = false))
    }
}
