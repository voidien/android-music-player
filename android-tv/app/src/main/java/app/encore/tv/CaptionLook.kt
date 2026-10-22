package app.encore.tv

import android.graphics.Color
import android.graphics.Typeface
import android.os.Handler
import android.os.Looper
import android.text.Layout
import androidx.media3.common.Player
import androidx.media3.common.text.Cue
import androidx.media3.common.text.CueGroup
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import androidx.media3.ui.SubtitleView
import org.json.JSONObject

/**
 * How captions look (Account → Captions, the page hands the choice over): where they sit, their
 * size, font, colour, outline and background. YouTube's caption files say where each line goes
 * (often the left edge); by default they're put at the bottom, in the middle, instead.
 * The player view draws the captions; this restyles them and, right after it, re-places them.
 */
@UnstableApi
class CaptionLook(private val view: PlayerView) {
    private val main = Handler(Looper.getMainLooper())
    private var o = JSONObject()
    private var last: List<Cue> = emptyList()

    /** {pos: bottom|top|video, size: 0.5-3, font, color, edge, edgeColor, bg, bgOpacity} */
    fun set(json: JSONObject?) {
        o = json ?: JSONObject()
        style()
        draw()
    }

    /** Called with each new set of captions (MainActivity's player listener). */
    val listener = object : Player.Listener {
        override fun onCues(cueGroup: CueGroup) {
            last = cueGroup.cues
            main.post { draw() }   // after the player view has drawn its own
        }
    }

    private fun color(key: String, fallback: Int): Int =
        runCatching { Color.parseColor(o.optString(key)) }.getOrDefault(fallback)

    private fun style() {
        val sv: SubtitleView = view.subtitleView ?: return
        val bgAlpha = (o.optDouble("bgOpacity", 0.6).coerceIn(0.0, 1.0) * 255).toInt()
        val bg = color("bg", Color.BLACK)
        val edge = when (o.optString("edge", "none")) {
            "outline" -> CaptionStyleCompat.EDGE_TYPE_OUTLINE
            "shadow" -> CaptionStyleCompat.EDGE_TYPE_DROP_SHADOW
            "raised" -> CaptionStyleCompat.EDGE_TYPE_RAISED
            "depressed" -> CaptionStyleCompat.EDGE_TYPE_DEPRESSED
            else -> CaptionStyleCompat.EDGE_TYPE_NONE
        }
        val face = when (o.optString("font")) {
            "sans" -> Typeface.SANS_SERIF
            "serif" -> Typeface.SERIF
            "mono" -> Typeface.MONOSPACE
            "casual" -> Typeface.create("casual", Typeface.NORMAL)
            "cursive" -> Typeface.create("cursive", Typeface.NORMAL)
            "smallcaps" -> Typeface.create("sans-serif-smallcaps", Typeface.NORMAL)
            "condensed" -> Typeface.create("sans-serif-condensed", Typeface.NORMAL)
            "bold" -> Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
            else -> null
        }
        sv.setStyle(
            CaptionStyleCompat(
                color("color", Color.WHITE),
                (bg and 0x00FFFFFF) or (bgAlpha shl 24),
                Color.TRANSPARENT, edge, color("edgeColor", Color.BLACK), face,
            ),
        )
        sv.setApplyEmbeddedStyles(false)   // the video's own colours and fonts: ours instead
        sv.setApplyEmbeddedFontSizes(false)
        sv.setFractionalTextSize(SubtitleView.DEFAULT_TEXT_SIZE_FRACTION * o.optDouble("size", 1.0).coerceIn(0.5, 3.0).toFloat())
    }

    private fun draw() {
        val sv = view.subtitleView ?: return
        val pos = o.optString("pos", "bottom")
        if (pos == "video") return   // where the video says
        sv.setCues(
            last.map { c ->
                val b = c.buildUpon()
                    .setPosition(0.5f).setPositionAnchor(Cue.ANCHOR_TYPE_MIDDLE)
                    .setTextAlignment(Layout.Alignment.ALIGN_CENTER)
                    .setSize(Cue.DIMEN_UNSET)
                if (pos == "top") b.setLine(0.06f, Cue.LINE_TYPE_FRACTION).setLineAnchor(Cue.ANCHOR_TYPE_START)
                else b.setLine(Cue.DIMEN_UNSET, Cue.TYPE_UNSET).setLineAnchor(Cue.TYPE_UNSET)
                b.build()
            },
        )
    }
}
