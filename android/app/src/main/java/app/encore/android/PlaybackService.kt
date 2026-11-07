package app.encore.android

import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.media3.common.C
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionParameters
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.session.MediaLibraryService
import androidx.media3.session.MediaSession
import app.encore.player.StallWatch
import app.encore.player.CastRemote
import app.encore.player.PagePlayer
import app.encore.player.PlayerParts
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONArray
import org.json.JSONObject

/**
 * Encore's music player. It keeps playing with the screen off and the app closed, shows the
 * notification / lock screen controls, and is what Android Auto and Bluetooth talk to.
 * The web page decides what plays (see NativeAudio in app.js); this plays it.
 * Made of the player parts both apps share (android-shared/player: PlayerParts, PagePlayer, CastRemote).
 */
@UnstableApi
class PlaybackService : MediaLibraryService() {
    private var session: MediaLibrarySession? = null
    private lateinit var exo: ExoPlayer
    private val main = Handler(Looper.getMainLooper())
    private var stall: StallWatch? = null

    override fun onCreate() {
        super.onCreate()
        exo = PlayerParts.exo(
            this,
            PlayerParts.sources(this, OfflineCache.playbackFactory(this)),
            // keep up to ten minutes ahead, so a dropped connection with the screen off doesn't stop the song
            PlayerParts.ahead(60_000, 600_000),
            C.AUDIO_CONTENT_TYPE_MUSIC,
        )
        instance = this
        setOffload(true)
        VizTap.audioSession = exo.audioSessionId
        exo.addAnalyticsListener(object : AnalyticsListener {
            override fun onAudioSessionIdChanged(eventTime: AnalyticsListener.EventTime, audioSessionId: Int) {
                VizTap.audioSession = audioSessionId
            }
        })
        exo.addListener(object : Player.Listener {
            override fun onEvents(player: Player, events: Player.Events) {
                updateSnapshot()
                if (events.containsAny(Player.EVENT_MEDIA_ITEM_TRANSITION, Player.EVENT_TIMELINE_CHANGED)) moreRadio()
                if (events.containsAny(Player.EVENT_MEDIA_ITEM_TRANSITION, Player.EVENT_IS_PLAYING_CHANGED) && !casting) remember()
                main.removeCallbacks(ticker)
                if (player.isPlaying) main.postDelayed(ticker, 2_000)
            }
        })
        // a song stuck loading for 12 s, or the network changed: loading again from the same spot (Encore TV's player
        // had it: the owner's pick, 2026-11-07, one player underneath both)
        stall = StallWatch(this, exo, main, "Encore") { _, _ -> }.also { it.start() }
        // next / previous: the songs held here first, then the page's queue
        musicPlayer = PagePlayer(exo, NativeEvents, holdsQueue = true)
        session = MediaLibrarySession.Builder(this, musicPlayer, Library(this))
            .setSessionActivity(PlayerParts.openApp(this, MainActivity::class.java))
            .setBitmapLoader(PlayerParts.pictures(Http.dataSourceFactory()))
            .build()
        setMediaNotificationProvider(PlayerParts.notifications(this, R.drawable.ic_notification))
        updateSnapshot()
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaLibrarySession? = session

    // ---- casting to another screen: the session's player is swapped for one that stands for the screen,
    // so the notification and lock screen (the very same ones as for a song here) show and drive it.
    // The phone plays nothing meanwhile (the page stopped it); the music player comes back after.
    private val castRemote by lazy { CastRemote(NativeEvents, MediaMetadata.MEDIA_TYPE_MUSIC) }
    private lateinit var musicPlayer: Player
    val casting get() = session?.player === castRemote

    fun castState(o: JSONObject?) = castRemote.show(o, session, musicPlayer, exo)

    // ---- with the page closed (the app swiped away), Autoplay goes on here: when the queue runs low,
    // similar songs come from the server (the same radio the page asks for). The page takes them over when it opens.
    private val radioBusy = AtomicBoolean(false)

    private fun moreRadio() {
        if (NativeEvents.pageOpen || !radio || casting || exo.mediaItemCount == 0) return
        if (exo.mediaItemCount - exo.currentMediaItemIndex - 1 > 1) return
        val seed = exo.currentMediaItem?.mediaId ?: return
        val base = Prefs.server(this) ?: return
        if (!radioBusy.compareAndSet(false, true)) return
        val have = (0 until exo.mediaItemCount).map { exo.getMediaItemAt(it).mediaId }.toSet()
        Thread {
            val add = runCatching {
                val arr = Http.getJson(this, "/api/radio?id=${Http.enc(seed)}").optJSONArray("tracks") ?: JSONArray()
                (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }
                    .filter { it.optString("id") !in have }
                    .mapNotNull { Tracks.fromApi(base, it) }
            }.getOrDefault(emptyList())
            main.post {
                radioBusy.set(false)
                if (add.isNotEmpty() && !NativeEvents.pageOpen && instance === this) exo.addMediaItems(add)
            }
        }.start()
    }

    /** Keep what's queued and where it is, for Play after the app was closed or the phone restarted (Library.onPlaybackResumption). */
    private fun remember() {
        val at = exo.currentMediaItemIndex
        if (exo.mediaItemCount == 0 || at < 0) return
        val songs = JSONArray()
        for (i in at until minOf(exo.mediaItemCount, at + 200)) {
            val it = exo.getMediaItemAt(i)
            val m = it.mediaMetadata
            songs.put(JSONObject().put("id", it.mediaId).put("url", it.localConfiguration?.uri?.toString() ?: "")
                .put("title", m.title?.toString() ?: "").put("artist", m.artist?.toString() ?: "").put("album", m.albumTitle?.toString() ?: "")
                .put("duration", (m.durationMs ?: 0L) / 1000).put("track", m.extras?.getString(Tracks.TRACK) ?: ""))
        }
        Prefs.setLastQueue(this, JSONObject().put("songs", songs).put("pos", exo.currentPosition))
    }

    /** The app was swiped away: keep going if music is playing, otherwise stop. */
    override fun onTaskRemoved(rootIntent: Intent?) = PlayerParts.swipedAway(this, exo)

    override fun onDestroy() {
        if (!casting) remember()
        stall?.stop()
        main.removeCallbacksAndMessages(null)
        NativeEvents.snapshot = null
        VizTap.stop()
        VizTap.audioSession = 0
        instance = null
        exo.release()   // (the session's player may be the stand-in for a screen being cast to, not this one)
        session?.release()
        session = null
        super.onDestroy()
    }

    /** While a song plays, keep the snapshot fresh; when paused there's nothing to update. */
    private val ticker: Runnable = object : Runnable {
        override fun run() {
            updateSnapshot()
            if (exo.isPlaying) main.postDelayed(this, 2_000)
        }
    }

    private fun updateSnapshot() {
        val item = exo.currentMediaItem
        if (item == null) {
            NativeEvents.snapshot = null
            return
        }
        val tracks = JSONArray()
        for (i in 0 until exo.mediaItemCount) tracks.put(Tracks.trackOf(exo.getMediaItemAt(i)) ?: JSONObject.NULL)
        NativeEvents.snapshot = JSONObject()
            .put("id", item.mediaId)
            .put("url", item.localConfiguration?.uri?.toString() ?: "")
            .put("pos", exo.currentPosition / 1000.0)
            .put("dur", if (exo.duration > 0) exo.duration / 1000.0 else 0.0)
            .put("playing", exo.playWhenReady && exo.playbackState != Player.STATE_ENDED)
            .put("index", exo.currentMediaItemIndex)
            .put("tracks", tracks)
        NativeEvents.snapshotAt = System.currentTimeMillis()
    }

    /** Whether the low-power audio chip mode is on (it's off while the visualizer listens). */
    var offloadOn: Boolean? = null
        private set

    /**
     * Let the phone's low-power audio chip decode the music where it can (AAC on most phones),
     * so the main processor sleeps between buffers. Off while the visualizer needs to hear it.
     *
     * Switching rebuilds the player's audio output, and on its own the player then carries on
     * from wherever its decoder had got to, which is seconds away from what you were hearing
     * (the chip holds a lot of audio). So note the spot you're hearing first and go back to it
     * exactly. Returns true if the mode actually changed.
     */
    fun setOffload(on: Boolean): Boolean {
        if (offloadOn == on) return false
        val first = offloadOn == null
        offloadOn = on
        val heard = exo.currentPosition
        val index = exo.currentMediaItemIndex
        val mode = if (on) TrackSelectionParameters.AudioOffloadPreferences.AUDIO_OFFLOAD_MODE_ENABLED
        else TrackSelectionParameters.AudioOffloadPreferences.AUDIO_OFFLOAD_MODE_DISABLED
        exo.trackSelectionParameters = exo.trackSelectionParameters.buildUpon()
            .setAudioOffloadPreferences(
                TrackSelectionParameters.AudioOffloadPreferences.Builder()
                    .setAudioOffloadMode(mode)
                    .setIsGaplessSupportRequired(false)
                    .setIsSpeedChangeSupportRequired(false)
                    .build(),
            )
            .build()
        if (!first && exo.mediaItemCount > 0 && exo.playbackState != Player.STATE_IDLE) exo.seekTo(index, heard)
        return true
    }

    companion object {
        @Volatile
        var instance: PlaybackService? = null

        /** The page's Autoplay is on for what's queued (it says so with the songs it hands over). */
        @Volatile
        var radio = false
    }
}
