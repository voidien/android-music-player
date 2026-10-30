package app.encore.android

import android.content.ComponentName
import android.content.Context
import android.os.Handler
import android.os.Looper
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.MoreExecutors
import org.json.JSONObject

/**
 * The app's connection to PlaybackService. Turns the web page's requests into player calls,
 * and the player's state into messages for the page.
 */
@UnstableApi
class PlayerLink(private val context: Context, private val send: (JSONObject) -> Unit) {
    private var controller: MediaController? = null
    private val pending = mutableListOf<(MediaController) -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private var released = false
    private var attempts = 0

    /** While the app is out of sight, the page only needs news (song changes, pause), not a ticking clock. */
    var visible = true
        set(v) {
            field = v
            if (v) report()
        }

    fun connect() {
        val token = SessionToken(context, ComponentName(context, PlaybackService::class.java))
        val future = MediaController.Builder(context, token).buildAsync()
        future.addListener({
            val c = runCatching { future.get() }.getOrNull()
            if (c == null) {
                // the player service didn't start (rare): try again rather than silently never playing
                android.util.Log.w("Encore", "couldn't connect to the player (attempt ${attempts + 1})")
                if (!released && ++attempts < 5) main.postDelayed({ connect() }, 1_000L * attempts)
                return@addListener
            }
            attempts = 0
            if (released) {
                c.release()
                return@addListener
            }
            controller = c
            c.addListener(listener)
            pending.toList().forEach { it(c) }
            pending.clear()
            report()
        }, MoreExecutors.directExecutor())
    }

    fun release() {
        released = true
        main.removeCallbacksAndMessages(null)
        controller?.removeListener(listener)
        controller?.release()
        controller = null
    }

    private fun with(f: (MediaController) -> Unit) {
        val c = controller
        if (c != null) f(c) else pending.add(f)
    }

    private fun items(arr: org.json.JSONArray?): List<MediaItem> =
        if (arr == null) emptyList() else (0 until arr.length()).mapNotNull { i ->
            arr.optJSONObject(i)?.let { runCatching { Tracks.fromPage(it) }.getOrNull() }
        }

    fun setTrack(o: JSONObject) = with { c ->
        PlaybackService.radio = o.optBoolean("radio")
        PlaybackService.instance?.takeIf { it.casting }?.castState(null)   // playing here again: the music player back first
        val cur = o.optJSONObject("current")?.let { Tracks.fromPage(it) } ?: return@with
        c.setMediaItems(listOf(cur) + items(o.optJSONArray("upcoming")), 0, 0)
        c.prepare()
    }

    /** Replace what follows the current song, keeping any part that's unchanged (it may be loading). */
    fun setUpcoming(o: JSONObject) = with { c ->
        PlaybackService.radio = o.optBoolean("radio")
        val cur = c.currentMediaItem ?: return@with
        if (o.optString("current") != cur.mediaId) return@with
        val next = items(o.optJSONArray("upcoming"))
        val at = c.currentMediaItemIndex
        val have = (at + 1 until c.mediaItemCount).map { c.getMediaItemAt(it).mediaId }
        var same = 0
        while (same < have.size && same < next.size && have[same] == next[same].mediaId) same++
        if (same == have.size && same == next.size) return@with
        if (at + 1 + same < c.mediaItemCount) c.removeMediaItems(at + 1 + same, c.mediaItemCount)
        if (same < next.size) c.addMediaItems(next.subList(same, next.size))
        if (at > 0) c.removeMediaItems(0, at)   // songs already played: the page keeps those
    }

    fun play() = with { c ->
        if (c.playbackState == Player.STATE_IDLE) c.prepare()
        if (c.playbackState == Player.STATE_ENDED) c.seekTo(0)
        c.play()
    }

    fun pause() = with { it.pause() }
    fun seek(ms: Long) = with { it.seekTo(ms.coerceAtLeast(0)) }
    fun setVolume(v: Float) = with { it.volume = v.coerceIn(0f, 1f) }
    fun setRepeatOne(on: Boolean) = with { it.repeatMode = if (on) Player.REPEAT_MODE_ONE else Player.REPEAT_MODE_OFF }
    fun stop() = with {
        it.stop()
        it.clearMediaItems()
    }

    private val listener = object : Player.Listener {
        override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
            // moved on by itself, or from the notification / car: tell the page
            if (mediaItem != null && (reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO ||
                    reason == Player.MEDIA_ITEM_TRANSITION_REASON_SEEK)
            ) {
                send(JSONObject().put("type", "advanced").put("id", mediaItem.mediaId))
            }
        }

        override fun onEvents(player: Player, events: Player.Events) = report()
    }

    private val ticker = Runnable { report() }

    /** The player's state for the page: every half second while a song plays on screen, every 20s when hidden. */
    private fun report() {
        main.removeCallbacks(ticker)
        val c = controller ?: return
        val item = c.currentMediaItem ?: return
        val err = c.playerError
        val msg = JSONObject()
            .put("type", "state")
            .put("id", item.mediaId)
            .put("pos", c.currentPosition / 1000.0)
            .put("dur", if (c.duration > 0) c.duration / 1000.0 else 0.0)
            .put("pwr", c.playWhenReady)
            .put("buffering", c.playbackState == Player.STATE_BUFFERING)
            .put("ended", c.playbackState == Player.STATE_ENDED)
        if (err != null) {
            msg.put("error", err.message ?: err.errorCodeName)
            msg.put("code", if (err.errorCode in 2000..2999) 2 else 4)
        }
        send(msg)
        if (c.isPlaying || c.playbackState == Player.STATE_BUFFERING) main.postDelayed(ticker, if (visible) 500 else 20_000)
    }
}
