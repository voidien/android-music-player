package app.encore.tv

import android.hardware.display.DisplayManager
import android.os.Handler
import android.os.Looper
import android.view.Display
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import kotlin.math.abs

/**
 * Match the TV's frame rate (TV boxes): a film at 24 frames a second on a TV left at 60 Hz judders in slow pans, so
 * while one plays the TV switches to the display mode (same resolution) whose refresh rate is a whole multiple of the
 * video's (23.976 → 23.976 or 24 Hz; 25 → 50; 30 → 60 stays as it is). Playback holds until the TV has switched
 * (most go black for 1 to 3 s), then starts. The TV's own mode comes back when Encore is left.
 * Setting (Account, per device): everything (YouTube too: the owner's choice), movies & shows only, or off.
 */
@UnstableApi
class FrameRate(private val activity: MainActivity) {
    private val main = Handler(Looper.getMainLooper())
    private var doneFor: String? = null
    private var waiting: DisplayManager.DisplayListener? = null

    private fun display(): Display = @Suppress("DEPRECATION") activity.windowManager.defaultDisplay

    /** The player's tracks changed: the video's frame rate may be known now. */
    fun onTracks(c: Player?) {
        if (c == null || !activity.isTV) return
        val id = c.currentMediaItem?.mediaId ?: return
        val setting = Prefs.frameRate(activity)
        if (setting == "off" || (setting == "movies" && !id.startsWith("a:"))) { reset(); return }
        val f = c.currentTracks.groups.filter { it.type == C.TRACK_TYPE_VIDEO }
            .firstNotNullOfOrNull { g -> (0 until g.length).firstOrNull { g.isTrackSelected(it) }?.let { g.getTrackFormat(it) } } ?: return
        val fps = f.frameRate
        if (fps <= 0f) return
        val key = "$id@$fps"
        if (key == doneFor) return
        doneFor = key
        val target = pick(fps) ?: return
        if (display().mode.modeId == target.modeId) return
        switchTo(target, c)
    }

    /** Of the modes with this resolution, the one whose refresh rate is the nearest whole multiple of [fps] (the
     *  smallest multiple first: 24 Hz before 48 or 120); none within 0.5 %: leave the TV as it is. */
    fun pick(fps: Float): Display.Mode? {
        val d = display()
        val now = d.mode
        var best: Display.Mode? = null
        var bestScore = Double.MAX_VALUE
        for (m in d.supportedModes) {
            if (m.physicalWidth != now.physicalWidth || m.physicalHeight != now.physicalHeight) continue
            for (n in 1..5) {
                val err = abs(m.refreshRate.toDouble() - n * fps.toDouble()) / (n * fps.toDouble())
                if (err > 0.005) continue
                val score = err * 1000 + n   // (exact first, then the smallest multiple)
                if (score < bestScore) { bestScore = score; best = m }
            }
        }
        return best
    }

    private fun switchTo(target: Display.Mode, c: Player) {
        val hold = c.playWhenReady
        if (hold) c.pause()
        val lp = activity.window.attributes
        lp.preferredDisplayModeId = target.modeId
        activity.window.attributes = lp
        val dm = activity.getSystemService(DisplayManager::class.java)
        waiting?.let { dm.unregisterDisplayListener(it) }
        var finished = false
        val go = {
            if (!finished) {
                finished = true
                waiting?.let { dm.unregisterDisplayListener(it) }
                waiting = null
                if (hold) main.postDelayed({ if (activity.player.controller === c) c.play() }, 700)   // (a moment for the TV's picture to settle)
            }
        }
        val l = object : DisplayManager.DisplayListener {
            override fun onDisplayChanged(displayId: Int) { if (display().mode.modeId == target.modeId) go() }
            override fun onDisplayAdded(displayId: Int) {}
            override fun onDisplayRemoved(displayId: Int) {}
        }
        waiting = l
        dm.registerDisplayListener(l, main)
        main.postDelayed({ go() }, 4000)   // (a TV that doesn't say: it plays on after 4 s)
    }

    /** Back to the TV's own mode (leaving Encore, or the setting off). */
    fun reset() {
        doneFor = null
        val lp = activity.window.attributes
        if (lp.preferredDisplayModeId != 0) {
            lp.preferredDisplayModeId = 0
            activity.window.attributes = lp
        }
    }
}
