package app.encore.tv

import androidx.media3.common.C
import androidx.media3.common.DataReader
import androidx.media3.common.Format
import androidx.media3.common.util.ParsableByteArray
import androidx.media3.extractor.DefaultExtractorInput
import androidx.media3.extractor.Extractor
import androidx.media3.extractor.ExtractorOutput
import androidx.media3.extractor.PositionHolder
import androidx.media3.extractor.SeekMap
import androidx.media3.extractor.TrackOutput
import androidx.media3.extractor.mkv.EncoreMatroskaExtractor
import androidx.media3.extractor.mkv.MatroskaExtractor
import androidx.media3.extractor.text.DefaultSubtitleParserFactory
import java.io.ByteArrayOutputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import androidx.media3.common.util.Log

/** EncoreMatroskaExtractor: a file whose index isn't where its header says, or with damage partway, plays on (the owner's
 *  Fringe S1E1 on the onn box, 2026-12-17: 16 KB more file than its header counts, inside its cluster at 7:36; Media3's
 *  own reader failed the whole version with "No valid varint length mask found"). */
class MatroskaDamageTest {
    @Before
    fun plainLog() {   // (Media3's log goes to android.util.Log, a stub in these tests)
        Log.setLogger(object : Log.Logger {
            override fun d(tag: String, message: String, throwable: Throwable?) {}
            override fun i(tag: String, message: String, throwable: Throwable?) = println("$tag: $message")
            override fun w(tag: String, message: String, throwable: Throwable?) = println("$tag: $message ${throwable ?: ""}")
            override fun e(tag: String, message: String, throwable: Throwable?) = println("$tag: $message ${throwable ?: ""}")
        })
    }

    // ---- a small Matroska file: one VP9 track, clusters of two blocks each, and its index (Cues) at the end
    private fun id(v: Long): ByteArray {
        val n = when { v > 0xFFFFFF -> 4; v > 0xFFFF -> 3; v > 0xFF -> 2; else -> 1 }
        return ByteArray(n) { ((v shr (8 * (n - 1 - it))) and 0xFF).toByte() }
    }
    private fun el(id: Long, vararg body: ByteArray): ByteArray {
        val b = ByteArrayOutputStream().also { o -> body.forEach { o.write(it) } }.toByteArray()
        val size = ByteArray(8) { if (it == 0) 1 else ((b.size.toLong() shr (8 * (7 - it))) and 0xFF).toByte() }
        return id(id) + size + b
    }
    private fun uint(id: Long, v: Long) = el(id, ByteArray(8) { ((v shr (8 * (7 - it))) and 0xFF).toByte() })
    private fun str(id: Long, s: String) = el(id, s.toByteArray())
    private fun dbl(id: Long, d: Double) = uint(id, java.lang.Double.doubleToLongBits(d))
    private fun block(rel: Int, key: Boolean) =
        el(0xA3, byteArrayOf(0x81.toByte(), (rel shr 8).toByte(), rel.toByte(), if (key) 0x80.toByte() else 0) + ByteArray(100) { 7 })

    private val clusterMs = listOf(0L, 10_000L, 20_000L, 30_000L)

    /** damaged: 16 bytes of nothing inside the second cluster (not counted by its size, nor the index's positions) */
    private fun file(damaged: Boolean, withIndex: Boolean = true): ByteArray {
        val header = el(0x1A45DFA3, str(0x4282, "matroska"))
        val info = el(0x1549A966, uint(0x2AD7B1, 1_000_000), dbl(0x4489, 40_000.0))
        val tracks = el(0x1654AE6B, el(0xAE, uint(0xD7, 1), uint(0x73C5, 1), uint(0x83, 1), str(0x86, "V_VP9"),
            el(0xE0, uint(0xB0, 320), uint(0xBA, 240))))
        val clusters = clusterMs.map { el(0x1F43B675, uint(0xE7, it), block(0, true), block(40, false)) }
        fun seekHead(cuesAt: Long) = el(0x114D9B74, el(0x4DBB, el(0x53AB, id(0x1C53BB6B)), uint(0x53AC, cuesAt)))
        val before = seekHead(0).size + info.size + tracks.size
        val clusterAt = clusters.runningFold(before.toLong()) { at, c -> at + c.size }
        val cues = el(0x1C53BB6B, *clusterMs.indices.map { i ->
            el(0xBB, uint(0xB3, clusterMs[i]), el(0xB7, uint(0xF7, 1), uint(0xF1, clusterAt[i])))
        }.toTypedArray())
        val body = ByteArrayOutputStream()
        body.write(seekHead(if (withIndex) clusterAt.last() else clusterAt[1])); body.write(info); body.write(tracks)
        clusters.forEachIndexed { i, c -> body.write(c); if (damaged && i == 1) body.write(ByteArray(16)) }
        if (withIndex) body.write(cues)
        val segment = el(0x18538067, body.toByteArray())
        if (damaged) {   // (the header's sizes count the file without the extra bytes, as the Fringe file's did)
            val s = segment.copyOf(); val size = body.size() - 16L
            for (k in 1..7) s[4 + k] = ((size shr (8 * (7 - k))) and 0xFF).toByte()
            return header + s
        }
        return header + segment
    }

