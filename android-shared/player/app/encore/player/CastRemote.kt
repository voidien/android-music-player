package app.encore.player

import android.net.Uri
import android.os.Looper
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.SimpleBasePlayer
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaSession
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import org.json.JSONObject

/**
 * Casting to another screen, as a "player" for the notification and lock screen: it shows what the screen is playing
 * (the page tells it: Cast in web/app.js and web-tv/app.js) and its buttons go back to the page, which sends them to
 * the screen. It plays nothing itself. Main thread only.
 *
 * mediaType: what the notification says it is (MediaMetadata.MEDIA_TYPE_MUSIC for songs, MEDIA_TYPE_VIDEO for videos).
 */
@UnstableApi
class CastRemote(private val page: Page, private val mediaType: Int) : SimpleBasePlayer(Looper.getMainLooper()) {
    private var info: JSONObject? = null

    /** From the page: {screen, title, artist (music) or channel (Encore TV), art, playing, pos, dur (ms), live}, or null
     *  (casting ended). */
    fun set(o: JSONObject?) {
        info = o
        invalidateState()
    }

    val active get() = info != null

    /** The page's casting changed: while it casts, the session stands for the screen (so the notification and lock
     *  screen, the very same ones as for something playing here, show and drive it) and the app's own player pauses;
     *  after, the session has the app's player back. */
    fun show(o: JSONObject?, session: MediaSession?, own: Player, local: Player) {
        val s = session ?: return
        set(o)
        if (o != null && s.player !== this) {
            local.pause()
            s.player = this
        } else if (o == null && s.player === this) {
            s.player = own
        }
    }

    private fun send(cmd: String, at: Long? = null) {
        val m = JSONObject().put("type", "cast").put("cmd", cmd)
        if (at != null) m.put("at", at)
        page.emit(m)
    }

    override fun getState(): State {
        val o = info
        val commands = Player.Commands.Builder().addAll(
            Player.COMMAND_PLAY_PAUSE, Player.COMMAND_STOP, Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM,
            Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
            Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
            Player.COMMAND_GET_CURRENT_MEDIA_ITEM, Player.COMMAND_GET_METADATA, Player.COMMAND_GET_TIMELINE,
        ).build()
        if (o == null) {
            return State.Builder().setAvailableCommands(commands).setPlaybackState(Player.STATE_IDLE).build()
        }
        val live = o.optBoolean("live")
        val by = o.optString("artist").ifBlank { o.optString("channel") }
        val meta = MediaMetadata.Builder()
            .setTitle(o.optString("title"))
            .setArtist(listOf(by, "on ${o.optString("screen")}").filter { it.isNotBlank() && it != "on " }.joinToString(" · "))
            .setArtworkUri(o.optString("art").takeIf { it.startsWith("http") }?.let { Uri.parse(it) })
            .setMediaType(mediaType)
            .build()
        val item = MediaItemData.Builder("cast")
            .setMediaItem(MediaItem.Builder().setMediaId("cast").setMediaMetadata(meta).build())
            .setDurationUs(if (live || o.optLong("dur") <= 0) C.TIME_UNSET else o.optLong("dur") * 1000)
            .setIsSeekable(!live)
            .setIsDynamic(live)
            .build()
        val playing = o.optBoolean("playing")
        return State.Builder()
            .setAvailableCommands(commands)
            .setPlaylist(listOf(item))
            .setCurrentMediaItemIndex(0)
            .setPlaybackState(Player.STATE_READY)
            .setPlayWhenReady(playing, Player.PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST)
            .setContentPositionMs(PositionSupplier.getExtrapolating(o.optLong("pos"), if (playing) 1f else 0f))
            .build()
    }

    override fun handleSetPlayWhenReady(playWhenReady: Boolean): ListenableFuture<*> {
        info?.put("playing", playWhenReady)
        send(if (playWhenReady) "resume" else "pause")
        return Futures.immediateVoidFuture()
    }

    override fun handleSeek(mediaItemIndex: Int, positionMs: Long, seekCommand: Int): ListenableFuture<*> {
        when (seekCommand) {
            Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM -> send("next")
            Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM -> send("previous")
            else -> {
                info?.put("pos", positionMs)
                send("seek", positionMs)
            }
        }
        return Futures.immediateVoidFuture()
    }

    override fun handleStop(): ListenableFuture<*> {
        send("stop")
        info = null
        return Futures.immediateVoidFuture()
    }
}
