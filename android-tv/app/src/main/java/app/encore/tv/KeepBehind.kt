package app.encore.tv

import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.StreamKey
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.LoadingInfo
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.source.MediaPeriod
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.SampleStream
import androidx.media3.exoplayer.source.TrackGroupArray
import androidx.media3.exoplayer.source.WrappingMediaSource
import androidx.media3.exoplayer.trackselection.ExoTrackSelection
import androidx.media3.exoplayer.upstream.Allocator

/**
 * What's just been played, kept for a jump back (the owner, 2026-11-05: "When I seek, or go backwards, does it have to
 * build the cache and buffering back up?"): the player keeps up to [BACK_MS] behind where you are (its back buffer), so
 * ⏪ 10 s plays at once from memory instead of asking the server again.
 *
 * Media3 counts what's behind against the same memory as what's ahead (about 144 MB for a video and its sound), so on a
 * big file 20 s behind could leave too little room ahead. What's ahead comes first: each time the player lets go of what's
 * behind (`discardBuffer`), [behindUs] says how much to keep. Room to spare, or plenty ahead: all of it; memory nearly full
 * with 15 to 30 s ahead: 5 s; less than that ahead: nothing, as before this. (The back buffer's length is read once, when
 * the player is made, so it can't follow each file's size; this does.)
 */
@UnstableApi
object KeepBehind {
    const val BACK_MS = 20_000
    private const val BACK_US = BACK_MS * 1_000L
    private const val SOME_US = 5_000_000L
    private const val PLENTY_AHEAD_US = 30_000_000L   // (the player's own minimum ahead: setBufferDurationsMs' first)
    private const val LOW_AHEAD_US = 15_000_000L

    /** Media3's own memory for a video and its sound (what it works out when both play), and "nearly full": 90% of it. */
    const val BUDGET_BYTES = DefaultLoadControl.DEFAULT_VIDEO_BUFFER_SIZE.toLong() + DefaultLoadControl.DEFAULT_AUDIO_BUFFER_SIZE
    private const val FULL_BYTES = BUDGET_BYTES * 9 / 10

    /** How much of what's behind to keep (µs), from the memory in use and how much is loaded ahead (µs; MAX: all of it). */
    fun behindUs(allocatedBytes: Long, aheadUs: Long): Long = when {
        allocatedBytes < FULL_BYTES || aheadUs >= PLENTY_AHEAD_US -> BACK_US
        aheadUs >= LOW_AHEAD_US -> SOME_US
        else -> 0L
    }

    /** Every source made, wrapped (the borrowed English's merged one too: its parts let go together). */
    class Factory(private val inner: MediaSource.Factory) : MediaSource.Factory by inner {
        override fun createMediaSource(mediaItem: MediaItem): MediaSource = Source(inner.createMediaSource(mediaItem))
    }

    private class Source(source: MediaSource) : WrappingMediaSource(source) {
        override fun createPeriod(id: MediaSource.MediaPeriodId, allocator: Allocator, startPositionUs: Long): MediaPeriod =
            Period(super.createPeriod(id, allocator, startPositionUs), allocator)

        override fun releasePeriod(mediaPeriod: MediaPeriod) = super.releasePeriod((mediaPeriod as Period).inner)
    }

    /** The source's own period, as it is, but for how much it lets go of. */
    private class Period(val inner: MediaPeriod, private val allocator: Allocator) : MediaPeriod, MediaPeriod.Callback {
        private var callback: MediaPeriod.Callback? = null

        override fun discardBuffer(positionUs: Long, toKeyframe: Boolean) {
            // (not to a keyframe: Media3's own last resort, under half a second ahead and no more loading allowed, letting go
            // of everything behind where it is (positionUs); the back buffer's calls are always to a keyframe, set so below)
            if (!toKeyframe) return inner.discardBuffer(positionUs, false)
            // (the player asks to let go of what's over BACK_MS behind: where it is now is BACK_MS on from that)
            val now = positionUs + BACK_US
            val buffered = inner.bufferedPositionUs
            val ahead = if (buffered == C.TIME_END_OF_SOURCE) Long.MAX_VALUE else buffered - now
            val keep = behindUs(allocator.totalBytesAllocated.toLong(), ahead)
            if (keep >= BACK_US) inner.discardBuffer(positionUs, true)
            else inner.discardBuffer(now - keep, keep > 0)   // (nothing kept: as before this, not back to a keyframe)
        }

        override fun prepare(callback: MediaPeriod.Callback, positionUs: Long) {
            this.callback = callback
            inner.prepare(this, positionUs)
        }

        override fun onPrepared(mediaPeriod: MediaPeriod) { callback?.onPrepared(this) }
        override fun onContinueLoadingRequested(source: MediaPeriod) { callback?.onContinueLoadingRequested(this) }
        override fun maybeThrowPrepareError() = inner.maybeThrowPrepareError()
        override fun getTrackGroups(): TrackGroupArray = inner.trackGroups
        override fun getStreamKeys(trackSelections: List<ExoTrackSelection>): List<StreamKey> = inner.getStreamKeys(trackSelections)
        override fun selectTracks(selections: Array<out ExoTrackSelection?>, mayRetainStreamFlags: BooleanArray,
                                  streams: Array<SampleStream?>, streamResetFlags: BooleanArray, positionUs: Long): Long =
            inner.selectTracks(selections, mayRetainStreamFlags, streams, streamResetFlags, positionUs)
        override fun readDiscontinuity(): Long = inner.readDiscontinuity()
        override fun seekToUs(positionUs: Long): Long = inner.seekToUs(positionUs)
        override fun getAdjustedSeekPositionUs(positionUs: Long, seekParameters: SeekParameters): Long =
            inner.getAdjustedSeekPositionUs(positionUs, seekParameters)
        override fun getBufferedPositionUs(): Long = inner.bufferedPositionUs
        override fun getNextLoadPositionUs(): Long = inner.nextLoadPositionUs
        override fun continueLoading(loadingInfo: LoadingInfo): Boolean = inner.continueLoading(loadingInfo)
        override fun isLoading(): Boolean = inner.isLoading
        override fun reevaluateBuffer(positionUs: Long) = inner.reevaluateBuffer(positionUs)
    }
}