    // ---- reading it as the player does: the input reopened wherever the extractor asks
    private class Out : ExtractorOutput, TrackOutput {
        val times = mutableListOf<Long>()
        var seekMap: SeekMap? = null
        override fun track(id: Int, type: Int): TrackOutput = this
        override fun endTracks() {}
        override fun seekMap(seekMap: SeekMap) { this.seekMap = seekMap }
        override fun format(format: Format) {}
        override fun sampleData(input: DataReader, length: Int, allowEndOfInput: Boolean, sampleDataPart: Int): Int {
            val n = input.read(ByteArray(length), 0, length)
            return if (n == C.RESULT_END_OF_INPUT && allowEndOfInput) C.RESULT_END_OF_INPUT else n
        }
        override fun sampleData(data: ParsableByteArray, length: Int, sampleDataPart: Int) = data.skipBytes(length)
        override fun sampleMetadata(timeUs: Long, flags: Int, size: Int, offset: Int, cryptoData: TrackOutput.CryptoData?) {
            times += timeUs / 1000
        }
    }

    private fun input(bytes: ByteArray, from: Long): DefaultExtractorInput {
        var at = from.toInt()
        val reader = DataReader { buf, off, len ->
            if (at >= bytes.size) C.RESULT_END_OF_INPUT
            else minOf(len, bytes.size - at).also { System.arraycopy(bytes, at, buf, off, it); at += it }
        }
        return DefaultExtractorInput(reader, from, bytes.size.toLong())
    }

    private fun play(e: Extractor, bytes: ByteArray, out: Out, from: Long = 0) {
        val hold = PositionHolder()
        var inp = input(bytes, from)
        var guard = 0
        while (guard++ < 10_000) {
            when (e.read(inp, hold)) {
                Extractor.RESULT_END_OF_INPUT -> return
                Extractor.RESULT_SEEK -> inp = input(bytes, hold.position)
            }
        }
        fail("never ended")
    }

    private fun run(e: Extractor, bytes: ByteArray) = Out().also { e.init(it); play(e, bytes, it) }

    private val every = listOf(0L, 40L, 10_000L, 10_040L, 20_000L, 20_040L, 30_000L, 30_040L)

    // (Media3's own MatroskaExtractor can't be read here, its tracks in android.util.SparseArray, a stub in these tests:
    // on the box it failed the Fringe file at its index, "No valid varint length mask found")

    @Test
    fun anUndamagedFileReadsAsItShould() {
        val e = EncoreMatroskaExtractor(DefaultSubtitleParserFactory(), 0)
        val out = run(e, file(damaged = false))
        assertEquals(every, out.times)
        val map = out.seekMap!!
        assertTrue(map.isSeekable)
        val point = map.getSeekPoints(20_000_000).first   // (its index's own positions)
        out.times.clear()
        e.seek(point.position, point.timeUs)
        play(e, file(damaged = false), out, point.position)
        assertEquals(listOf(20_000L, 20_040L, 30_000L, 30_040L), out.times)
    }

    @Test
    fun theDamagedFilePlaysThroughAndSeeks() {
        val f = file(damaged = true)
        val e = EncoreMatroskaExtractor(DefaultSubtitleParserFactory(), 0)
        val out = run(e, f)
        assertEquals(every, out.times)   // (the damage sat after the second cluster's blocks: nothing lost here)
        val map = out.seekMap!!
        assertTrue(map.isSeekable)
        // a seek past the damage: the index's position for it is 16 bytes short, and the next cluster is found from there
        val point = map.getSeekPoints(30_000_000).first
        assertEquals(30_000_000, point.timeUs)
        out.times.clear()
        e.seek(point.position, point.timeUs)
        play(e, f, out, point.position)
        assertEquals(listOf(30_000L, 30_040L), out.times)
    }

    @Test
    fun aFileWhoseIndexIsNowhereSeeksByEstimate() {
        val f = file(damaged = false, withIndex = false)
        val e = EncoreMatroskaExtractor(DefaultSubtitleParserFactory(), 0)
        val out = run(e, f)
        assertEquals(every, out.times)
        val map = out.seekMap!!
        assertTrue(map.isSeekable)
        val point = map.getSeekPoints(25_000_000).first
        out.times.clear()
        e.seek(point.position, point.timeUs)
        play(e, f, out, point.position)
        assertTrue(out.times.toString(), out.times.isNotEmpty() && out.times.first() in 10_000L..30_000L && out.times.last() == 30_040L)
    }

    @Test
    fun theAppsExtractorsUseIt() {
        val made = DvFallback.matroska(MatroskaExtractor(DefaultSubtitleParserFactory(), 0), DefaultSubtitleParserFactory(), true)
        assertTrue(made is EncoreMatroskaExtractor)
    }
}
