package app.encore.player

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.os.Handler
import android.os.SystemClock
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.upstream.DefaultBandwidthMeter

/**
 * A connection that died (the phone changed networks, walked out of Wi-Fi, a weak signal): don't wait for it. What's
 * stuck loading for 12 s, or loading when the network changes, starts loading again from the same spot; Play pressed
 * after the network changed while paused gets fresh connections first. Encore TV's player had it; the music app's has
 * it too now (one player underneath both: the owner's pick, 2026-11-07). [report]: each restart (the media's id and
 * why), for the app to tell its page (Encore TV: Profiles & server → Recent problems).
 */
@UnstableApi
class StallWatch(
    private val context: Context,
    private val exo: ExoPlayer,
    private val main: Handler,
    private val tag: String,
    private val report: (mediaId: String?, why: String) -> Unit,
) {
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

    private val listener = object : Player.Listener {
        override fun onEvents(player: Player, events: Player.Events) {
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
    }

    private val netCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            main.post {
                if (firstNetwork) { firstNetwork = false; return@post }   // (said once when registering)
                if (exo.playWhenReady && exo.playbackState == Player.STATE_BUFFERING) nudge("network changed")
                else if (exo.currentMediaItem != null) networkChanged = true
            }
        }
    }

    private val connectivity get() = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    fun start() {
        exo.addListener(listener)
        runCatching { connectivity.registerDefaultNetworkCallback(netCallback) }
    }

    fun stop() {
        main.removeCallbacks(stallCheck)
        exo.removeListener(listener)
        runCatching { connectivity.unregisterNetworkCallback(netCallback) }
    }

    /** Start loading again from where it is (new connections; what's buffered is kept where it can be). */
    private fun nudge(why: String) {
        if (exo.currentMediaItem == null) return
        lastNudge = SystemClock.elapsedRealtime()
        bufferingSince = 0L
        val full = listOf(why, stallContext()).filter { it.isNotEmpty() }.joinToString(" · ")
        android.util.Log.i(tag, "reloading the stream: $full")
        if (exo.isCurrentMediaItemLive) exo.seekToDefaultPosition() else exo.seekTo(exo.currentPosition)
        report(exo.currentMediaItem?.mediaId, full)
    }

    /** What the player had when it got stuck: the picture's quality (and its bitrate), how much was loaded ahead, and
     *  the player's own estimate of the connection. A bitrate above the estimate: the connection can't keep up with
     *  that quality. An estimate well above it: a download got stuck. */
    private fun stallContext(): String = runCatching {
        val f = exo.videoFormat
        val ahead = (exo.bufferedPosition - exo.currentPosition).coerceAtLeast(0) / 1000
        val est = DefaultBandwidthMeter.getSingletonInstance(context).bitrateEstimate
        listOfNotNull(
            f?.let { "${it.height}p" + (if (it.bitrate > 0) " at ${it.bitrate / 1000} kbps" else "") },
            "loaded ahead $ahead s",
            if (est > 0) "speed estimate " + String.format(java.util.Locale.US, "%.1f", est / 1e6) + " Mbps" else null,
        ).joinToString(" · ")
    }.getOrDefault("")
}
