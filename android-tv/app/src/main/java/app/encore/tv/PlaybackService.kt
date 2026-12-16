package app.encore.tv

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.display.DisplayManager
import android.media.AudioManager
import android.view.Display
import android.os.Handler
import android.os.Looper
import androidx.media3.common.C
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.MimeTypes
import androidx.media3.common.audio.AudioProcessor
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.text.TextOutput
import androidx.media3.exoplayer.text.TextRenderer
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import app.encore.player.StallWatch
import app.encore.player.CastRemote
import app.encore.player.PagePlayer
import app.encore.player.PlayerParts

/**
 * Encore TV's video player (adapted from the Encore music app's PlaybackService). It keeps
 * going with the screen off and the app closed (as sound only), shows the notification and
 * lock-screen controls, and answers the TV remote's media keys. The web page decides what
 * plays (NativeEngine in web-tv/app.js); this plays it, with every byte from the server.
 * Made of the player parts both apps share (android-shared/player: PlayerParts, PagePlayer, CastRemote).
 */
@UnstableApi
class PlaybackService : MediaSessionService() {
    private var session: MediaSession? = null
    private lateinit var exo: ExoPlayer
    private val main = Handler(Looper.getMainLooper())

    /** SponsorBlock: look at the position four times a second while playing (screen off too). */
    private val sponsorTick = object : Runnable {
        override fun run() {
            Sponsor.check(exo)
            if (exo.isPlaying) main.postDelayed(this, 250)
        }
    }

