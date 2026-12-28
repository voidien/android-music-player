package app.encore.tv

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.util.LruCache
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import androidx.media3.ui.TimeBar
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.roundToInt

private const val STEP_MS = 150L   // a held seek's pace: about 7 steps a second

/**
 * What Media3's time bar can't show by itself, drawn over it:
 *  - chapter gaps and SponsorBlock ranges on the bar,
 *  - a preview picture (YouTube's storyboard sheets, from the server) with the chapter title and time
 *    while you scrub, or while you hold left/right on a TV remote with the controls hidden.
 * Remote, full screen, controls hidden: ←/→ seek (faster the longer you hold, one seek when you let go),
 * (↑ shows the controls, like any key), 0-9 = 0-90 %, channel up/down = next/previous video.
 * Sheets are fetched only while scrubbing, a few kept in memory.
 */
@UnstableApi
class SeekExtras(private val activity: Activity, private val view: PlayerView, private val player: () -> Player?) {
    private class Level(val name: String, val w: Int, val h: Int, val cols: Int, val rows: Int, val interval: Double, val count: Int)

    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private val sheets = LruCache<String, Bitmap>(6)
    private val loading = mutableSetOf<String>()
    private var videoId: String? = null
    private var chapters: List<Pair<Long, String>> = emptyList()   // (start ms, title)
    private var levels: List<Level> = emptyList()
    private val isTV get() = (activity as? MainActivity)?.isTV == true

    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()

    private val timeBar: View? = view.findViewById(androidx.media3.ui.R.id.exo_progress)
    private val controller: ViewGroup? = view.findViewById(androidx.media3.ui.R.id.exo_controller)

    /** From the page: {id, chapters: [{start, title}], storyboards: [{level, width, height, cols, rows, interval, count}]}. */
    fun set(o: JSONObject) {
        videoId = o.optString("id")
        val ch = o.optJSONArray("chapters")
        chapters = (0 until (ch?.length() ?: 0)).mapNotNull { i -> ch!!.optJSONObject(i)?.let { (it.optDouble("start") * 1000).toLong() to it.optString("title") } }
            .sortedBy { it.first }.let { if (it.size < 2) emptyList() else it }
        val sb = o.optJSONArray("storyboards")
        levels = (0 until (sb?.length() ?: 0)).mapNotNull { i ->
            val s = sb!!.optJSONObject(i) ?: return@mapNotNull null
            val l = Level(s.optString("level"), s.optInt("width"), s.optInt("height"), s.optInt("cols"), s.optInt("rows"), s.optDouble("interval"), s.optInt("count"))
            if (l.w > 0 && l.cols > 0 && l.rows > 0 && l.interval > 0 && l.count > 0 && l.name.matches(Regex("sb\\d"))) l else null
        }
        sheets.evictAll()
        bars.invalidate()
    }

    // ------------------------------------------------------------ on the bar
    /** DefaultTimeBar's own rectangle for the bar line (a private field; the app isn't minified).
     *  If it can't be read, its geometry is worked out the way DefaultTimeBar 1.8.0 does. */
    private val progressField = runCatching {
        androidx.media3.ui.DefaultTimeBar::class.java.getDeclaredField("progressBar").apply { isAccessible = true }
    }.getOrNull()

    private fun lineInTimeBar(tb: View): RectF {
        (progressField?.get(tb) as? Rect)?.takeIf { it.width() > 0 }?.let { return RectF(it) }
        val pad = (dp(14) + 1) / 2                 // scrubber room (exo_styled_progress_dragged_thumb_size / 2)
        val barH = dp(2)                           // exo_styled_progress_bar_height, bar at the bottom
        val top = (tb.height - tb.paddingBottom - barH - max(pad - barH / 2, 0)).toFloat()
        return RectF((tb.paddingLeft + pad).toFloat(), top, (tb.width - tb.paddingRight - pad).toFloat(), top + barH)
    }

