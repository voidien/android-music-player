package app.encore.player

import android.app.Activity
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.BitmapLoader
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSourceBitmapLoader
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.LoadControl
import androidx.media3.exoplayer.RenderersFactory
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.extractor.ExtractorsFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.session.CacheBitmapLoader
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaSession
import androidx.media3.session.SessionCommands
import com.google.common.util.concurrent.MoreExecutors
import java.util.concurrent.Executors

/**
 * The parts both apps' players are made of (each app's PlaybackService puts them together, with what's its own:
 * music's offline copies and Android Auto library, Encore TV's video, sound tools and skips).
 */
@UnstableApi
object PlayerParts {
    /**
     * The player: it takes the media's turn with the speaker (paused by a call, quieter under a notification), pauses
     * when headphones come out, and keeps the Wi-Fi awake while it plays. contentType: C.AUDIO_CONTENT_TYPE_MUSIC or
     * C.AUDIO_CONTENT_TYPE_MOVIE. renderers: the app's own decoders and audio output, or the default ones.
     */
    fun exo(context: Context, sources: MediaSource.Factory, load: LoadControl, contentType: Int,
            renderers: RenderersFactory? = null): ExoPlayer =
        (if (renderers != null) ExoPlayer.Builder(context, renderers) else ExoPlayer.Builder(context))
            .setMediaSourceFactory(sources)
            .setLoadControl(load)
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(contentType).build(), true)
            .setHandleAudioBecomingNoisy(true)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .build()

    /** What plays comes through `data` (the app's own: signed in to the server, or its offline copies); a load that
     *  fails is tried 6 times before the player gives up. */
    fun sources(context: Context, data: DataSource.Factory, extractors: ExtractorsFactory? = null): DefaultMediaSourceFactory =
        (if (extractors != null) DefaultMediaSourceFactory(context, extractors) else DefaultMediaSourceFactory(context))   // (Encore TV: DvFallback)
            .setDataSourceFactory(data)
            .setLoadErrorHandlingPolicy(DefaultLoadErrorHandlingPolicy(6))

    /** How much is loaded ahead (at least minMs, up to maxMs; it starts with 1.5 s, and 3 s after it ran out), and how
     *  much of what's played is kept for a jump back (backMs, to a keyframe). */
    fun ahead(minMs: Int, maxMs: Int, backMs: Int = 0): LoadControl =
        DefaultLoadControl.Builder().setBufferDurationsMs(minMs, maxMs, 1_500, 3_000)
            .apply { if (backMs > 0) setBackBuffer(backMs, true) }
            .build()

    /** Pictures for the notification and lock screen, from the server (which needs the sign-in: `data`). */
    fun pictures(data: DataSource.Factory): BitmapLoader =
        CacheBitmapLoader(DataSourceBitmapLoader(MoreExecutors.listeningDecorator(Executors.newSingleThreadExecutor()), data))

    /** The notification's tap: back to the app as it was. */
    fun openApp(context: Context, activity: Class<out Activity>): PendingIntent = PendingIntent.getActivity(
        context, 0, Intent(context, activity).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    /** The notification, with the app's own small icon. */
    fun notifications(context: Context, smallIcon: Int): DefaultMediaNotificationProvider =
        DefaultMediaNotificationProvider.Builder(context).build().apply { setSmallIcon(smallIcon) }

    /** The app was swiped away: keep going if something is playing, otherwise stop. */
    fun swipedAway(service: Service, player: Player) {
        if (!player.playWhenReady || player.mediaItemCount == 0 || player.playbackState == Player.STATE_ENDED) {
            service.stopSelf()
        }
    }

    /**
     * Who may control everything: the app itself, the device's own apps (Bluetooth, the system's media controls, a TV's
     * launcher and remote) and those in `also`. "Trusted" alone also covers any app with notification access, so only
     * preinstalled ones count. An app that connects is visible to us.
     */
    fun trusted(context: Context, controller: MediaSession.ControllerInfo, also: Set<String>): Boolean =
        controller.packageName == context.packageName || controller.packageName in also ||
            (controller.isTrusted && isSystemApp(context, controller.packageName))

    /** Any other app: only `commands` on what's on (play, pause, skip…), never the queue, the library or other things. */
    fun limited(session: MediaSession, commands: Player.Commands): MediaSession.ConnectionResult =
        MediaSession.ConnectionResult.AcceptedResultBuilder(session)
            .setAvailableSessionCommands(SessionCommands.EMPTY)
            .setAvailablePlayerCommands(commands)
            .build()

    private fun isSystemApp(context: Context, pkg: String) = runCatching {
        (context.packageManager.getApplicationInfo(pkg, 0).flags and ApplicationInfo.FLAG_SYSTEM) != 0
    }.getOrDefault(false)
}
