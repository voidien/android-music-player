package app.encore.tv

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.graphics.PathParser
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.roundToInt

/**
 * The player's controls, two ways (Account → Player controls):
 *  - "standard": Media3's own (play buttons in the middle, the bar and time at the bottom);
 *  - "big": like SmartTube's, everything near the bar at the bottom: the title and channel, a row
 *    of buttons (play, previous, next, search), the bar, then a row with quality, channel, like,
 *    Watch later, Up next and more, the time on the right and a clock above it.
 * "big" only while the video fills the screen. Media3's own views are moved about (not replaced),
 * so the bar keeps its chapters, SponsorBlock marks and preview pictures (SeekExtras); everything
 * moved is put back as it was for "standard".
 */
@UnstableApi
class ControlsStyle(private val activity: MainActivity, private val view: PlayerView) {
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()
    private fun <T : View> find(id: Int): T? = view.findViewById(id)

    private val controller: FrameLayout? = find(androidx.media3.ui.R.id.exo_controller)
    private val center: LinearLayout? = find(androidx.media3.ui.R.id.exo_center_controls)
    private val bottomBar: View? = find(androidx.media3.ui.R.id.exo_bottom_bar)
    private val time: View? = find(androidx.media3.ui.R.id.exo_time)
    private val basic: LinearLayout? = find(androidx.media3.ui.R.id.exo_basic_controls)
    private val bar: View? = find(androidx.media3.ui.R.id.exo_progress)
    private val play: View? = find(androidx.media3.ui.R.id.exo_play_pause)
    private val prev: View? = find(androidx.media3.ui.R.id.exo_prev)
    private val next: View? = find(androidx.media3.ui.R.id.exo_next)
    private val gear: View? = find(androidx.media3.ui.R.id.exo_settings)

    // how things were, to put them back
    private val saved = mutableMapOf<View, ViewGroup.LayoutParams>()
    private var centerOrder: List<View> = emptyList()
    private val barBg = bottomBar?.background
    var big = false
        private set

