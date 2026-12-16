package app.encore.tv

import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import androidx.media3.datasource.DataSource
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.hls.playlist.DefaultHlsPlaylistTracker
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy

/**
 * Live TV through the server's tuner (livetv.py `Tuner`, 4 s pieces): when its source stalls, at an ad break above all,
 * the server starts its ffmpeg again 12-17 s after the last piece, numbered on after a break in the playlist, so a
 * player goes on forward. The player's own patience was 3.5 pieces (14 s): it gave up first, started again at its live
 * point and played the last 15 s or so a second time (the owner's Rugrats, 2026-12-16: the episode's end, the ad and
 * the credits each repeated). Here a live playlist may stand still for 8 pieces (32 s) before the player gives up.
 * Only plain HLS items: one with side-loaded subtitles or clipped goes the usual way.
 */
@UnstableApi
class LivePatience(private val inner: MediaSource.Factory, data: DataSource.Factory) : MediaSource.Factory by inner {
    private val hls = HlsMediaSource.Factory(data)
        .setLoadErrorHandlingPolicy(DefaultLoadErrorHandlingPolicy(6))
        .setPlaylistTrackerFactory { source, errors, parser, cmcd -> DefaultHlsPlaylistTracker(source, errors, parser, cmcd, STUCK) }

    override fun createMediaSource(mediaItem: MediaItem): MediaSource {
        val c = mediaItem.localConfiguration ?: return inner.createMediaSource(mediaItem)
        val plain = c.subtitleConfigurations.isEmpty() && mediaItem.clippingConfiguration == MediaItem.ClippingConfiguration.UNSET
        return if (plain && Util.inferContentTypeForUriAndMimeType(c.uri, c.mimeType) == C.CONTENT_TYPE_HLS) hls.createMediaSource(mediaItem)
        else inner.createMediaSource(mediaItem)
    }

    companion object {
        const val STUCK = 8.0   // (pieces a live playlist may stand still; media3's own is 3.5)
    }
}
