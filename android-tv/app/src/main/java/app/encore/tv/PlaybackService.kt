package app.encore.tv

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.display.DisplayManager
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.Network
import android.os.SystemClock
import android.view.Display
import android.os.Handler
import android.os.Looper
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.ForwardingPlayer
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.common.MimeTypes
import androidx.media3.common.audio.AudioProcessor
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.text.TextOutput
import androidx.media3.exoplayer.text.TextRenderer
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.datasource.DataSourceBitmapLoader
import androidx.media3.session.CacheBitmapLoader
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.google.common.util.concurrent.MoreExecutors
import java.util.concurrent.Executors

/**
 * Encore TV's video player (adapted from the Encore music app's PlaybackService). It keeps
 * going with the screen off and the app closed (as sound only), shows the notification and
 * lock-screen controls, and answers the TV remote's media keys. The web page decides what
 * plays (NativeEngine in web-tv/app.js); this plays it, with every byte from the server.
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
        exo = ExoPlayer.Builder(this, renderers)
            .setMediaSourceFactory(
                // .mpd items play as DASH (all qualities); the rest as one plain file
                // (and a version with English sound borrowed from another one: both merged, BorrowedAudio.kt)
                // (and what's just played kept a while, for a jump back: KeepBehind.kt)
                KeepBehind.Factory(
                    BorrowingSourceFactory(
                        DefaultMediaSourceFactory(this)
                            .setDataSourceFactory(Http.dataSourceFactory())
                            .setLoadErrorHandlingPolicy(DefaultLoadErrorHandlingPolicy(6)),
                    ),
                ),
            )
            .setLoadControl(
                // a minute ahead is plenty for video, and keeps memory in check on TV boxes; up to 20 s behind, so ⏪ plays
                // from memory (KeepBehind: what's ahead comes first; always to a keyframe, so a jump back can start there)
                DefaultLoadControl.Builder().setBufferDurationsMs(30_000, 60_000, 1_500, 3_000)
                    .setBackBuffer(KeepBehind.BACK_MS, true).build(),
            )
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(),
                true,
            )
            .setHandleAudioBecomingNoisy(true)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .build()
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        exo.addListener(object : Player.Listener {
            override fun onEvents(player: Player, events: Player.Events) {
                main.removeCallbacks(sponsorTick)
                main.post(sponsorTick)
                if (exo.playWhenReady && exo.playbackState == Player.STATE_BUFFERING) {
                    main.removeCallbacks(stallCheck)
                    main.postDelayed(stallCheck, 3_000)
                }
            }

            override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
                // pressed play after the phone changed networks while paused: fresh connections first
                if (playWhenReady && networkChanged) {
                    networkChanged = false
                    nudge("network changed while paused")
                }
            }
        })
        runCatching { (getSystemService(CONNECTIVITY_SERVICE) as ConnectivityManager).registerDefaultNetworkCallback(netCallback) }
        tvPlayer = TVPlayer(exo)
        session = MediaSession.Builder(this, tvPlayer)
            .setSessionActivity(open)
            // pictures for the notification and lock screen come from the server, which needs the sign-in cookie
            .setBitmapLoader(
                CacheBitmapLoader(
                    DataSourceBitmapLoader(
                        MoreExecutors.listeningDecorator(Executors.newSingleThreadExecutor()),
                        Http.dataSourceFactory(),
                    ),
                ),
            )
            .setCallback(Controllers())
            .build()
        instance = this
        watchTvPower()
        setMediaNotificationProvider(
            DefaultMediaNotificationProvider.Builder(this).build().apply { setSmallIcon(R.drawable.ic_notification) },
        )
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    // ---- casting to a TV: the session's player is swapped for one that stands for the TV, so the
    // notification and lock screen (the very same ones as for a video here) show and drive the TV.
    // The phone plays nothing meanwhile (the page stopped it); the video player comes back after.
    private val castRemote by lazy { CastRemote() }
    private lateinit var tvPlayer: Player
    val casting get() = session?.player === castRemote

    fun castState(o: org.json.JSONObject?) {
        val s = session ?: return
        castRemote.set(o)
        if (o != null && s.player !== castRemote) {
            exo.pause()
            s.player = castRemote
        } else if (o == null && s.player === castRemote) {
            s.player = tvPlayer
        }
    }

    // ---- a connection that died (the phone changed networks, walked out of Wi-Fi, a weak signal):
    // don't wait for it. Loads give up after 20 s (Http), and a video stuck loading for 12 s, or
    // loading when the network changes, starts loading again from the same spot.
    private var bufferingSince = 0L
    private var lastNudge = 0L
    private var networkChanged = false
    private var firstNetwork = true

    private val stallCheck = object : Runnable {
        override fun run() {
            val now = SystemClock.elapsedRealtime()
            if (!exo.playWhenReady || exo.playbackState != Player.STATE_BUFFERING) {
                bufferingSince = 0L
                return
            }
            if (bufferingSince == 0L) bufferingSince = now
            if (now - bufferingSince > 12_000 && now - lastNudge > 20_000) nudge("stuck loading for ${(now - bufferingSince) / 1000} s")
            main.postDelayed(this, 3_000)
        }
    }

    /** Start loading again from where the video is (new connections; what's buffered is kept where it can be). */
    private fun nudge(why: String) {
        if (exo.currentMediaItem == null) return
        lastNudge = SystemClock.elapsedRealtime()
        bufferingSince = 0L
        val full = listOf(why, stallContext()).filter { it.isNotEmpty() }.joinToString(" · ")
        android.util.Log.i("EncoreTV", "reloading the stream: $full")
        if (exo.isCurrentMediaItemLive) exo.seekToDefaultPosition() else exo.seekTo(exo.currentPosition)
        NativeEvents.stall(exo.currentMediaItem?.mediaId, full)
    }

    /** What the player had when it got stuck, for Profiles & server → Recent problems: the picture's quality (and its
     *  bitrate), how much was loaded ahead, and the player's own estimate of the connection. A bitrate above the
     *  estimate: the connection can't keep up with that quality. An estimate well above it: a download got stuck. */
    private fun stallContext(): String = runCatching {
        val f = exo.videoFormat
        val ahead = (exo.bufferedPosition - exo.currentPosition).coerceAtLeast(0) / 1000
        val est = androidx.media3.exoplayer.upstream.DefaultBandwidthMeter.getSingletonInstance(this).bitrateEstimate
        listOfNotNull(
            f?.let { "${it.height}p" + (if (it.bitrate > 0) " at ${it.bitrate / 1000} kbps" else "") },
            "loaded ahead $ahead s",
            if (est > 0) "speed estimate " + String.format(java.util.Locale.US, "%.1f", est / 1e6) + " Mbps" else null,
        ).joinToString(" · ")
    }.getOrDefault("")

    private val netCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            main.post {
                if (firstNetwork) { firstNetwork = false; return@post }   // (said once when registering)
                if (exo.playWhenReady && exo.playbackState == Player.STATE_BUFFERING) nudge("network changed")
                else if (exo.currentMediaItem != null) networkChanged = true
            }
        }
    }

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
    override fun onTaskRemoved(rootIntent: Intent?) {
        if (!exo.playWhenReady || exo.mediaItemCount == 0 || exo.playbackState == Player.STATE_ENDED) {
            stopSelf()
        }
    }

    override fun onDestroy() {
        instance = null
        main.removeCallbacksAndMessages(null)
        runCatching { (getSystemService(CONNECTIVITY_SERVICE) as ConnectivityManager).unregisterNetworkCallback(netCallback) }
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
     * Next/previous from the notification, headphones or the TV remote. The queue is the web
     * page's, so ask the page (as the music app does).
     */
    /**
     * Encore TV itself and the device's own apps (TV launcher, remote, Assistant, Bluetooth, system media
     * controls) get everything. Any other app may only play / pause / seek / skip what's on (like the
     * music app's Library.onConnect): it can't read the queue or start other videos.
     */
    private inner class Controllers : MediaSession.Callback {
        override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult {
            if (controller.packageName == packageName || controller.packageName == "com.android.systemui" ||
                (controller.isTrusted && isSystemApp(controller.packageName))
            ) {
                return super.onConnect(session, controller)
            }
            val player = Player.Commands.Builder().addAll(
                Player.COMMAND_PLAY_PAUSE, Player.COMMAND_STOP,
                Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM, Player.COMMAND_SEEK_BACK, Player.COMMAND_SEEK_FORWARD,
                Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
                Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
                Player.COMMAND_GET_CURRENT_MEDIA_ITEM, Player.COMMAND_GET_METADATA,
            ).build()
            return MediaSession.ConnectionResult.AcceptedResultBuilder(session)
                .setAvailableSessionCommands(androidx.media3.session.SessionCommands.EMPTY)
                .setAvailablePlayerCommands(player)
                .build()
        }

        private fun isSystemApp(pkg: String) = runCatching {
            (packageManager.getApplicationInfo(pkg, 0).flags and android.content.pm.ApplicationInfo.FLAG_SYSTEM) != 0
        }.getOrDefault(false)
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
    }

    private class TVPlayer(player: Player) : ForwardingPlayer(player) {
        private val extra = listOf(
            Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
            Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
        )

        override fun getAvailableCommands(): Player.Commands =
            super.getAvailableCommands().buildUpon().addAll(*extra.toIntArray()).build()

        override fun isCommandAvailable(command: Int) = command in extra || super.isCommandAvailable(command)

        // Listeners (the session, and through it the player's controls) are told the wrapped player's own commands when they
        // change, and with one video loaded that has no "next": the > button went grey. So after those, they hear ours too.
        // This listener is kept the last one on the wrapped player, so it has the final word.
        private val heard = mutableListOf<Player.Listener>()
        private val ourCommands = object : Player.Listener {
            override fun onAvailableCommandsChanged(availableCommands: Player.Commands) {
                val ours = this@TVPlayer.getAvailableCommands()
                for (l in heard.toList()) l.onAvailableCommandsChanged(ours)
            }
        }

        override fun addListener(listener: Player.Listener) {
            super.addListener(listener)
            heard.add(listener)
            wrappedPlayer.removeListener(ourCommands)
            wrappedPlayer.addListener(ourCommands)
        }

        override fun removeListener(listener: Player.Listener) {
            heard.remove(listener)
            super.removeListener(listener)
        }

        override fun seekToNext() = goNext()
        override fun seekToNextMediaItem() = goNext()

        private fun goNext() {
            if (NativeEvents.pageOpen) NativeEvents.command("next")
        }

        override fun seekToPrevious() = goPrevious()
        override fun seekToPreviousMediaItem() = goPrevious()

        // (live, a Live TV channel above all: the page says what's before it, the channel before; "more than 5 s in" is
        // always true there, and took it back to the start of what's kept: the UI audit's change 9)
        private fun goPrevious() {
            if (!NativeEvents.pageOpen) seekTo(0)
            else if (isCurrentMediaItemLive || currentPosition <= 5_000) NativeEvents.command("previous")
            else seekTo(0)
        }
    }
}
