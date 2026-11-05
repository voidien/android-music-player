package app.encore.tv

import android.os.Bundle
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.source.FilteringMediaSource
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.MergingMediaSource

/**
 * Borrowed tracks (the server's borrow.py; the owner's picks, 2026-11-04): a movie's or an episode's own picture with
 * English sound taken from another version of it (a Japanese-only 4K with the dual-audio 1080p's English), lined up
 * with it on the server. The borrowed sound file (Matroska audio, through the server like everything else) plays next
 * to the version, merged: the Audio menu lists it with the version's own tracks ("English (from the 1080p version)").
 * The page says so in the play plan (`borrowed.audio`); [PlayerLink] puts its address in the item's extras.
 */
@UnstableApi
class BorrowingSourceFactory(private val inner: MediaSource.Factory) : MediaSource.Factory by inner {
    override fun createMediaSource(mediaItem: MediaItem): MediaSource {
        val main = inner.createMediaSource(mediaItem)
        val url = audioOf(mediaItem) ?: return main
        val audio = inner.createMediaSource(MediaItem.Builder().setUri(url).setMimeType(MimeTypes.AUDIO_MATROSKA).build())
        // only its sound: the borrowed file has nothing else, but a picture or subtitles in it must never win
        return MergingMediaSource(main, FilteringMediaSource(audio, C.TRACK_TYPE_AUDIO))
    }

    companion object {
        const val KEY = "encore.borrowAudio"

        /** The extras that carry the borrowed sound file's address with a media item. */
        fun extras(url: String) = Bundle().apply { putString(KEY, url) }

        fun audioOf(item: MediaItem): String? =
            (item.requestMetadata.extras?.getString(KEY) ?: item.mediaMetadata.extras?.getString(KEY))?.takeIf { it.startsWith("http") }
    }
}
