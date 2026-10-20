package app.encore.tv

import android.os.SystemClock
import androidx.media3.common.Player
import org.json.JSONObject

/**
 * SponsorBlock in the app: the web page hands over the current video's segments, already
 * labelled with what to do (Account page → SponsorBlock), and PlaybackService checks the
 * position a few times a second while playing, so sponsors are skipped with the screen off too.
 * "button" segments and the highlight show a button over the video (MainActivity).
 * Everything here runs on the main thread.
 */
object Sponsor {
    class Seg(val id: String, val start: Long, val end: Long, val category: String, val label: String, val auto: Boolean, val color: Int) {
        val point get() = category == "poi_highlight"
    }

    /** What the video view should offer now: a Skip / Jump button, or "Skipped …, Undo". */
    class Offer(val text: String, val seg: Seg, val to: Long, val undo: Boolean)

    var mediaId: String? = null
        private set
    var segments: List<Seg> = emptyList()
        private set
    var markers = true
        private set
    private val undone = mutableSetOf<String>()
    private var setAt = 0L
    private var lastSkip: Pair<Seg, Long>? = null   // (segment, when) for the Undo button

    /** MainActivity: show this offer (null = nothing). Also told when segments change (markers). */
    var ui: ((Offer?) -> Unit)? = null
    var onSegments: (() -> Unit)? = null
    private var shown: Offer? = null

    /** From the page: {id, markers, items: [{id, start, end, category, label, action, color}]}, or null. */
    fun set(o: JSONObject?) {
        undone.clear()
        lastSkip = null
        setAt = SystemClock.elapsedRealtime()
        mediaId = o?.optString("id")?.takeIf { it.isNotEmpty() }
        markers = o?.optBoolean("markers", true) ?: true
        val items = o?.optJSONArray("items")
        segments = (0 until (items?.length() ?: 0)).mapNotNull { i ->
            val s = items!!.optJSONObject(i) ?: return@mapNotNull null
            val action = s.optString("action")
            if (action != "auto" && action != "button") return@mapNotNull null
            Seg(
                s.optString("id"), (s.optDouble("start") * 1000).toLong(), (s.optDouble("end") * 1000).toLong(),
                s.optString("category"), s.optString("label").ifEmpty { "segment" }, action == "auto",
                runCatching { android.graphics.Color.parseColor(s.optString("color")) }.getOrDefault(android.graphics.Color.YELLOW),
            )
        }
        offer(null)
        onSegments?.invoke()
    }

    private fun offer(o: Offer?) {
        if (o?.text == shown?.text && o?.seg === shown?.seg) return
        shown = o
        ui?.invoke(o)
    }

    /** PlaybackService, a few times a second while playing (and after seeks). */
    fun check(p: Player) {
        val id = p.currentMediaItem?.mediaId
        if (id == null || id != mediaId || segments.isEmpty()) return offer(null)
        val pos = p.currentPosition
        val now = SystemClock.elapsedRealtime()
        var show: Offer? = lastSkip?.takeIf { now - it.second < 5_000 }?.let { (s, _) -> Offer("Skipped ${s.label.lowercase()} · Undo", s, s.start, true) }
        for (s in segments) {
            if (s.id in undone) continue
            if (s.point) {
                if (pos < s.start - 1_000 && now - setAt < 10_000 && show == null) show = Offer("Jump to highlight", s, s.start, false)
                continue
            }
            if (pos < s.start || pos >= s.end - 300) continue
            if (s.auto) {
                p.seekTo(s.end.coerceAtMost(if (p.duration > 0) p.duration else Long.MAX_VALUE))
                lastSkip = s to now
                show = Offer("Skipped ${s.label.lowercase()} · Undo", s, s.start, true)
                break
            }
            show = Offer("Skip ${s.label.lowercase()}", s, s.end, false)
        }
        offer(show)
    }

    /** The button was pressed. */
    fun act(o: Offer, p: Player) {
        undone.add(o.seg.id)
        if (o.undo) lastSkip = null
        p.seekTo(o.to)
        offer(null)
    }
}
