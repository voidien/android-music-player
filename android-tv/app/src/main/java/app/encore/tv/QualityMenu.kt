package app.encore.tv

import android.app.AlertDialog
import android.view.View
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView

/**
 * The player's settings (gear) button opens Quality: Auto or one of the video's sizes (from what
 * the stream offers). Media3's own menu behind that button (speed) isn't used. The choice goes to
 * the page too, which remembers it for the profile.
 */
@UnstableApi
class QualityMenu(private val activity: MainActivity, view: PlayerView, private val player: () -> Player?) {
    init {
        view.findViewById<View>(androidx.media3.ui.R.id.exo_settings)?.apply {
            contentDescription = "Quality"
            setOnClickListener { open() }
        }
    }

    /** (height, frame rate) of each size the stream offers, biggest first. */
    private fun sizes(): List<Pair<Int, Int>> {
        val p = player() ?: return emptyList()
        return p.currentTracks.groups.filter { it.type == C.TRACK_TYPE_VIDEO }
            .flatMap { g -> (0 until g.length).map { g.getTrackFormat(it) } }
            .filter { it.height > 0 }
            .map { it.height to (if (it.frameRate > 40) 60 else 30) }
            .sortedWith(compareByDescending<Pair<Int, Int>> { it.first }.thenByDescending { it.second })
            .distinctBy { it.first }
    }

    private fun label(h: Int, fps: Int) = (if (h >= 2160) "4K" else "${h}p") + if (fps > 30) "$fps" else ""

    fun open() {
        val list = sizes()
        val names = (listOf("Auto") + list.map { label(it.first, it.second) }).toTypedArray()
        val current = activity.player.quality
        val checked = if (current == 0) 0 else list.indexOfFirst { it.first == current } + 1
        AlertDialog.Builder(activity)
            .setTitle("Quality")
            .setSingleChoiceItems(names, checked.coerceAtLeast(0)) { d, which ->
                val h = if (which == 0) 0 else list[which - 1].first
                activity.player.setQuality(h)
                activity.toPage(org.json.JSONObject().put("type", "quality").put("height", h))
                d.dismiss()
            }
            .show()
    }
}
