package app.encore.tv

import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ForwardingRenderer
import androidx.media3.exoplayer.Renderer

/**
 * Sync nudges (Audio & subtitles): subtitles earlier or later (per version: the page remembers it and sends it with
 * each video), and the audio's delay against the picture (per device: a receiver or Bluetooth that lags), both read
 * on the player's thread.
 *
 * - Subtitles: [ShiftedText] hands the subtitle renderer a clock moved by [subsUs] (later: they show earlier).
 * - Audio: the audio output ([SoundSink]) reports its position moved by [audioUs]; the picture follows that clock, so
 *   negative brings the sound earlier against the picture (the picture waits), positive later. It works for
 *   passthrough (Dolby, DTS) too.
 */
object Sync {
    const val SUB_STEP_MS = 250
    const val SUB_MAX_MS = 10_000
    const val AUDIO_STEP_MS = 50
    const val AUDIO_MAX_MS = 1_000

    /** Positive: subtitles earlier. */
    @Volatile var subsUs = 0L
    /** Positive: the sound later than the picture; negative: earlier. */
    @Volatile var audioUs = 0L

    fun setSubsMs(ms: Int) { subsUs = ms.coerceIn(-SUB_MAX_MS, SUB_MAX_MS) * 1000L }
    fun setAudioMs(ms: Int) { audioUs = ms.coerceIn(-AUDIO_MAX_MS, AUDIO_MAX_MS) * 1000L }
    val subsMs get() = (subsUs / 1000).toInt()
    val audioMs get() = (audioUs / 1000).toInt()

    /** "0.75 s earlier", "1.5 s later", "as it is". */
    fun subsLabel(ms: Int = subsMs) = when {
        ms == 0 -> "as it is"
        else -> String.format(java.util.Locale.US, "%s s %s", trim(kotlin.math.abs(ms) / 1000.0), if (ms > 0) "earlier" else "later")
    }

    fun audioLabel(ms: Int = audioMs) = when {
        ms == 0 -> "none"
        ms < 0 -> "sound ${-ms} ms earlier"
        else -> "sound $ms ms later"
    }

    private fun trim(x: Double) = if (x == Math.floor(x)) x.toLong().toString() else String.format(java.util.Locale.US, "%.2f", x).trimEnd('0')
}

/** The subtitle renderer with its clock moved by [Sync.subsUs] (seeks too, so the right cue shows at once). */
@UnstableApi
class ShiftedText(renderer: Renderer) : ForwardingRenderer(renderer) {
    override fun render(positionUs: Long, elapsedRealtimeUs: Long) = super.render((positionUs + Sync.subsUs).coerceAtLeast(0), elapsedRealtimeUs)
    override fun resetPosition(positionUs: Long) = super.resetPosition((positionUs + Sync.subsUs).coerceAtLeast(0))
}
