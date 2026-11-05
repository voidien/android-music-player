package app.encore.tv

import androidx.media3.common.text.Cue
import androidx.media3.common.text.CueGroup
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.text.TextOutput

/**
 * An anime's opening and ending in styled subtitles (karaoke effects: dozens of letters and syllables placed one by one,
 * the romaji, the kanji and the English stacked) came out on Media3's renderer as a pile of overlapping letters (the box
 * test of 2026-11-05). With six or more captions on screen at once, which ordinary dialogue and signs never reach, only
 * the three longest whole lines stay, each once, in their order.
 */
object CueTidy {
    const val BUSY = 6
    const val KEEP = 3

    /** Which of these captions (their text) to keep: their indexes, in order. */
    fun keep(texts: List<String?>): List<Int> {
        if (texts.size < BUSY) return texts.indices.toList()
        val seen = HashSet<String>()
        val whole = texts.indices.filter { i ->
            val t = texts[i]?.trim().orEmpty()
            t.length >= 4 && seen.add(t)
        }
        return whole.sortedByDescending { texts[it]!!.trim().length }.take(KEEP).sorted()
    }

    fun tidy(cues: List<Cue>): List<Cue> =
        if (cues.size < BUSY) cues else keep(cues.map { it.text?.toString() }).map { cues[it] }

    /** The player's captions, tidied on their way to the screen. */
    @UnstableApi
    fun output(to: TextOutput): TextOutput = object : TextOutput {
        override fun onCues(cueGroup: CueGroup) = to.onCues(CueGroup(tidy(cueGroup.cues), cueGroup.presentationTimeUs))

        @Deprecated("Media3 calls both")
        @Suppress("DEPRECATION")
        override fun onCues(cues: List<Cue>) = to.onCues(tidy(cues))
    }
}
