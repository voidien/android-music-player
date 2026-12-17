package app.encore.tv

import android.content.Context
import android.media.MediaCodecList
import android.net.Uri
import androidx.media3.common.DataReader
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.ParsableByteArray
import androidx.media3.common.util.UnstableApi
import androidx.media3.extractor.DefaultExtractorsFactory
import androidx.media3.extractor.Extractor
import androidx.media3.extractor.ExtractorInput
import androidx.media3.extractor.ExtractorOutput
import androidx.media3.extractor.ExtractorsFactory
import androidx.media3.extractor.PositionHolder
import androidx.media3.extractor.SeekMap
import androidx.media3.extractor.TrackOutput
import androidx.media3.extractor.mkv.EncoreMatroskaExtractor
import androidx.media3.extractor.mkv.MatroskaExtractor
import androidx.media3.extractor.text.DefaultSubtitleParserFactory
import androidx.media3.extractor.text.SubtitleParser

/**
 * Dolby Vision on a device with no Dolby Vision decoder (the owner, 2026-12-13: "A lot of releases, especially 4k ones
 * play back with black video and only sound on android app"; their Pixel has none). The extractors mark such a track
 * video/dolby-vision; Media3 1.8 plays the base layer of profiles 4, 8, 9 and 10 in a plain decoder, but not of
 * profile 7 (UHD Blu-ray remuxes: an HDR10 HEVC picture underneath) or 5 (most streaming WEB-DLs). With no decoder for
 * the track the player leaves the video out and plays the sound alone: a black screen.
 *
 * Here, on such a device, those tracks are read as their base layer's codec instead (HEVC, or AVC/AV1): profile 7
 * then plays as HDR10, as any other 4K HDR file. Profile 5 has no HDR10 layer: it plays with wrong colours (Versions…
 * warns, and it's never picked by itself on such a device: the page's dvOnlyHere), better than black. Nothing changes
 * on a device that has a Dolby Vision decoder.
 */
@UnstableApi
object DvFallback {
    @Volatile
    private var hasDv: Boolean? = null

    fun deviceHasDv(): Boolean = hasDv ?: runCatching {
        MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.any { info ->
            !info.isEncoder && info.supportedTypes.any { it.equals(MimeTypes.VIDEO_DOLBY_VISION, true) }
        }
    }.getOrDefault(true).also { hasDv = it }   // (can't tell: as before)

    private val CODECS = Regex("^(dvhe|dvh1|dvav|dva1|dav1)\\.(\\d+)", RegexOption.IGNORE_CASE)

    /** The base layer's MIME type for a Dolby Vision format Media3 won't play without a Dolby Vision decoder, or null. */
    fun baseMime(f: Format): String? {
        if (f.sampleMimeType != MimeTypes.VIDEO_DOLBY_VISION) return null
        val m = CODECS.find(f.codecs ?: "") ?: return null
        val profile = m.groupValues[2].toIntOrNull() ?: return null
        if (profile in setOf(4, 8, 9, 10)) return null   // (Media3's own fallback: MediaCodecUtil.getAlternativeCodecMimeType)
        return when (m.groupValues[1].lowercase()) {
            "dvhe", "dvh1" -> MimeTypes.VIDEO_H265
            "dvav", "dva1" -> MimeTypes.VIDEO_H264
            else -> MimeTypes.VIDEO_AV1
        }
    }

    /** The format a plain decoder plays (its colours as the file says: HDR10 for profile 7), or the same one. */
    fun plain(f: Format): Format {
        val mime = baseMime(f) ?: return f
        android.util.Log.i("EncoreTV", "Dolby Vision ${f.codecs} with no Dolby Vision decoder here: played as $mime")
        return f.buildUpon().setSampleMimeType(mime).setCodecs(null).build()
    }

    /** The app's extractors: Matroska read by the app's own copy, damaged files and all (EncoreMatroskaExtractor), and
     *  the fallback when this device has no Dolby Vision decoder. */
    fun extractors(context: Context): ExtractorsFactory = Factory(DefaultExtractorsFactory(), dvFallback = !deviceHasDv())

