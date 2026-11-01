package app.encore.tv

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.MoreExecutors
import org.json.JSONObject

/**
 * The app's connection to PlaybackService (adapted from the Encore music app). Turns the web
 * page's requests into player calls, and the player's state into messages for the page.
 */
@UnstableApi
class PlayerLink(private val context: Context, private val send: (JSONObject) -> Unit) {
    var controller: MediaController? = null
        private set
    private val pending = mutableListOf<(MediaController) -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private var released = false
    private var attempts = 0
    private var endedSent: String? = null

    /** Called when the controller is ready (MainActivity attaches the video view to it). */
    var onReady: ((MediaController) -> Unit)? = null

    /** Sound only: asked by the page, or because the app went out of sight. */
    private var audioOnlyAsked = false
    var hidden = false
        set(v) {
            field = v
            applyTracks()
            if (!v) report()
        }

    fun connect() {
        val token = SessionToken(context, ComponentName(context, PlaybackService::class.java))
        val future = MediaController.Builder(context, token).buildAsync()
        future.addListener({
            val c = runCatching { future.get() }.getOrNull()
            if (c == null) {
                // the player service didn't start (rare): try again rather than silently never playing
                android.util.Log.w("EncoreTV", "couldn't connect to the player (attempt ${attempts + 1})")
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
            onReady?.invoke(c)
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

    /** A video from the page: {id, kind: dash|hls|progressive, live, url, audio, title, channel, art, duration, startMs,
     *  mime (a movie's file from the profile's addon: "video/x-matroska", "video/mp4"…; ExoPlayer looks inside the file without it)}. */
    fun play(o: JSONObject) = with { c ->
        PlaybackService.instance?.takeIf { it.casting }?.castState(null)   // playing here again: the video player back first
        val kind = o.optString("kind")
        val dash = kind == "dash"
        val live = o.optBoolean("live")
        val meta = MediaMetadata.Builder()
            .setTitle(o.optString("title"))
            .setArtist(o.optString("channel"))
            .setArtworkUri(o.optString("art").takeIf { it.isNotEmpty() }?.let { Uri.parse(it) })
            .setDurationMs(o.optLong("duration").takeIf { it > 0 }?.let { it * 1000 })
            .setMediaType(MediaMetadata.MEDIA_TYPE_VIDEO)
            .setIsPlayable(true)
            .setIsBrowsable(false)
            .build()
        val item = MediaItem.Builder()
            .setMediaId(o.getString("id"))
            .setUri(o.getString("url"))
            .setMimeType(if (dash) MimeTypes.APPLICATION_MPD else if (kind == "hls") MimeTypes.APPLICATION_M3U8
                else o.optString("mime").takeIf { it == MimeTypes.VIDEO_MATROSKA || it == MimeTypes.VIDEO_MP4 || it == MimeTypes.VIDEO_WEBM })
            .setMediaMetadata(meta)
            .build()
        endedSent = null
        // the picture on (unless sound only is wanted): an older copy of this screen may have left it off
        val off = audioOnlyAsked || hidden || audioOnlyChosen
        if (c.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_VIDEO) != off) {
            c.trackSelectionParameters = c.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, off).build()
        }
        if (live) c.setMediaItem(item) else c.setMediaItem(item, o.optLong("startMs").coerceAtLeast(0))   // live: from the live edge
        c.prepare()
        c.play()
    }

    fun resume() = with { c ->
        if (c.playbackState == Player.STATE_IDLE) c.prepare()
        if (c.playbackState == Player.STATE_ENDED) c.seekTo(0)
        c.play()
    }

    fun pause() = with { it.pause() }
    fun seek(ms: Long) = with { it.seekTo(ms.coerceAtLeast(0)) }
    fun stop() = with {
        it.stop()
        it.clearMediaItems()
    }

    /** The quality asked for: 0 = automatic. */
    var quality = 0
        private set

    /** 0 = automatic (never bigger than the screen); otherwise the video height to stick to
     *  (720, 1080…), even a bigger one than the screen (1440p on a 1080p phone: sharper). */
    @Suppress("DEPRECATION")
    fun setQuality(height: Int) = with { c ->
        quality = height
        val b = c.trackSelectionParameters.buildUpon()
        if (height > 0) b.setMaxVideoSize(Int.MAX_VALUE, height).setMinVideoSize(0, height).clearViewportSizeConstraints()
        else b.clearVideoSizeConstraints().setMinVideoSize(0, 0).setViewportSizeToPhysicalDisplaySize(context, true)
        c.trackSelectionParameters = b.build()
    }

    /** Sound only, picked on the player (kept for the next videos too, until picked off again). */
    var audioOnlyChosen = false
        private set

    fun chooseAudioOnly(on: Boolean) {
        audioOnlyChosen = on
        applyTracks()
        report()
    }

    fun setAudioOnly(on: Boolean) {
        audioOnlyAsked = on
        applyTracks()
        report()
    }

    /** With no picture wanted, turn the video track off so it isn't downloaded at all. */
    private fun applyTracks() = with { c ->
        val off = audioOnlyAsked || hidden || audioOnlyChosen
        if (c.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_VIDEO) == off) return@with
        c.trackSelectionParameters = c.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, off).build()
    }

    private val listener = object : Player.Listener {
        override fun onEvents(player: Player, events: Player.Events) = report()

        override fun onPlayerError(error: PlaybackException) {
            val id = controller?.currentMediaItem?.mediaId ?: return
            val why = when (error.errorCode) {
                in 2000..2999 -> "Couldn't load the video from your server (${error.errorCodeName})"
                in 4000..4999 -> "This phone or TV can't decode this video (${error.errorCodeName})"
                else -> error.message ?: error.errorCodeName
            }
            send(JSONObject().put("type", "error").put("id", id).put("message", why))
        }
    }

    private val ticker = Runnable { report() }

    /** The player's state for the page: twice a second while playing on screen, every 20s otherwise. */
    private fun report() {
        main.removeCallbacks(ticker)
        val c = controller ?: return
        val item = c.currentMediaItem ?: return
        if (item.mediaId == "cast") return   // (casting: the session stands for the TV, not this phone's video)
        send(
            JSONObject()
                .put("type", "state")
                .put("id", item.mediaId)
                .put("pos", c.currentPosition / 1000.0)
                .put("dur", if (c.duration > 0) c.duration / 1000.0 else 0.0)
                .put("playing", c.playWhenReady && c.playbackState != Player.STATE_ENDED)
                .put("buffering", c.playbackState == Player.STATE_BUFFERING)
                .put("audioOnly", audioOnlyAsked),
        )
        if (c.playbackState == Player.STATE_ENDED && endedSent != item.mediaId) {
            endedSent = item.mediaId
            send(JSONObject().put("type", "ended").put("id", item.mediaId))
        }
        if (c.isPlaying || c.playbackState == Player.STATE_BUFFERING) main.postDelayed(ticker, if (hidden) 20_000 else 500)
    }
}
