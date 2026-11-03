package app.encore.tv

import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.audio.AudioProcessor
import androidx.media3.common.audio.BaseAudioProcessor
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.ForwardingAudioSink
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The Sound tools inside the player (PlaybackService's audio output): the decoded sound (16-bit PCM) goes through
 * [SoundDsp] while a tool is on; Off copies it untouched. Encoded sound sent to a TV or receiver as it is
 * (passthrough: Dolby, DTS) never reaches an audio processor, so [SoundSink] decodes it here instead while a tool is on.
 */
@UnstableApi
class SoundProcessor : BaseAudioProcessor() {
    private var dsp: SoundDsp? = null
    private var channels = 2
    private var scratch = ShortArray(0)

    override fun onConfigure(inputAudioFormat: AudioProcessor.AudioFormat): AudioProcessor.AudioFormat {
        if (inputAudioFormat.encoding != C.ENCODING_PCM_16BIT) return AudioProcessor.AudioFormat.NOT_SET   // (not ours: left alone)
        channels = inputAudioFormat.channelCount
        dsp = SoundDsp(inputAudioFormat.sampleRate, channels)
        Sound.dsp = dsp
        return inputAudioFormat
    }

    override fun queueInput(inputBuffer: ByteBuffer) {
        val bytes = inputBuffer.remaining()
        if (bytes == 0) return
        val out = replaceOutputBuffer(bytes)
        val d = dsp
        val s = Sound.settings
        if (d == null || !s.active || bytes % (2 * channels) != 0) {   // Off: the sound as it is, byte for byte
            out.put(inputBuffer)
            out.flip()
            return
        }
        val n = bytes / 2
        if (scratch.size < n) scratch = ShortArray(n)
        inputBuffer.duplicate().order(ByteOrder.nativeOrder()).asShortBuffer().get(scratch, 0, n)
        inputBuffer.position(inputBuffer.limit())
        d.process(scratch, n / channels, s)
        out.order(ByteOrder.nativeOrder()).asShortBuffer().put(scratch, 0, n)
        out.position(bytes)
        out.flip()
    }

    override fun onFlush() {
        dsp?.reset(keepGain = true)   // (a seek: the even-out keeps the level it found)
    }

    override fun onReset() {
        dsp = null
        if (Sound.dsp != null) Sound.dsp = null
    }
}

/** The player's audio output: while a Sound tool is on, Dolby / DTS sound this device can decode is decoded here (so the
 *  tools can work on it) rather than sent to the TV or receiver as it is. Off: exactly as the output decides. */
@UnstableApi
class SoundSink(sink: AudioSink) : ForwardingAudioSink(sink) {
    override fun supportsFormat(format: Format): Boolean = getFormatSupport(format) != AudioSink.SINK_FORMAT_UNSUPPORTED

    override fun getFormatSupport(format: Format): Int {
        val support = super.getFormatSupport(format)
        val mime = format.sampleMimeType ?: return support
        if (mime == MimeTypes.AUDIO_RAW || support == AudioSink.SINK_FORMAT_UNSUPPORTED) return support
        Sound.bitstreamable.add(mime)   // (the TV or receiver takes it as it is)
        return if (Sound.settings.active && Sound.canDecode(mime)) AudioSink.SINK_FORMAT_UNSUPPORTED else support
    }

    /** The clock the picture follows, moved by the audio delay (Sync.audioUs): negative brings the sound earlier. */
    override fun getCurrentPositionUs(sourceEnded: Boolean): Long {
        val p = super.getCurrentPositionUs(sourceEnded)
        return if (p == AudioSink.CURRENT_POSITION_NOT_SET || Sync.audioUs == 0L) p else (p + Sync.audioUs).coerceAtLeast(0)
    }

    override fun configure(inputFormat: Format, specifiedBufferSize: Int, outputChannels: IntArray?) {
        Sound.inputFormat = inputFormat
        Sound.passthroughNow = inputFormat.sampleMimeType != MimeTypes.AUDIO_RAW
        super.configure(inputFormat, specifiedBufferSize, outputChannels)
    }
}
