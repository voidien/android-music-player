package app.encore.tv

import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.roundToInt

/**
 * Up next, over the player in its bottom-right corner (the page decides when: an episode's credits, a YouTube video's
 * last seconds): the next one's picture and title, Play now and Cancel, and a countdown when it will start by itself.
 * The answer goes to the page as {type: "upnext", id, go: "now" | "auto" | "cancel"}; it plays the next one (or not).
 * Did you like it? at a film's end credits (the owner's Discover page, r3) has a third button between them ("also":
 * Not really), answering "also".
 */
@UnstableApi
class UpNextCard(private val activity: MainActivity, private val view: PlayerView) {
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()
    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var forId: String? = null
    private var left = 0
    private var art = ""
    private var labelText = "Up next"   // ("Next episode" for an episode: the page says which)

    private val image = ImageView(activity).apply { scaleType = ImageView.ScaleType.CENTER_CROP; setBackgroundColor(0xFF222222.toInt()) }
    private val label = TextView(activity).apply { setTextColor(0xC8FFFFFF.toInt()); textSize = 13f }
    private val title = TextView(activity).apply {
        setTextColor(Color.WHITE); textSize = 17f; maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END
    }
    private val sub = TextView(activity).apply { setTextColor(0xB3FFFFFF.toInt()); textSize = 13f; maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END }
    private val play = Button(activity).apply { text = "Play now"; isAllCaps = false; setOnClickListener { answer("now") } }
    private val cancel = Button(activity).apply { text = "Cancel"; isAllCaps = false; setOnClickListener { answer("cancel") } }
    private val also = Button(activity).apply { isAllCaps = false; visibility = View.GONE; setOnClickListener { answer("also") } }
    private val card = LinearLayout(activity).apply {
        orientation = LinearLayout.HORIZONTAL
        setPadding(dp(12), dp(12), dp(12), dp(12))
        background = GradientDrawable().apply { setColor(0xE6141414.toInt()); cornerRadius = dp(14).toFloat() }
        visibility = View.GONE
        addView(image, LinearLayout.LayoutParams(dp(176), dp(99)))
        addView(LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), 0, 0, 0)
            addView(label)
            addView(title)
            addView(sub)
            addView(LinearLayout(activity).apply {
                orientation = LinearLayout.HORIZONTAL
                addView(play)
                addView(also, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { leftMargin = dp(8) })
                addView(cancel, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { leftMargin = dp(8) })
            }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(8) })
        }, LinearLayout.LayoutParams(dp(260), ViewGroup.LayoutParams.WRAP_CONTENT))
    }

    init {
        view.overlayFrameLayout?.addView(card, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.BOTTOM or Gravity.END).apply { setMargins(dp(24), dp(24), dp(24), dp(72)) })
    }

    val showing get() = forId != null

    private val tick = object : Runnable {
        override fun run() {
            if (forId == null || left <= 0) return
            left--
            drawLabel()
            if (left == 0) answer("auto") else main.postDelayed(this, 1000)
        }
    }

    private fun drawLabel() {
        label.text = if (left > 0) "$labelText in $left" else labelText
    }

    /** {id (the video now), label ("Next episode" or "Up next"; older pages send none), title, sub, art (the server's
     *  picture link), seconds (0: no countdown), button and dismiss (the buttons' words, when not Play now and Cancel:
     *  after a show's last episode, More like this and Close), and also (a third button between them, answering "also":
     *  Did you like it?'s Not really)}, or null: gone. */
    fun set(o: JSONObject?) {
        main.removeCallbacks(tick)
        if (o == null) { hide(); return }
        forId = o.optString("id")
        labelText = o.optString("label").ifEmpty { "Up next" }
        title.text = o.optString("title")
        sub.text = o.optString("sub")
        sub.visibility = if (sub.text.isNullOrEmpty()) View.GONE else View.VISIBLE
        left = o.optInt("seconds", 0).coerceIn(0, 60)
        play.text = o.optString("button").ifEmpty { "Play now" }
        cancel.text = o.optString("dismiss").ifEmpty { "Cancel" }
        also.text = o.optString("also")
        also.visibility = if (also.text.isNullOrEmpty()) View.GONE else View.VISIBLE
        drawLabel()
        val a = o.optString("art")
        if (a != art) { art = a; image.setImageDrawable(null); if (a.startsWith("http")) load(a) }
        view.hideController()
        card.visibility = View.VISIBLE
        card.alpha = 0f
        card.animate().alpha(1f).setDuration(200).start()
        if (activity.isTV) play.requestFocus()
        if (left > 0) main.postDelayed(tick, 1000)
        activity.refreshBack()
    }

    /** Showing (Back is Cancel: MainActivity's Back callback on Android 13 and up). */
    val shown get() = forId != null

    /** Back while it shows. */
    fun cancel() = answer("cancel")

    private fun hide() {
        forId = null
        main.removeCallbacks(tick)
        card.visibility = View.GONE
        activity.refreshBack()
    }

    private fun answer(go: String) {
        val id = forId ?: return
        hide()
        activity.toPage(JSONObject().put("type", "upnext").put("id", id).put("go", go))
    }

    /** The remote while it shows: Back is Cancel; left and right move along its buttons and OK presses the one on (the
     *  player's controls don't come up meanwhile). Play/pause and volume keys still reach the player. */
    fun onKey(e: KeyEvent): Boolean {
        if (forId == null) return false
        val up = e.action == KeyEvent.ACTION_UP
        when (e.keyCode) {
            KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_ESCAPE -> { if (up) answer("cancel") }
            KeyEvent.KEYCODE_DPAD_LEFT -> { if (!up) step(-1) }
            KeyEvent.KEYCODE_DPAD_RIGHT -> { if (!up) step(1) }
            KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> {
                if (up) (buttons().firstOrNull { it.hasFocus() } ?: play).performClick()
            }
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN -> { if (!up && buttons().none { it.hasFocus() }) play.requestFocus() }
            else -> return false
        }
        return true
    }

    private fun buttons() = listOf(play, also, cancel).filter { it.visibility == View.VISIBLE }

    /** The button left (-1) or right (1) of the one on, stopping at the ends. */
    private fun step(by: Int) {
        val list = buttons()
        val at = list.indexOfFirst { it.hasFocus() }
        list[(if (at < 0) 0 else at + by).coerceIn(0, list.size - 1)].requestFocus()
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
            main.post { if (art == url && bmp != null) image.setImageBitmap(bmp) }
        }
    }
}
