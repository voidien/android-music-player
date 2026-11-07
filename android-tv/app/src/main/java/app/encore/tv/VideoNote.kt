package app.encore.tv

import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.TextView
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import kotlin.math.roundToInt

/**
 * The page's notes ("That version wouldn't play: trying …", "Nothing plays after this one", "Sleep timer: 30 minutes")
 * over the video while it fills the screen: the page is hidden then (MainActivity.layoutViews), so its own note can't be
 * seen. At the top in the middle, for as long as the page shows it; gone as soon as the page shows again. Its text only:
 * a note's button (Undo) stays on the page. Main thread only.
 */
@UnstableApi
class VideoNote(private val activity: MainActivity, view: PlayerView) {
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()
    private val main = Handler(Looper.getMainLooper())

    private val text = TextView(activity).apply {
        setTextColor(Color.WHITE)
        textSize = if (activity.isTV) 20f else 15f   // (a TV is across the room)
        gravity = Gravity.CENTER
        maxLines = 3
        ellipsize = android.text.TextUtils.TruncateAt.END
        setPadding(dp(20), dp(10), dp(20), dp(10))
        background = GradientDrawable().apply { setColor(0xE6232326.toInt()); cornerRadius = dp(22).toFloat() }
        visibility = View.GONE
        accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE   // (read out by TalkBack, as the page's is)
    }

    init {
        view.overlayFrameLayout?.addView(text, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { setMargins(dp(24), dp(28), dp(24), 0) })
    }

    private val hide = Runnable {
        text.animate().alpha(0f).setDuration(250).withEndAction { text.visibility = View.GONE }.start()
    }

    /** Show [msg] for [ms] (the page's own time for it, kept between 1.5 and 10 s); a newer note takes its place. */
    fun show(msg: String, ms: Int) {
        main.removeCallbacks(hide)
        text.animate().cancel()
        text.maxWidth = activity.resources.displayMetrics.widthPixels * 7 / 10
        text.text = msg.trim().take(300)
        text.alpha = 1f
        text.visibility = View.VISIBLE
        main.postDelayed(hide, ms.coerceIn(1_500, 10_000).toLong())
    }

    /** Gone at once (the page shows again, or the video went into its little window). */
    fun clear() {
        main.removeCallbacks(hide)
        text.animate().cancel()
        text.visibility = View.GONE
    }
}
