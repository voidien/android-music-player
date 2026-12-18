package app.encore.tv

import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import org.json.JSONObject
import kotlin.math.roundToInt

/**
 * Live TV in the app's own player (the owner's n1, 2026-12-18; a browser's player has had it since 0.2.443): for a few
 * seconds after CH+ or CH−, or from More → What's on nearby, the channels either side of the one playing, each with
 * what's on now and next, at the left of the video. The page sends them (Bridge.nearby). Up and Down move along it,
 * each press keeping it up a while longer, OK (or a tap) plays the one picked ({type: "nearby", id} to the page), Back
 * puts it away; any other key goes on to the player as before.
 */
@UnstableApi
class NearbyCard(private val activity: MainActivity, private val view: PlayerView) {
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()
    private val main = Handler(Looper.getMainLooper())
    private class Row(val id: String, val here: Boolean, val view: LinearLayout)
    private var rows: List<Row> = emptyList()
    private var at = -1
    /** Opened from More → What's on nearby: Up and Down move along it. Shown after a step (CH+/CH−, or Up/Down on a
     *  channel with the controls hidden), they step on instead, Up the next channel (the owner, 2026-12-18: their
     *  remote's channel keys seek, so the arrows change the channel). */
    var browse = false

    private val list = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(8), dp(8), dp(8), dp(8))
        background = GradientDrawable().apply { setColor(0xBF000000.toInt()); cornerRadius = dp(12).toFloat() }
        visibility = View.GONE
    }

    init {
        view.overlayFrameLayout?.addView(list, FrameLayout.LayoutParams(dp(320), ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.START or Gravity.CENTER_VERTICAL).apply { setMargins(dp(24), dp(24), dp(24), dp(24)) })
    }

    private val hideLater = Runnable { hide() }

    val shown get() = list.visibility == View.VISIBLE

    /** {rows: [{id, number, name, now, next, here}], seconds}, or null: gone. */
    fun show(o: JSONObject?) {
        val a = o?.optJSONArray("rows")
        if (a == null || a.length() < 2) { hide(); return }
        list.removeAllViews()
        rows = (0 until a.length()).mapNotNull { i ->
            val r = a.optJSONObject(i) ?: return@mapNotNull null
            val id = r.optString("id").takeIf { it.isNotEmpty() } ?: return@mapNotNull null
            val here = r.optBoolean("here")
            fun line(text: String, size: Float, color: Int, bold: Boolean = false) = TextView(activity).apply {
                this.text = text; textSize = size; setTextColor(color); maxLines = 1; ellipsize = TextUtils.TruncateAt.END
                if (bold) setTypeface(typeface, android.graphics.Typeface.BOLD)
            }
            val row = LinearLayout(activity).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(10), dp(6), dp(10), dp(6))
                val number = r.optString("number")
                addView(line(listOf(number, r.optString("name")).filter { it.isNotEmpty() }.joinToString("   "), 15f, Color.WHITE, true))
                r.optString("now").takeIf { it.isNotEmpty() }?.let { addView(line(it, 13f, Color.WHITE)) }
                r.optString("next").takeIf { it.isNotEmpty() }?.let { addView(line(it, 12f, 0xFFBBBBBB.toInt())) }
                if (!here) setOnClickListener { pick(id) }
            }
            list.addView(row, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
            Row(id, here, row)
        }
        at = rows.indexOfFirst { it.here }
        draw(picked = false)
        list.visibility = View.VISIBLE
        keepUp(o.optInt("seconds", 8).coerceIn(3, 30))
    }

    private fun keepUp(seconds: Int = 8) {
        main.removeCallbacks(hideLater)
        main.postDelayed(hideLater, seconds * 1000L)
    }

    private fun draw(picked: Boolean) {
        rows.forEachIndexed { i, r ->
            r.view.background = GradientDrawable().apply {
                cornerRadius = dp(8).toFloat()
                setColor(if (r.here) 0x33FFFFFF else Color.TRANSPARENT)
                if (picked && i == at) setStroke(dp(2), Color.WHITE)
            }
        }
    }

    fun hide() {
        main.removeCallbacks(hideLater)
        list.visibility = View.GONE
        rows = emptyList()
        at = -1
        browse = false
    }

    private fun pick(id: String) {
        hide()
        activity.toPage(JSONObject().put("type", "nearby").put("id", id))
    }

    /** The remote while it shows: Up and Down along it (opened from More; after a step they step on), OK plays the one picked (not the one playing: then OK is the
     *  player's), Back puts it away. */
    fun onKey(e: KeyEvent): Boolean {
        if (!shown || rows.isEmpty()) return false
        val down = e.action == KeyEvent.ACTION_DOWN
        when (e.keyCode) {
            KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN -> { browse = false; return false }   // (a step: the player's)
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN -> {
                if (!browse) return false   // (after a step: MainActivity steps on)
                if (down) {
                    at = (at + if (e.keyCode == KeyEvent.KEYCODE_DPAD_UP) -1 else 1).coerceIn(0, rows.size - 1)
                    draw(picked = true)
                    keepUp()
                }
                return true
            }
            KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> {
                val r = rows.getOrNull(at) ?: return false
                if (r.here) return false
                if (!down) pick(r.id)
                return true
            }
            KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_ESCAPE -> {
                if (!down) hide()
                return true
            }
        }
        return false
    }
}
