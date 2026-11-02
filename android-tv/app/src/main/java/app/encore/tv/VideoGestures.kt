package app.encore.tv

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.util.TypedValue
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.TextView
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Touch gestures on the video, like most video apps:
 *  - double tap the left or right half: back / forward 10 seconds; keep tapping for more
 *    (works on the watch page and full screen; Android keeps picture-in-picture taps to itself)
 *  - full screen only: drag up/down on the right half for the phone's media volume, on the
 *    left half for brightness (this window only; back to normal when you leave full screen)
 *  - an HDR video full screen (phones): brightness goes to full by itself, so HDR's highlights get the
 *    room they need (Android's own HDR boost starts from the brightness the screen is at); a drag still
 *    changes it, and the phone's own brightness comes back on leaving full screen or for a video that isn't HDR
 * A single tap still shows or hides the player's controls, and its buttons and seek bar get
 * their touches first (this only sees touches the controls didn't take).
 */
@UnstableApi
class VideoGestures(
    private val activity: Activity,
    private val view: PlayerView,
    private val player: () -> Player?,
    private val fullscreen: () -> Boolean,
) : View.OnTouchListener {
    private companion object {
        const val SKIP_MS = 10_000L
        const val CHAIN_MS = 800L   // more taps within this keep skipping
        const val EDGE = 0.08f      // top/bottom strips belong to Android's own swipes
    }

    private val audio = activity.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val main = Handler(Looper.getMainLooper())
    private val slop = ViewConfiguration.get(activity).scaledTouchSlop
    private var chainSide = 0
    private var chainUntil = 0L
    private var chainTotal = 0L
    private var drag = Drag.NONE
    private var startLevel = 0f
    private var startVolume = 0
    private var manual = false   // dragged since full screen started: that level stands
    private var autoFull = false  // full brightness set here for an HDR video

    private enum class Drag { NONE, BRIGHTNESS, VOLUME, IGNORED }

    private val label = TextView(activity).apply {
        setTextColor(Color.WHITE)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f)
        val pad = dp(14)
        setPadding(pad, pad / 2, pad, pad / 2)
        background = GradientDrawable().apply { cornerRadius = dp(20).toFloat(); setColor(0x99000000.toInt()) }
        alpha = 0f
    }
    private val hideLabel = Runnable { label.animate().alpha(0f).setDuration(250).start() }

    init {
        view.overlayFrameLayout?.addView(label, FrameLayout.LayoutParams(FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER))
        view.setOnTouchListener(this)
    }

    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()

    private fun side(e: MotionEvent) = if (e.x < view.width / 2f) -1 else 1

    private fun show(text: String, gravity: Int) {
        label.text = text
        (label.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
            lp.gravity = gravity
            lp.marginStart = dp(40)
            lp.marginEnd = dp(40)
            label.layoutParams = lp
        }
        main.removeCallbacks(hideLabel)
        label.animate().cancel()
        label.alpha = 1f
        main.postDelayed(hideLabel, 700)
    }

    private fun skip(direction: Int) {
        val p = player() ?: return
        val now = SystemClock.uptimeMillis()
        if (now > chainUntil || direction != chainSide) chainTotal = 0
        chainSide = direction
        chainUntil = now + CHAIN_MS
        chainTotal += SKIP_MS
        val dur = p.duration.takeIf { it > 0 } ?: Long.MAX_VALUE
        p.seekTo((p.currentPosition + direction * SKIP_MS).coerceIn(0, dur))
        val secs = chainTotal / 1000
        show(if (direction < 0) "«  $secs s" else "$secs s  »", Gravity.CENTER_VERTICAL or if (direction < 0) Gravity.START else Gravity.END)
    }

    private val detector = GestureDetector(activity, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent) = true

        override fun onDoubleTap(e: MotionEvent): Boolean {
            skip(side(e))
            return true
        }

        // slower taps right after a skip, on the same side, keep skipping
        override fun onSingleTapUp(e: MotionEvent): Boolean {
            if (SystemClock.uptimeMillis() < chainUntil && side(e) == chainSide) skip(chainSide)
            return true
        }

        override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
            if (SystemClock.uptimeMillis() < chainUntil) return true
            view.performClick()   // PlayerView: show / hide the controls
            return true
        }

        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, distanceX: Float, distanceY: Float): Boolean {
            if (e1 == null || !fullscreen()) return false
            val h = view.height.toFloat().coerceAtLeast(1f)
            if (drag == Drag.NONE) {
                val dy = e2.y - e1.y
                if (abs(dy) < slop || abs(dy) < abs(e2.x - e1.x)) return false
                drag = when {
                    e1.y < h * EDGE || e1.y > h * (1 - EDGE) -> Drag.IGNORED
                    side(e1) < 0 -> Drag.BRIGHTNESS.also { startLevel = brightness() }
                    else -> Drag.VOLUME.also { startVolume = audio.getStreamVolume(AudioManager.STREAM_MUSIC) }
                }
            }
            val moved = (e1.y - e2.y) / (h * 0.8f)   // up = more; most of the height = the whole range
            when (drag) {
                Drag.BRIGHTNESS -> {
                    val level = (startLevel + moved).coerceIn(0.01f, 1f)
                    manual = true
                    autoFull = false
                    activity.window.attributes = activity.window.attributes.apply { screenBrightness = level }
                    show("☀  ${(level * 100).roundToInt()}%", Gravity.CENTER)
                }
                Drag.VOLUME -> {
                    val max = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                    val v = (startVolume + moved * max).roundToInt().coerceIn(0, max)
                    if (v != audio.getStreamVolume(AudioManager.STREAM_MUSIC)) {
                        audio.setStreamVolume(AudioManager.STREAM_MUSIC, v, AudioManager.FLAG_SHOW_UI)
                    }
                }
                else -> {}
            }
            return true
        }
    })

    /** Where brightness starts from: what this window has, or the phone's own setting. */
    private fun brightness(): Float {
        val own = activity.window.attributes.screenBrightness
        if (own >= 0) return own
        return runCatching { Settings.System.getInt(activity.contentResolver, Settings.System.SCREEN_BRIGHTNESS) / 255f }
            .getOrDefault(0.5f).coerceIn(0.01f, 1f)
    }

    /** An HDR video full screen (want): full brightness, unless brightness was dragged; otherwise undo it. */
    fun hdrBrightness(want: Boolean) {
        if (manual || want == autoFull) return
        autoFull = want
        activity.window.attributes = activity.window.attributes.apply {
            screenBrightness = if (want) WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_FULL else WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
        }
    }

    /** Leaving full screen: the phone's own brightness again. */
    fun resetBrightness() {
        manual = false
        autoFull = false
        val a = activity.window.attributes
        if (a.screenBrightness != WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE) {
            activity.window.attributes = a.apply { screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE }
        }
    }

    override fun onTouch(v: View, event: MotionEvent): Boolean {
        detector.onTouchEvent(event)
        if (event.actionMasked == MotionEvent.ACTION_UP || event.actionMasked == MotionEvent.ACTION_CANCEL) drag = Drag.NONE
        return true
    }
}