    /** Media3's own Matroska reader swapped for the app's copy (Media3 1.8's, with a NAL unit's length bounded by its
     *  sample: androidx/media#3504; the owner's Fringe on the onn box, 2026-12-17, every H.264/HEVC version of the
     *  episode failing with "No valid varint length mask found"), made as Media3 makes its own. */
    fun matroska(e: Extractor, subtitles: SubtitleParser.Factory, transcoding: Boolean): Extractor =
        if (e is MatroskaExtractor) EncoreMatroskaExtractor(subtitles, if (transcoding) 0 else MatroskaExtractor.FLAG_EMIT_RAW_SUBTITLE_DATA)
        else e

    private class Factory(private val inner: ExtractorsFactory, private val dvFallback: Boolean) : ExtractorsFactory {
        private var subtitles: SubtitleParser.Factory = DefaultSubtitleParserFactory()
        private var transcoding = true

        private fun made(all: Array<Extractor>): Array<Extractor> =
            all.map { matroska(it, subtitles, transcoding) }.map { if (dvFallback) Wrapped(it) else it }.toTypedArray()

        override fun createExtractors(): Array<Extractor> = made(inner.createExtractors())
        override fun createExtractors(uri: Uri, responseHeaders: Map<String, List<String>>): Array<Extractor> =
            made(inner.createExtractors(uri, responseHeaders))

        @Deprecated("Media3's")
        @Suppress("DEPRECATION")
        override fun experimentalSetTextTrackTranscodingEnabled(enabled: Boolean): ExtractorsFactory {
            inner.experimentalSetTextTrackTranscodingEnabled(enabled)
            transcoding = enabled
            return this
        }

        override fun setSubtitleParserFactory(subtitleParserFactory: SubtitleParser.Factory): ExtractorsFactory {
            inner.setSubtitleParserFactory(subtitleParserFactory)
            subtitles = subtitleParserFactory
            return this
        }

        override fun experimentalSetCodecsToParseWithinGopSampleDependencies(codecFlags: Int): ExtractorsFactory {
            inner.experimentalSetCodecsToParseWithinGopSampleDependencies(codecFlags)
            return this
        }
    }

    private class Wrapped(private val inner: Extractor) : Extractor {
        override fun sniff(input: ExtractorInput): Boolean = inner.sniff(input)
        override fun getSniffFailureDetails() = inner.sniffFailureDetails
        override fun init(output: ExtractorOutput) = inner.init(Output(output))
        override fun read(input: ExtractorInput, seekPosition: PositionHolder): Int = inner.read(input, seekPosition)
        override fun seek(position: Long, timeUs: Long) = inner.seek(position, timeUs)
        override fun release() = inner.release()
        override fun getUnderlyingImplementation(): Extractor = inner.underlyingImplementation
    }

    private class Output(private val inner: ExtractorOutput) : ExtractorOutput {
        override fun track(id: Int, type: Int): TrackOutput = Track(inner.track(id, type))
        override fun endTracks() = inner.endTracks()
        override fun seekMap(seekMap: SeekMap) = inner.seekMap(seekMap)
    }

    private class Track(private val inner: TrackOutput) : TrackOutput {
        override fun format(format: Format) = inner.format(plain(format))
        override fun durationUs(durationUs: Long) = inner.durationUs(durationUs)
        override fun sampleData(input: DataReader, length: Int, allowEndOfInput: Boolean): Int =
            inner.sampleData(input, length, allowEndOfInput)
        override fun sampleData(input: DataReader, length: Int, allowEndOfInput: Boolean, sampleDataPart: Int): Int =
            inner.sampleData(input, length, allowEndOfInput, sampleDataPart)
        override fun sampleData(data: ParsableByteArray, length: Int) = inner.sampleData(data, length)
        override fun sampleData(data: ParsableByteArray, length: Int, sampleDataPart: Int) =
            inner.sampleData(data, length, sampleDataPart)
        override fun sampleMetadata(timeUs: Long, flags: Int, size: Int, offset: Int, cryptoData: TrackOutput.CryptoData?) =
            inner.sampleMetadata(timeUs, flags, size, offset, cryptoData)
    }
}
