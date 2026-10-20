package app.encore.tv

import android.app.PendingIntent
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.ForwardingPlayer
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService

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
        exo = ExoPlayer.Builder(this)
            .setMediaSourceFactory(
                // .mpd items play as DASH (all qualities); the rest as one plain file
                DefaultMediaSourceFactory(this)
                    .setDataSourceFactory(Http.dataSourceFactory())
                    .setLoadErrorHandlingPolicy(DefaultLoadErrorHandlingPolicy(6)),
            )
            .setLoadControl(
                // a minute ahead is plenty for video, and keeps memory in check on TV boxes
                DefaultLoadControl.Builder().setBufferDurationsMs(30_000, 60_000, 1_500, 3_000).build(),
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
            }
        })
        session = MediaSession.Builder(this, TVPlayer(exo))
            .setSessionActivity(open)
            .build()
        setMediaNotificationProvider(
            DefaultMediaNotificationProvider.Builder(this).build().apply { setSmallIcon(R.drawable.ic_notification) },
        )
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    /** The app was swiped away: keep going if something is playing, otherwise stop. */
    override fun onTaskRemoved(rootIntent: Intent?) {
        if (!exo.playWhenReady || exo.mediaItemCount == 0 || exo.playbackState == Player.STATE_ENDED) {
            stopSelf()
        }
    }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        session?.run {
            player.release()
            release()
        }
        session = null
        super.onDestroy()
    }

    /**
     * Next/previous from the notification, headphones or the TV remote. The queue is the web
     * page's, so ask the page (as the music app does).
     */
    private class TVPlayer(player: Player) : ForwardingPlayer(player) {
        private val extra = listOf(
            Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
            Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
        )

        override fun getAvailableCommands(): Player.Commands =
            super.getAvailableCommands().buildUpon().addAll(*extra.toIntArray()).build()

        override fun isCommandAvailable(command: Int) = command in extra || super.isCommandAvailable(command)

        override fun seekToNext() = goNext()
        override fun seekToNextMediaItem() = goNext()

        private fun goNext() {
            if (NativeEvents.pageOpen) NativeEvents.command("next")
        }

        override fun seekToPrevious() = goPrevious()
        override fun seekToPreviousMediaItem() = goPrevious()

        private fun goPrevious() {
            if (currentPosition > 5_000 || !NativeEvents.pageOpen) seekTo(0) else NativeEvents.command("previous")
        }
    }
}
