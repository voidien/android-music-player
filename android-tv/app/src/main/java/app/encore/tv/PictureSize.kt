package app.encore.tv

import android.view.View
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.PlayerView
import org.json.JSONObject

/**
 * A movie's or an episode's picture size (the page remembers it per title, and hands it over with the video):
 *  - "fit": the whole picture (black bars where its shape isn't the screen's);
 *  - "fill": crop the edges so the picture fills the screen;
 *  - "bars": also zoom past black bars inside the file (a 2.39:1 film in a 16:9 frame: bars top and bottom in the
 *    picture itself), so the film fills the screen; files already that wide just fill;
 *  - "stretch": fill the screen, out of shape.
 * The picture is drawn by Android itself (SurfaceView), so "bars" scales the view it's in; PlayerView clips it.
 */
@UnstableApi
class PictureSize(private val activity: MainActivity, private val view: PlayerView) {
    var mode = "fit"
        private set
    private val frame: View? = view.findViewById(androidx.media3.ui.R.id.exo_content_frame)

    init {
        val resized = View.OnLayoutChangeListener { _, l, t, r, b, ol, ot, or2, ob ->
            if (r - l != or2 - ol || b - t != ob - ot) zoom()
        }
        frame?.addOnLayoutChangeListener(resized)
        view.addOnLayoutChangeListener(resized)
    }

    fun set(m: String?) {
        mode = if (m != null && m in MODES) m else "fit"
        activity.pictureChanged()   // (the button shows the size)
        view.resizeMode = when (mode) {
            "fill" -> AspectRatioFrameLayout.RESIZE_MODE_ZOOM
            "stretch" -> AspectRatioFrameLayout.RESIZE_MODE_FILL
            else -> AspectRatioFrameLayout.RESIZE_MODE_FIT
        }
        view.post { zoom() }
    }

    /** The Picture size list's pick; the page remembers it for the title. */
    fun pick(m: String) {
        set(m)
        tell()
    }

    private fun tell() {
        activity.toPage(JSONObject().put("type", "picture").put("mode", mode)
            .put("id", activity.player.controller?.currentMediaItem?.mediaId ?: ""))
    }

    private fun zoom() {
        val f = frame ?: return
        var s = 1f
        if (mode == "bars" && f.width > 0 && f.height > 0 && view.width > 0 && view.height > 0) {
            val frameAspect = f.width.toFloat() / f.height
            val film = if (frameAspect >= 2.3f) frameAspect else 2.39f   // (the usual cinema shape, when it's inside a narrower frame)
            val pictureHeight = f.height * frameAspect / film
            s = maxOf(view.width.toFloat() / f.width, view.height.toFloat() / pictureHeight).coerceIn(1f, 3f)
        }
        if (f.scaleX != s || f.scaleY != s) {
            f.scaleX = s
            f.scaleY = s
        }
    }

    companion object {
        val MODES = listOf("fit", "fill", "bars", "stretch")
        val NAMES = mapOf("fit" to "Fit", "fill" to "Fill screen", "bars" to "Remove black bars", "stretch" to "Stretch")
        /** What each size does (the Picture size list shows it under the name). */
        val WHAT = mapOf(
            "fit" to "The whole picture. Black bars where its shape isn't the screen's",
            "fill" to "No black bars: zoomed in until the screen is full, the edges cut off",
            "bars" to "For wide films with black bars in the file itself: zooms past them",
            "stretch" to "Fills the screen by stretching the picture out of shape",
        )
    }
}