    // ------------------------------------------------------------ what's added
    private val title = TextView(activity).apply {
        setTextColor(Color.WHITE); textSize = 26f; maxLines = 1; ellipsize = TextUtils.TruncateAt.END
        typeface = android.graphics.Typeface.create("sans-serif-light", android.graphics.Typeface.NORMAL)
        setShadowLayer(6f, 0f, 1f, Color.BLACK)
    }
    private val sub = TextView(activity).apply {
        setTextColor(Color.parseColor("#E6FFFFFF")); textSize = 15f; maxLines = 1; ellipsize = TextUtils.TruncateAt.END
        setShadowLayer(5f, 0f, 1f, Color.BLACK)
    }
    private val info = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        visibility = View.GONE
        addView(title); addView(sub, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(4) })
    }
    private val clock = TextView(activity).apply {
        setTextColor(Color.parseColor("#CCFFFFFF")); textSize = 15f; visibility = View.GONE
        setShadowLayer(5f, 0f, 1f, Color.BLACK)
    }
    private var liked = false
    private var later = false
    private var hasChannel = false
    private var metaId: String? = null

    private fun button(desc: String, path: String, what: String): ImageButton = ImageButton(activity).apply {
        contentDescription = desc
        setImageDrawable(PathIcon(path))
        scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
        background = gear?.background?.constantState?.newDrawable()?.mutate()
        setPadding(dp(12), dp(12), dp(12), dp(12))
        isFocusable = true
        visibility = View.GONE
        setOnClickListener { act(what) }
    }

    private val search = button("Search", ICON_SEARCH, "search")
    private val channel = button("Channel", ICON_CHANNEL, "channel")
    private val like = button("Like", ICON_LIKE, "like")
    private val laterB = button("Watch later", ICON_LATER, "later")
    private val upNext = button("Up next", ICON_UPNEXT, "upnext")
    private val more = button("More", ICON_MORE, "more")
    private val added = listOf(channel, like, laterB, upNext, more)

    private val main = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            clock.text = SimpleDateFormat("EEE MMM d  h:mm a", Locale.getDefault()).format(Date())
            main.postDelayed(this, 30_000)
        }
    }

    init {
        controller?.let { c ->
            c.addView(info, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.START))
            c.addView(clock, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.END))
        }
        center?.addView(search)
        val size = gear?.layoutParams?.let { LinearLayout.LayoutParams(it.width, it.height) }
            ?: LinearLayout.LayoutParams(dp(48), dp(48))
        for ((i, b) in added.withIndex()) basic?.addView(b, i, LinearLayout.LayoutParams(size))   // before the gear
        listOfNotNull(center, bottomBar, time, basic, bar, play, prev, next).forEach { saved[it] = copy(it.layoutParams) }
        centerOrder = center?.let { c -> (0 until c.childCount).map { c.getChildAt(it) }.filter { it !== search } } ?: emptyList()
    }

    private fun copy(lp: ViewGroup.LayoutParams): ViewGroup.LayoutParams = when (lp) {
        is FrameLayout.LayoutParams -> FrameLayout.LayoutParams(lp)
        is LinearLayout.LayoutParams -> LinearLayout.LayoutParams(lp)
        is ViewGroup.MarginLayoutParams -> ViewGroup.MarginLayoutParams(lp)
        else -> ViewGroup.LayoutParams(lp)
    }

    /** From the page: {id, title, sub, liked, later, channel}. */
    fun meta(o: JSONObject) {
        metaId = o.optString("id")
        title.text = o.optString("title")
        sub.text = o.optString("sub")
        liked = o.optBoolean("liked")
        later = o.optBoolean("later")
        hasChannel = o.optBoolean("channel")
        if (big) drawButtons()
    }

    private fun drawButtons() {
        val accent = Color.parseColor("#FF4E5B")
        (like.drawable as? PathIcon)?.color = if (liked) accent else Color.WHITE
        (laterB.drawable as? PathIcon)?.color = if (later) accent else Color.WHITE
        like.contentDescription = if (liked) "Liked" else "Like"
        laterB.contentDescription = if (later) "In Watch later" else "Watch later"
        like.invalidate(); laterB.invalidate()
        val tv = activity.isTV
        channel.visibility = if (hasChannel) View.VISIBLE else View.GONE
        like.visibility = View.VISIBLE
        laterB.visibility = View.VISIBLE
        upNext.visibility = if (tv) View.VISIBLE else View.GONE      // the panel over the video: TV boxes
        more.visibility = if (tv) View.VISIBLE else View.GONE
        search.visibility = if (tv) View.VISIBLE else View.GONE
    }

    private fun act(what: String) {
        when (what) {
            "upnext" -> activity.openOverlay()
            "more" -> { activity.openOverlay(); activity.toPage(JSONObject().put("type", "command").put("name", "action").put("what", "more")) }
            else -> {
                if (what == "like") liked = !liked
                if (what == "later") later = !later
                if (what == "like" || what == "later") drawButtons()
                activity.toPage(JSONObject().put("type", "command").put("name", "action").put("what", what))
            }
        }
    }

    /** Switch between the two (MainActivity: on every layout change and when the setting changes). */
    fun apply(on: Boolean) {
        if (controller == null || center == null || bottomBar == null || bar == null) return
        if (on == big) return
        big = on
        view.setControllerAnimationEnabled(!on)   // (its slide-in/out moves the rows about)
        view.setShowRewindButton(!on)
        view.setShowFastForwardButton(!on)
        if (on) {
            val side = if (activity.isTV) dp(48) else dp(28)
            val bb = dp(56)
            val below = dp(14)
            (bottomBar.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
                lp.height = bb; lp.bottomMargin = below; lp.leftMargin = side - dp(12); lp.rightMargin = side; bottomBar.layoutParams = lp
            }
            bottomBar.background = null
            (time?.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.gravity = Gravity.END or Gravity.CENTER_VERTICAL; time.layoutParams = lp }
            (basic?.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.gravity = Gravity.START or Gravity.CENTER_VERTICAL; basic.layoutParams = lp }
            val barAt = below + bb
            (bar.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
                lp.gravity = Gravity.BOTTOM; lp.bottomMargin = barAt; lp.leftMargin = side - dp(10); lp.rightMargin = side - dp(10); bar.layoutParams = lp
            }
            val rowAt = barAt + dp(30)
            (center.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
                lp.gravity = Gravity.BOTTOM or Gravity.START; lp.bottomMargin = rowAt; lp.leftMargin = side - dp(12); center.layoutParams = lp
            }
            // play first, then previous and next (then search), each the size of the bottom row's
            center.removeAllViews()
            for (v in listOfNotNull(play, prev, next, search) + centerOrder.filter { it !== play && it !== prev && it !== next }) center.addView(v)
            for (v in listOfNotNull(play, prev, next)) {
                v.layoutParams = LinearLayout.LayoutParams(dp(52), dp(52)).apply { rightMargin = dp(6) }
                v.setPadding(dp(10), dp(10), dp(10), dp(10))
            }
            search.layoutParams = LinearLayout.LayoutParams(dp(52), dp(52))
            (info.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.bottomMargin = rowAt + dp(62); lp.leftMargin = side; lp.rightMargin = side; info.layoutParams = lp }
            (clock.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.bottomMargin = rowAt + dp(14); lp.rightMargin = side; clock.layoutParams = lp }
            info.visibility = View.VISIBLE
            clock.visibility = View.VISIBLE
            drawButtons()
            main.removeCallbacks(tick); main.post(tick)
        } else {
            for ((v, lp) in saved) v.layoutParams = copy(lp)
            bottomBar.background = barBg
            center.removeAllViews()
            for (v in centerOrder) center.addView(v)
            center.addView(search)
            for (v in listOfNotNull(play, prev, next)) v.setPadding(0, 0, 0, 0)
            info.visibility = View.GONE
            clock.visibility = View.GONE
            search.visibility = View.GONE
            for (b in added) b.visibility = View.GONE
            main.removeCallbacks(tick)
        }
        activity.applyDim()
        view.requestLayout()
    }

    /** The darkening under the controls: all over (standard), or rising from the bottom (big). */
    fun dimDrawable(alpha: Int): Drawable =
        if (big) GradientDrawable(GradientDrawable.Orientation.BOTTOM_TOP, intArrayOf(Color.argb(alpha, 0, 0, 0), Color.argb(alpha * 2 / 3, 0, 0, 0), Color.TRANSPARENT))
        else android.graphics.drawable.ColorDrawable(Color.argb(alpha, 0, 0, 0))

    /** A 24×24 icon from SVG path data, filled. */
    private class PathIcon(data: String) : Drawable() {
        private val path: Path = PathParser.createPathFromPathData(data)
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL; color = Color.WHITE }
        var color: Int
            get() = paint.color
            set(v) { paint.color = v; invalidateSelf() }
        override fun draw(canvas: Canvas) {
            val b = bounds
            val s = minOf(b.width(), b.height()) / 24f
            val m = Matrix().apply { setScale(s, s); postTranslate(b.left + (b.width() - 24 * s) / 2, b.top + (b.height() - 24 * s) / 2) }
            val p = Path(path).apply { transform(m) }
            canvas.drawPath(p, paint)
        }
        override fun setAlpha(alpha: Int) { paint.alpha = alpha }
        override fun setColorFilter(colorFilter: ColorFilter?) { paint.colorFilter = colorFilter }
        @Deprecated("Deprecated in Java")
        override fun getOpacity() = PixelFormat.TRANSLUCENT
        override fun getIntrinsicWidth() = 72
        override fun getIntrinsicHeight() = 72
    }

    companion object {
        // Material icons (Apache 2.0), 24×24
        const val ICON_LIKE = "M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"
        const val ICON_CHANNEL = "M3 5v14a2 2 0 0 0 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2H5a2 2 0 0 0-2 2zm12 4c0 1.66-1.34 3-3 3s-3-1.34-3-3 1.34-3 3-3 3 1.34 3 3zm-9 8c0-2 4-3.1 6-3.1s6 1.1 6 3.1v1H6v-1z"
        const val ICON_LATER = "M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10 10-4.5 10-10S17.5 2 12 2zm4.2 14.2L11 13V7h1.5v5.2l4.5 2.7-.8 1.3z"
        const val ICON_UPNEXT = "M4 10h12v2H4zm0-4h12v2H4zm0 8h8v2H4zm10 0v6l5-3z"
        const val ICON_MORE = "M12 8c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm0 6c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z"
        const val ICON_SEARCH = "M15.5 14h-.79l-.28-.27A6.47 6.47 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"
    }
}
