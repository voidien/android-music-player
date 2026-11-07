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
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject

/**
 * How captions look (Account → Captions, the page hands the choice over): where they sit, their
 * size, font, colour, outline and background. YouTube's caption files say where each line goes
 * (often the left edge); by default they're put at the bottom, in the middle, instead.
 * The player view draws the captions; this restyles them and, right after it, re-places them.
 */
@UnstableApi
class CaptionLook(private val activity: MainActivity, private val view: PlayerView) {
    private val main = Handler(Looper.getMainLooper())
    private var o = JSONObject()
    private var last: List<Cue> = emptyList()

    init {
        // the CC button: which captions, their look, moving them (not Media3's own list)
        view.findViewById<android.view.View>(androidx.media3.ui.R.id.exo_subtitle)?.setOnClickListener { menu() }
    }

    /** {pos: bottom|top|video|custom (x, y: the caption's middle, fractions of the picture), size: 0.5-3,
     *  font, color, edge, edgeColor, bg, bgOpacity} */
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
                when (pos) {
                    "top" -> b.setLine(0.06f, Cue.LINE_TYPE_FRACTION).setLineAnchor(Cue.ANCHOR_TYPE_START)
                    "custom" -> b.setPosition(o.optDouble("x", 0.5).toFloat().coerceIn(0f, 1f))
                        .setLine(o.optDouble("y", 0.85).toFloat().coerceIn(0f, 1f), Cue.LINE_TYPE_FRACTION).setLineAnchor(Cue.ANCHOR_TYPE_MIDDLE)
                    else -> b.setLine(Cue.DIMEN_UNSET, Cue.TYPE_UNSET).setLineAnchor(Cue.TYPE_UNSET)
                }
                b.build()
            },
        )
    }

    // ------------------------------------------------------------ the CC button
    private fun menu() {
        val c = activity.player.controller ?: return
        val groups = c.currentTracks.groups.filter { it.type == androidx.media3.common.C.TRACK_TYPE_TEXT }
        val off = c.trackSelectionParameters.disabledTrackTypes.contains(androidx.media3.common.C.TRACK_TYPE_TEXT) || groups.none { it.isSelected }
        val names = mutableListOf((if (off) "✓  " else "     ") + "Off")
        for (g in groups) {
            val f = g.getTrackFormat(0)
            names += (if (!off && g.isSelected) "✓  " else "     ") + (f.label ?: f.language ?: "Captions")
        }
        names += "Caption style…"
        names += "Move captions…"
        MaterialAlertDialogBuilder(activity)
            .setTitle("Captions")
            .setItems(names.toTypedArray()) { d, i ->
                d.dismiss()
                when {
                    i == 0 -> c.trackSelectionParameters = c.trackSelectionParameters.buildUpon()
                        .setTrackTypeDisabled(androidx.media3.common.C.TRACK_TYPE_TEXT, true).build()
                    i <= groups.size -> c.trackSelectionParameters = c.trackSelectionParameters.buildUpon()
                        .setTrackTypeDisabled(androidx.media3.common.C.TRACK_TYPE_TEXT, false)
                        .setOverrideForType(androidx.media3.common.TrackSelectionOverride(groups[i - 1].mediaTrackGroup, 0)).build()
                    i == groups.size + 1 -> activity.openCaptionStyle()
                    else -> startMove()
                }
            }
            .show()
    }

    // ------------------------------------------------------------ Move captions
    private var mover: android.widget.FrameLayout? = null
    private var mx = 0.5f
    private var my = 0.85f
    val moving get() = mover != null

    /** The Subtitles button's Move subtitles… */
    fun move() { startMove(); activity.refreshBack() }

    /** Back while moving them (Android 13 and up: MainActivity's Back callback): left where they were. */
    fun cancelMove() = finishMove(false)

    private fun startMove() {
        val frame = view.overlayFrameLayout ?: return
        view.hideController()
        view.useController = false
        val pos = o.optString("pos", "bottom")
        mx = if (pos == "custom") o.optDouble("x", 0.5).toFloat() else 0.5f
        my = if (pos == "custom") o.optDouble("y", 0.85).toFloat() else if (pos == "top") 0.1f else 0.85f
        val dp = activity.resources.displayMetrics.density
        val cap = android.widget.TextView(activity).apply {
            text = "Drag the captions where you want them"
            textSize = 18f
            setTextColor(runCatching { Color.parseColor(o.optString("color", "#FFFFFF")) }.getOrDefault(Color.WHITE))
            setBackgroundColor(Color.argb((o.optDouble("bgOpacity", 0.6) * 255).toInt().coerceIn(0, 255), 0, 0, 0))
            setPadding((10 * dp).toInt(), (4 * dp).toInt(), (10 * dp).toInt(), (4 * dp).toInt())
        }
        val hint = android.widget.TextView(activity).apply {
            text = if (activity.isTV) "Arrows: move · OK: keep · Back: cancel" else "Drag it, then tap outside it to keep it · Back: cancel"
            setTextColor(Color.WHITE); textSize = 14f; setShadowLayer(4f, 0f, 1f, Color.BLACK)
        }
        val box = android.widget.FrameLayout(activity).apply {
            setBackgroundColor(Color.argb(70, 0, 0, 0))
            addView(cap, android.widget.FrameLayout.LayoutParams(android.view.ViewGroup.LayoutParams.WRAP_CONTENT, android.view.ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(hint, android.widget.FrameLayout.LayoutParams(android.view.ViewGroup.LayoutParams.WRAP_CONTENT, android.view.ViewGroup.LayoutParams.WRAP_CONTENT,
                android.view.Gravity.TOP or android.view.Gravity.CENTER_HORIZONTAL).apply { topMargin = (16 * dp).toInt() })
        }
        fun place() {
            if (box.width == 0) { box.post { place() }; return }
            cap.x = mx * box.width - cap.width / 2f
            cap.y = my * box.height - cap.height / 2f
        }
        var dragging = false
        box.setOnTouchListener { _, e ->
            when (e.actionMasked) {
                android.view.MotionEvent.ACTION_DOWN -> {
                    dragging = e.x >= cap.x - 40 * dp && e.x <= cap.x + cap.width + 40 * dp && e.y >= cap.y - 40 * dp && e.y <= cap.y + cap.height + 40 * dp
                    if (!dragging) finishMove(true)
                }
                android.view.MotionEvent.ACTION_MOVE -> if (dragging) {
                    mx = (e.x / box.width).coerceIn(0.04f, 0.96f); my = (e.y / box.height).coerceIn(0.04f, 0.96f); place()
                }
                android.view.MotionEvent.ACTION_UP -> dragging = false
            }
            true
        }
        box.isFocusable = true
        box.isFocusableInTouchMode = true
        frame.addView(box, android.widget.FrameLayout.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, android.view.ViewGroup.LayoutParams.MATCH_PARENT))
        mover = box
        box.requestFocus()
        box.post { place() }
        moverPlace = { place() }
    }

    private var moverPlace: (() -> Unit)? = null

    /** The remote while moving: arrows move them, OK keeps them, Back leaves them. True: used. */
    fun onKey(e: android.view.KeyEvent): Boolean {
        if (mover == null) return false
        if (e.action != android.view.KeyEvent.ACTION_DOWN) return true
        val step = 0.03f
        when (e.keyCode) {
            android.view.KeyEvent.KEYCODE_DPAD_LEFT -> mx = (mx - step).coerceIn(0.04f, 0.96f)
            android.view.KeyEvent.KEYCODE_DPAD_RIGHT -> mx = (mx + step).coerceIn(0.04f, 0.96f)
            android.view.KeyEvent.KEYCODE_DPAD_UP -> my = (my - step).coerceIn(0.04f, 0.96f)
            android.view.KeyEvent.KEYCODE_DPAD_DOWN -> my = (my + step).coerceIn(0.04f, 0.96f)
            android.view.KeyEvent.KEYCODE_DPAD_CENTER, android.view.KeyEvent.KEYCODE_ENTER -> { finishMove(true); return true }
            android.view.KeyEvent.KEYCODE_BACK, android.view.KeyEvent.KEYCODE_ESCAPE -> { finishMove(false); return true }
            else -> return true
        }
        moverPlace?.invoke()
        return true
    }

    private fun finishMove(keep: Boolean) {
        val box = mover ?: return
        (box.parent as? android.view.ViewGroup)?.removeView(box)
        mover = null
        moverPlace = null
        view.useController = true
        activity.refreshBack()
        if (!keep) return
        o.put("pos", "custom").put("x", (mx * 1000).toInt() / 1000.0).put("y", (my * 1000).toInt() / 1000.0)
        Prefs.setCaptionStyle(activity, o.toString())
        draw()
        activity.toPage(JSONObject().put("type", "ccpos").put("x", o.getDouble("x")).put("y", o.getDouble("y")))
        android.widget.Toast.makeText(activity, "Captions: kept there", android.widget.Toast.LENGTH_SHORT).show()
    }
}
