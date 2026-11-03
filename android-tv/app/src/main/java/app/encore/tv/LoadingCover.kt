package app.encore.tv

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.RenderEffect
import android.graphics.Shader
import android.graphics.drawable.BitmapDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.roundToInt

/**
 * While the page looks up and starts a video, a movie or an episode: its thumbnail, blurred and dimmed, with a spinner,
 * its title and what's happening ("Asking your addon…", "Starting…"), over the player instead of black or the video
 * before (whose sound fades out: PlayerLink.fadeOut). It goes at the new video's first picture (or when the page says).
 * Under the controls, over the picture (the player's overlay).
 */
@UnstableApi
class LoadingCover(private val activity: MainActivity, private val view: PlayerView) {
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()
    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var forId: String? = null
    private var art = ""

    private val image = ImageView(activity).apply { scaleType = ImageView.ScaleType.CENTER_CROP }
    private val dim = View(activity).apply { setBackgroundColor(0x8C000000.toInt()) }
    private val spinner = ProgressBar(activity).apply { isIndeterminate = true }
    private val title = TextView(activity).apply {
        setTextColor(Color.WHITE); textSize = 20f; gravity = Gravity.CENTER; maxLines = 2
        ellipsize = android.text.TextUtils.TruncateAt.END
        setShadowLayer(dp(8).toFloat(), 0f, dp(1).toFloat(), Color.BLACK)
    }
    private val step = TextView(activity).apply { setTextColor(0xC8FFFFFF.toInt()); textSize = 15f; gravity = Gravity.CENTER }
    private val root = FrameLayout(activity).apply {
        setBackgroundColor(Color.BLACK)
        visibility = View.GONE
        isFocusable = false
        addView(image, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        addView(dim, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        addView(LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(24), 0, dp(24), 0)
            addView(spinner, LinearLayout.LayoutParams(dp(40), dp(40)))
            addView(title, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(14) })
            addView(step, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(6) })
        }, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER))
    }

    init {
        // under the Skip button and "Sound only" (added later), over the picture
        view.overlayFrameLayout?.addView(root, 0, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    }

    /** From the player (MainActivity's listener): the new video's first picture, or it's playing (sound only), or it failed. */
    val listener = object : Player.Listener {
        override fun onRenderedFirstFrame() = done()
        override fun onIsPlayingChanged(isPlaying: Boolean) {
            if (isPlaying && activity.player.audioOnlyChosen) done()
            else if (isPlaying) main.postDelayed({ done() }, 1500)   // (a picture that never says it came)
        }
        override fun onPlayerError(error: androidx.media3.common.PlaybackException) = set(null)
    }

    private fun done() {
        val id = forId ?: return
        if (activity.player.controller?.currentMediaItem?.mediaId == id) set(null)   // (not the video before's last frames)
    }

    /** {id, art, title, step}, or null: gone. */
    fun set(o: JSONObject?) {
        if (o == null) {
            if (forId == null) return
            forId = null
            root.animate().alpha(0f).setDuration(220).withEndAction { if (forId == null) root.visibility = View.GONE }.start()
            return
        }
        forId = o.optString("id")
        title.text = o.optString("title")
        step.text = o.optString("step")
        val a = o.optString("art")
        if (a != art) {
            art = a
            image.setImageDrawable(null)
            if (a.startsWith("http")) load(a)
        }
        root.animate().cancel()
        root.alpha = 1f
        root.visibility = View.VISIBLE
        view.hideController()   // (a paused video keeps its controls up: they'd hide the cover until the next one plays)
    }

    private fun load(url: String) {
        val base = Prefs.server(activity) ?: return
        if (!url.startsWith(base)) return   // (only the server's own pictures: /api/img)
        io.execute {
            val bmp = runCatching {
                val conn = URL(url).openConnection() as HttpURLConnection
                try {
                    conn.connectTimeout = 8000; conn.readTimeout = 10000
                    conn.setRequestProperty("User-Agent", Http.userAgent)
                    Http.cookie(base)?.let { conn.setRequestProperty("Cookie", it) }
                    if (conn.responseCode !in 200..299) null
                    else conn.inputStream.use { it.readBytes() }.takeIf { it.size < 4_000_000 }?.let { BitmapFactory.decodeByteArray(it, 0, it.size) }
                } finally { conn.disconnect() }
            }.getOrNull()
            val soft = bmp?.let { blurred(it) }
            main.post { if (art == url && soft != null) show(soft) }
        }
    }

    /** Android 12+ blurs the view itself; before, a tiny copy blown up (smooth) does much the same. */
    private fun blurred(b: Bitmap): Bitmap {
        if (Build.VERSION.SDK_INT >= 31) return b
        val w = 24
        val h = (b.height * w / b.width.coerceAtLeast(1)).coerceAtLeast(1)
        val tiny = Bitmap.createScaledBitmap(b, w, h, true)
        return Bitmap.createScaledBitmap(tiny, w * 8, h * 8, true)
    }

    private fun show(b: Bitmap) {
        image.setImageDrawable(BitmapDrawable(activity.resources, b).apply { isFilterBitmap = true })
        if (Build.VERSION.SDK_INT >= 31) image.setRenderEffect(RenderEffect.createBlurEffect(dp(18).toFloat(), dp(18).toFloat(), Shader.TileMode.CLAMP))
    }
}