    /** Where the bar line is now, in the controller's coordinates: the time bar's position including
     *  any slide-in/out animation (translation), so the marks always sit on the line. */
    private fun barRect(): RectF? {
        val tb = timeBar ?: return null
        val c = controller ?: return null
        if (tb.width == 0 || !tb.isShown) return null
        var x = 0f
        var y = 0f
        var v: View = tb
        while (v !== c) {                          // up to the controller, adding each one's position
            x += v.x
            y += v.y
            v = v.parent as? View ?: return null
        }
        val line = lineInTimeBar(tb)
        line.offset(x, y)
        return line
    }

    private val bars = object : View(activity) {
        private val gap = Paint().apply { color = Color.BLACK }
        private val seg = Paint()
        override fun onDraw(canvas: Canvas) {
            val p = player() ?: return
            val dur = p.duration.takeIf { it > 0 } ?: return
            if (p.currentMediaItem?.mediaId != videoId) return
            val r = barRect() ?: return
            val w = r.width()
            val h = max(r.height(), dp(2).toFloat())
            if (Sponsor.markers && Sponsor.mediaId == videoId) {
                for (s in Sponsor.segments) {
                    seg.color = (s.color and 0x00FFFFFF) or (0xD9 shl 24)
                    val x0 = r.left + w * s.start / dur
                    val x1 = if (s.point) x0 + dp(3) else r.left + w * s.end / dur
                    canvas.drawRect(x0, r.top, max(x1, x0 + dp(2)), r.top + h, seg)
                }
            }
            for ((start, _) in chapters.drop(1)) {
                val x = r.left + w * start / dur
                canvas.drawRect(x - dp(1), r.top - dp(1), x + dp(1), r.top + h + dp(1), gap)
            }
        }
    }

    /** Follow the time bar every frame it moves, fades or changes (cheap: a few numbers compared). */
    private var last = ""
    private val follow = android.view.ViewTreeObserver.OnPreDrawListener {
        val tb = timeBar
        if (tb != null) {
            var y = 0f
            var a = tb.alpha
            var v: View? = tb
            while (v != null && v !== controller) {
                y += v.y
                a *= v.alpha
                v = v.parent as? View
            }
            val now = "${tb.x},$y,${tb.width},$a,${tb.isShown}"
            if (now != last) {
                last = now
                bars.alpha = a
                bars.invalidate()
            }
        }
        true
    }

    // ------------------------------------------------------------ the preview bubble
    private val thumb = object : View(activity) {
        var bitmap: Bitmap? = null
        var src = Rect()
        private val paint = Paint(Paint.FILTER_BITMAP_FLAG)
        override fun onDraw(canvas: Canvas) {
            val b = bitmap ?: return canvas.drawColor(Color.BLACK)
            canvas.drawBitmap(b, src, Rect(0, 0, width, height), paint)
        }
    }
    private val label = TextView(activity).apply {
        setTextColor(Color.WHITE); textSize = if (isTV) 22f else 13f; gravity = Gravity.CENTER; setShadowLayer(4f, 0f, 1f, Color.BLACK)
    }
    private val bubble = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        visibility = View.GONE
        val tw = if (isTV) dp(240) else dp(176)
        addView(thumb, LinearLayout.LayoutParams(tw, tw * 9 / 16).apply { bottomMargin = dp(4) })
        thumb.background = GradientDrawable().apply { setStroke(dp(2), Color.WHITE); cornerRadius = dp(6).toFloat() }
        thumb.clipToOutline = true
        addView(label, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
    }
    private val hideBubble = Runnable { bubble.visibility = View.GONE }