    override fun onCreate() {
        super.onCreate()
        Sync.setAudioMs(Prefs.audioDelay(this))   // (this device's audio delay: a receiver or Bluetooth that lags)
        // video decoded in hardware (Decoders.hardwareFirst); the server only sends codecs the hardware has
        // (the audio goes out through the Sound tools: SoundSink, SoundProcessor; Off: exactly as before)
        val renderers = object : DefaultRenderersFactory(this) {
            override fun buildAudioSink(context: Context, enableFloatOutput: Boolean, enableAudioTrackPlaybackParams: Boolean): AudioSink =
                SoundSink(DefaultAudioSink.Builder(context)
                    .setEnableFloatOutput(enableFloatOutput)
                    .setEnableAudioTrackPlaybackParams(enableAudioTrackPlaybackParams)
                    .setAudioProcessors(arrayOf<AudioProcessor>(SoundProcessor()))
                    .build())

            // subtitles earlier or later (Sync: Audio & subtitles → Subtitle timing); karaoke effects tidied (CueTidy)
            override fun buildTextRenderers(context: Context, output: TextOutput, outputLooper: Looper, extensionRendererMode: Int,
                                            out: java.util.ArrayList<Renderer>) {
                out.add(ShiftedText(TextRenderer(CueTidy.output(output), outputLooper)))
            }
        }.setMediaCodecSelector(Decoders.hardwareFirst).setEnableDecoderFallback(true)
        exo = PlayerParts.exo(
            this,
            // .mpd items play as DASH (all qualities); the rest as one plain file
            // (and a version with English sound borrowed from another one: both merged, BorrowedAudio.kt)
            // (and what's just played kept a while, for a jump back: KeepBehind.kt)
            // (Dolby Vision 5 and 7 on a device without its decoder: their base layer, never a black picture: DvFallback)
            // (and Live TV's playlist given time to go on after its tuner starts again: LivePatience)
            KeepBehind.Factory(BorrowingSourceFactory(LivePatience(PlayerParts.sources(this, Http.dataSourceFactory(), DvFallback.extractors(this)), Http.dataSourceFactory()))),
            // a minute ahead is plenty for video, and keeps memory in check on TV boxes; up to 20 s behind, so ⏪ plays
            // from memory (KeepBehind: what's ahead comes first; always to a keyframe, so a jump back can start there)
            PlayerParts.ahead(30_000, 60_000, KeepBehind.BACK_MS),
            C.AUDIO_CONTENT_TYPE_MOVIE,
            renderers,
        )
        exo.addListener(object : Player.Listener {
            override fun onEvents(player: Player, events: Player.Events) {
                main.removeCallbacks(sponsorTick)
                main.post(sponsorTick)
            }
        })
        // which decoder plays the picture, for Stats (a Dolby Vision one, or the plain HEVC under it)
        exo.addAnalyticsListener(object : AnalyticsListener {
            override fun onVideoDecoderInitialized(eventTime: AnalyticsListener.EventTime, decoderName: String,
                                                   initializedTimestampMs: Long, initializationDurationMs: Long) {
                videoDecoder = decoderName
            }
            // (and none once it's gone: Stats said the last file's HEVC decoder for a VC-1 one with no picture)
            override fun onVideoDisabled(eventTime: AnalyticsListener.EventTime, decoderCounters: androidx.media3.exoplayer.DecoderCounters) {
                videoDecoder = null
            }
        })
        // a video stuck loading, or the network changed: loading again from the same spot (shared with the music app)
        stall = StallWatch(this, exo, main, "EncoreTV") { id, why -> NativeEvents.stall(id, why) }.also { it.start() }
        // next / previous: always the page's (one video at a time here)
        tvPlayer = PagePlayer(exo, NativeEvents, holdsQueue = false)
        session = MediaSession.Builder(this, tvPlayer)
            .setSessionActivity(PlayerParts.openApp(this, MainActivity::class.java))
            .setBitmapLoader(PlayerParts.pictures(Http.dataSourceFactory()))
            .setCallback(Controllers())
            .build()
        instance = this
        watchTvPower()
        setMediaNotificationProvider(PlayerParts.notifications(this, R.drawable.ic_notification))
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    // ---- casting to a TV: the session's player is swapped for one that stands for the TV, so the
    // notification and lock screen (the very same ones as for a video here) show and drive the TV.
    // The phone plays nothing meanwhile (the page stopped it); the video player comes back after.
    private val castRemote by lazy { CastRemote(NativeEvents, MediaMetadata.MEDIA_TYPE_VIDEO) }
    private lateinit var tvPlayer: Player
    val casting get() = session?.player === castRemote

    fun castState(o: org.json.JSONObject?) = castRemote.show(o, session, tvPlayer, exo)

    private var stall: StallWatch? = null

    // ---- TV boxes: pause when the TV is switched off (no polling: Android tells us)
    private val isTV by lazy {
        (getSystemService(UI_MODE_SERVICE) as android.app.UiModeManager).currentModeType == android.content.res.Configuration.UI_MODE_TYPE_TELEVISION
    }

    private fun tvOff(why: String) {
        if (exo.playWhenReady && Prefs.pauseWhenTvOff(this)) {
            android.util.Log.i("EncoreTV", "TV off ($why): pausing")
            exo.pause()
        }
    }

    /** The box goes to standby with the TV (HDMI-CEC), or the TV stops listening on HDMI. */
    private val offReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                Intent.ACTION_SCREEN_OFF -> tvOff("standby")
                AudioManager.ACTION_HDMI_AUDIO_PLUG ->
                    if (intent.getIntExtra(AudioManager.EXTRA_AUDIO_PLUG_STATE, 1) == 0 && !isInitialStickyBroadcast) tvOff("HDMI")
            }
        }
    }

    /** The HDMI display itself switching off. */
    private val displayListener = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(displayId: Int) {}
        override fun onDisplayRemoved(displayId: Int) {}
        override fun onDisplayChanged(displayId: Int) {
            val d = (getSystemService(DISPLAY_SERVICE) as DisplayManager).getDisplay(displayId) ?: return
            if (displayId == Display.DEFAULT_DISPLAY && d.state == Display.STATE_OFF) tvOff("display")
        }
    }

    private fun watchTvPower() {
        if (!isTV) return
        val f = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(AudioManager.ACTION_HDMI_AUDIO_PLUG)
        }
        androidx.core.content.ContextCompat.registerReceiver(this, offReceiver, f, androidx.core.content.ContextCompat.RECEIVER_NOT_EXPORTED)
        (getSystemService(DISPLAY_SERVICE) as DisplayManager).registerDisplayListener(displayListener, main)
        watching = true
    }

    private var watching = false

    /** The app was swiped away: keep going if something is playing, otherwise stop. */
    override fun onTaskRemoved(rootIntent: Intent?) = PlayerParts.swipedAway(this, exo)

    override fun onDestroy() {
        instance = null
        main.removeCallbacksAndMessages(null)
        stall?.stop()
        if (watching) {
            runCatching { unregisterReceiver(offReceiver) }
            runCatching { (getSystemService(DISPLAY_SERVICE) as DisplayManager).unregisterDisplayListener(displayListener) }
        }
        session?.release()
        exo.release()   // (the session may be standing for a TV just now: the video player is released either way)
        session = null
        super.onDestroy()
    }

    /**
     * Encore TV itself and the device's own apps (TV launcher, remote, Assistant, Bluetooth, system media
     * controls) get everything. Any other app may only play / pause / seek / skip what's on (like the
     * music app's Library.onConnect): it can't read the queue or start other videos.
     */
    private inner class Controllers : MediaSession.Callback {
        override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult {
            if (PlayerParts.trusted(this@PlaybackService, controller, setOf("com.android.systemui"))) {
                return super.onConnect(session, controller)
            }
            val player = Player.Commands.Builder().addAll(
                Player.COMMAND_PLAY_PAUSE, Player.COMMAND_STOP,
                Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM, Player.COMMAND_SEEK_BACK, Player.COMMAND_SEEK_FORWARD,
                Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
                Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
                Player.COMMAND_GET_CURRENT_MEDIA_ITEM, Player.COMMAND_GET_METADATA,
            ).build()
            return PlayerParts.limited(session, player)
        }
    }

    /** Sound turned on or off (Sound.kt): a Dolby / DTS track this device can decode goes from being sent to the TV or
     *  receiver as it is to being decoded here, where the tools work on it (or back). The audio output only decides
     *  that as the audio starts: the audio is switched off and on again (the picture plays on). Main thread. */
    fun soundRouting() {
        val f = exo.audioFormat ?: return
        val mime = f.sampleMimeType ?: return
        if (mime == MimeTypes.AUDIO_RAW || mime !in Sound.bitstreamable || !Sound.canDecode(mime)) return
        val p = exo.trackSelectionParameters
        if (p.disabledTrackTypes.contains(C.TRACK_TYPE_AUDIO)) return
        exo.trackSelectionParameters = p.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, true).build()
        main.postDelayed({
            exo.trackSelectionParameters = exo.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, false).build()
        }, 400)
    }

    companion object {
        /** The running service (MainActivity's Bridge tells it about casting). Main thread only. */
        var instance: PlaybackService? = null
            private set

        /** The video decoder the player opened last (Stats). */
        @Volatile
        var videoDecoder: String? = null
    }
}
