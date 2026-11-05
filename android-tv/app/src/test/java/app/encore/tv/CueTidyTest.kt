package app.encore.tv

import org.junit.Assert.assertEquals
import org.junit.Test

class CueTidyTest {
    @Test
    fun dialogueAndSignsStayAsTheyAre() {
        val texts = listOf("Good morning! Did you sleep well?", "Yes.", "GUILD", "A", "")
        assertEquals(listOf(0, 1, 2, 3, 4), CueTidy.keep(texts))
    }

    @Test
    fun karaokeKeepsTheLongestWholeLinesOnce() {
        // (the opening of Reincarnated as a Sword E10, as the box drew it)
        val texts = listOf("tsukamitoru mirai", "m", "2", "0", "b", "Forging an even brighter future", "Forging an even brighter future",
            "mm", "2 0", "tsuka", "mirai e")
        assertEquals(listOf(0, 5, 10), CueTidy.keep(texts))
    }
}