    init {
        controller?.addView(bars, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        controller?.viewTreeObserver?.addOnPreDrawListener(follow)
        view.addView(bubble, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        timeBar?.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> bars.invalidate() }
        // left/right on the focused bar: 10 s a press (Media3's default is a twentieth of the video, minutes on a long
        // one, which felt like jumping by chapters); held, faster the longer it's held, at a steady pace (heldStep)
        (timeBar as? androidx.media3.ui.DefaultTimeBar)?.setKeyTimeIncrement(10_000L)
        timeBar?.setOnKeyListener { _, code, e ->
            if ((code != KeyEvent.KEYCODE_DPAD_LEFT && code != KeyEvent.KEYCODE_DPAD_RIGHT) || e.action != KeyEvent.ACTION_DOWN) return@setOnKeyListener false
            val step = heldStep(e) ?: return@setOnKeyListener true   // (a repeat too soon after the last step: let it go by)
            (timeBar as? androidx.media3.ui.DefaultTimeBar)?.setKeyTimeIncrement(step)
            false   // (the bar takes it from here: its own scrubbing, then one seek)
        }
        (timeBar as? TimeBar)?.addListener(object : TimeBar.OnScrubListener {
            override fun onScrubStart(timeBar: TimeBar, position: Long) = show(position)
            override fun onScrubMove(timeBar: TimeBar, position: Long) = show(position)
            override fun onScrubStop(timeBar: TimeBar, position: Long, canceled: Boolean) {
                main.removeCallbacks(hideBubble)
                main.postDelayed(hideBubble, 300)
            }
        })
    }

    fun redraw() = bars.invalidate()

    private fun chapterAt(ms: Long) = chapters.lastOrNull { ms >= it.first }?.second

    private fun fmt(ms: Long): String {
        val s = ms / 1000
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
    }

    /** Show the bubble for a time: over the bar when the controls show, near the bottom otherwise. */
    private fun show(ms: Long) {
        val p = player() ?: return
        val dur = p.duration.takeIf { it > 0 } ?: return
        main.removeCallbacks(hideBubble)
        val title = chapterAt(ms)
        label.text = if (title.isNullOrEmpty()) fmt(ms) else "$title\n${fmt(ms)}"
        val lv = (if (isTV) levels.lastOrNull() else levels.firstOrNull())
        thumb.visibility = if (lv != null) View.VISIBLE else View.GONE
        if (lv != null) frame(lv, ms)
        bubble.visibility = View.VISIBLE
        bubble.measure(View.MeasureSpec.UNSPECIFIED, View.MeasureSpec.UNSPECIFIED)
        val r = barRect()
        val cx = if (r != null) r.left + r.width() * ms / dur else view.width * ms.toFloat() / dur
        val lp = bubble.layoutParams as FrameLayout.LayoutParams
        lp.gravity = Gravity.TOP or Gravity.START
        lp.leftMargin = (cx - bubble.measuredWidth / 2f).roundToInt().coerceIn(dp(8), max(dp(8), view.width - bubble.measuredWidth - dp(8)))
        val barTop = if (view.isControllerFullyVisible && r != null) r.top.roundToInt() else view.height - dp(40)
        lp.topMargin = max(dp(8), barTop - bubble.measuredHeight - dp(12))
        bubble.layoutParams = lp
    }

    private fun frame(lv: Level, ms: Long) {
        val per = lv.cols * lv.rows
        val i = (ms / 1000.0 / lv.interval).toInt()
        val sheet = (i / per).coerceIn(0, lv.count - 1)
        val k = (i - sheet * per).coerceIn(0, per - 1)
        val key = "$videoId/${lv.name}/$sheet"
        val b = sheets.get(key)
        thumb.bitmap = b
        if (b != null) {
            val fw = b.width / lv.cols
            val fh = b.height / lv.rows
            val col = k % lv.cols
            val row = k / lv.cols
            thumb.src = Rect(col * fw, row * fh, col * fw + fw, row * fh + fh)
        } else if (loading.add(key)) {
            val vid = videoId ?: return
            io.execute {
                val bmp = runCatching {
                    val bytes = Http.getBytes(activity, "/api/tv/storyboard/${Http.enc(vid)}/${lv.name}/$sheet")
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                }.getOrNull()
                main.post {
                    loading.remove(key)
                    if (bmp != null) {
                        sheets.put(key, bmp)
                        if (bubble.visibility == View.VISIBLE && vid == videoId) frame(lv, ms)
                    }
                }
            }
        }
        thumb.invalidate()
    }

    // ------------------------------------------------------------ the TV remote, controls hidden
    private var target = -1L
    private var heldKey = 0

    /** Holding left or right (the bar focused, or the controls hidden): how far this press moves, or null to skip a
     *  repeat that came too soon. The owner's pick (2026-11-04): faster the longer it's held, 10 s steps, then 30 s,
     *  then a minute and more on a long one (the owner, 2026-12-27: too slow), a step every STEP_MS whatever the remote's repeat rate (the QA report: at its 20 a second, flat
     *  10 s steps were 9 minutes in 3 seconds). */
    private var lastStep = 0L
    private fun heldStep(e: KeyEvent): Long? {
        if (e.repeatCount > 0 && e.eventTime - lastStep < STEP_MS) return null
        lastStep = e.eventTime
        val held = e.eventTime - e.downTime
        // a long video (a stream of 4 to 7 hours) goes up to a hundredth of itself a step, at most 5 min
        val top = ((player()?.duration ?: 0L) / 100).coerceIn(60_000L, 300_000L)
        return when { held < 1_000 -> 10_000L; held < 2_000 -> 30_000L; held < 3_500 -> 60_000L; else -> top }
    }

    /** True when the key was used. Called by MainActivity while the video fills the screen. */
    fun onKey(e: KeyEvent): Boolean {
        val p = player() ?: return false
        val dur = p.duration.takeIf { it > 0 } ?: 0L
        val code = e.keyCode
        when (code) {
            KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT -> {
                if (dur == 0L) return false
                if (e.action == KeyEvent.ACTION_DOWN) {
                    if (target < 0 || heldKey != code) target = p.currentPosition
                    heldKey = code
                    val step = heldStep(e) ?: return true   // hold for faster
                    target = (target + if (code == KeyEvent.KEYCODE_DPAD_LEFT) -step else step).coerceIn(0, dur)
                    show(target)
                } else if (e.action == KeyEvent.ACTION_UP && target >= 0) {
                    p.seekTo(target)   // one seek when you let go: the stream isn't refetched for every step
                    target = -1
                    heldKey = 0
                    main.removeCallbacks(hideBubble)
                    main.postDelayed(hideBubble, 900)
                }
                return true
            }
            in KeyEvent.KEYCODE_0..KeyEvent.KEYCODE_9 -> {
                if (dur == 0L) return false
                if (e.action == KeyEvent.ACTION_UP) {
                    val to = dur * (code - KeyEvent.KEYCODE_0) / 10
                    p.seekTo(to)
                    show(to)
                    main.postDelayed(hideBubble, 900)
                }
                return true
            }
            KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN -> {
                if (e.action == KeyEvent.ACTION_UP) NativeEvents.command(if (code == KeyEvent.KEYCODE_CHANNEL_UP) "next" else "previous")
                return true
            }
        }
        return false
    }

    val hasChapters get() = chapters.isNotEmpty()

    /** How long the chapter playing has left, in ms (its end: the next one's start, or the video's end); 0 with no
     *  chapters (the Sleep timer's "At the end of this chapter", the owner's n1, 2026-12-18). */
    fun chapterLeftMs(): Long {
        val p = player() ?: return 0
        if (chapters.isEmpty()) return 0
        val now = p.currentPosition
        val end = chapters.firstOrNull { it.first > now + 1500 }?.first ?: p.duration.takeIf { it > 0 } ?: return 0
        return (end - now).coerceAtLeast(0)
    }

    /** The chapters, to jump to one (the Chapters button on the player). */
    fun openChapters() { player()?.let { if (chapters.isNotEmpty()) chapterList(it) } }

    private fun chapterList(p: Player) {
        val now = p.currentPosition
        val names = chapters.map { "${fmt(it.first)}   ${it.second}" }.toTypedArray()
        val cur = chapters.indexOfLast { now >= it.first }.coerceAtLeast(0)
        MaterialAlertDialogBuilder(activity)
            .setTitle("Chapters")
            .setSingleChoiceItems(names, cur) { d, which ->
                p.seekTo(chapters[which].first)
                d.dismiss()
            }
            .show()
    }

    fun release() {
        controller?.viewTreeObserver?.takeIf { it.isAlive }?.removeOnPreDrawListener(follow)
        io.shutdownNow()
    }
}
