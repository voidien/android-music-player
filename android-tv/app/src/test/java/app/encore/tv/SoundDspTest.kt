package app.encore.tv

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

/** The Sound tools' maths (SoundDsp.kt): run with ./gradlew testDebugUnitTest (checks.yml does). */
class SoundDspTest {
    private val rate = 48000

    /** [seconds] of a sine on every channel ([amp] of full scale), or only on [only]. */
    private fun sine(freq: Double, amp: Double, seconds: Double, channels: Int = 2, only: Int? = null): ShortArray {
        val frames = (rate * seconds).toInt()
        val out = ShortArray(frames * channels)
        for (i in 0 until frames) {
            val v = (amp * sin(2 * PI * freq * i / rate) * 32767).toInt().toShort()
            for (c in 0 until channels) if (only == null || only == c) out[i * channels + c] = v
        }
        return out
    }

    private fun run(s: SoundSettings, pcm: ShortArray, channels: Int, chunk: Int = 1024): ShortArray {
        val d = SoundDsp(rate, channels)
        val out = pcm.copyOf()
        var i = 0
        while (i < out.size) {   // (in buffers, as the player hands them)
            val n = minOf(chunk * channels, out.size - i)
            val part = out.copyOfRange(i, i + n)
            d.process(part, n / channels, s)
            part.copyInto(out, i)
            i += n
        }
        return out
    }

    /** RMS of channel [c] (dB), over the last half (the filters and gains settled). */
    private fun level(x: ShortArray, channels: Int, c: Int) = SoundDsp.rmsDb(x, x.size / 2, x.size, channels, c)

    @Test fun decibels() {
        assertEquals(2.0, dbToLinear(6.0206), 1e-3)
        assertEquals(-6.0206, linearToDb(0.5), 1e-3)
        assertEquals(0.0, linearToDb(1.0), 1e-9)
    }

    @Test fun voicePeakLiftsTheVoiceRangeOnly() {
        val s = SoundSettings.clean("custom", voice = 4)
        val inVoice = sine(2500.0, 0.1, 1.0)
        val inBass = sine(60.0, 0.1, 1.0)
        val dv = level(run(s, inVoice, 2), 2, 0) - level(inVoice, 2, 0)
        val db = level(run(s, inBass, 2), 2, 0) - level(inBass, 2, 0)
        // the voice: +4 dB, less the room left for it (-2 dB) ≈ +2; the low hum: cut by the 80 Hz high-pass, and the room
        assertEquals(2.0, dv, 0.5)
        assertTrue("bass $db", db < -2.0)
    }

    @Test fun shelvesForBassAndTreble() {
        val s = SoundSettings.clean("custom", bass = 6)
        val low = sine(50.0, 0.1, 1.0)
        val top = sine(12000.0, 0.1, 1.0)
        // +6 dB under 150 Hz, -3 dB of room: about +3 low, -3 high
        assertEquals(3.0, level(run(s, low, 2), 2, 0) - level(low, 2, 0), 0.7)
        assertEquals(-3.0, level(run(s, top, 2), 2, 0) - level(top, 2, 0), 0.5)
    }

    @Test fun clearDialogueOnSurroundTouchesTheCentre() {
        val s = SoundSettings.clean("dialogue")
        for (c in listOf(0, 2, 3, 4)) {
            val x = sine(1000.0, 0.05, 1.0, channels = 6, only = c)
            val gain = level(run(s, x, 6), 6, c) - level(x, 6, c)
            // (all of it 3 dB down: the room left for the +6 centre)
            val want = when (c) { 2 -> 6.0 - 3.0; 3 -> -3.0 - 3.0; 4 -> -2.0 - 3.0; else -> -3.0 }
            assertEquals("channel $c", want, gain, if (c == 2) 1.0 else 0.6)   // (the centre has the voice peak too: a little more at 1 kHz)
        }
    }

    @Test fun evenVolumeBringsQuietUpAndLoudDown() {
        val s = SoundSettings.clean("even")
        for ((amp, goal) in listOf(0.06 to -18.0, 0.35 to -18.0)) {   // (-27 and -12 dBFS RMS: within its +8 / -10 dB)
            val x = sine(1000.0, amp, 20.0)
            val y = run(s, x, 2)
            val tail = SoundDsp.rmsDb(y, y.size - rate * 2 * 2, y.size, 2, 0)   // the last 2 s
            assertEquals("amp $amp", goal - 3.0, tail, 2.0)   // (a sine's RMS is 3 dB under the level the detector reads)
        }
    }

    @Test fun evenVolumeMovesSlowly() {
        val d = SoundDsp(rate, 2)
        val s = SoundSettings.clean("even")
        val quiet = sine(1000.0, 0.035, 0.5)
        var last = 0.0
        repeat(10) {
            d.process(quiet.copyOf(), quiet.size / 2, s)
            assertTrue("rose ${d.gainDb - last} dB in half a second", d.gainDb - last <= 2.0 * 0.5 + 0.05)
            last = d.gainDb
        }
        assertTrue(last > 2.0)
    }

    /** [parts] one after another: (amplitude, seconds) of a 1 kHz sine. */
    private fun parts(vararg p: Pair<Double, Double>): ShortArray = p.map { (a, s) -> sine(1000.0, a, s) }.reduce { x, y -> x + y }

    /** Runs [x] in 20 ms buffers; the even-out's gain after each. */
    private fun gains(s: SoundSettings, x: ShortArray, channels: Int = 2): List<Double> {
        val d = SoundDsp(rate, channels)
        val out = mutableListOf<Double>()
        var i = 0
        while (i < x.size) {
            val n = minOf(rate / 50 * channels, x.size - i)
            d.process(x.copyOfRange(i, i + n), n / channels, s)
            out += d.gainDb
            i += n
        }
        return out
    }

    // the owner (2026-11-04): Even volume "comes in and out too often ... kinda bounces": it rode the gain up in every
    // pause and down at every line. Lines (1 s) with the room between them (1 s, 16 dB down): the gain holds
    @Test fun evenHoldsThroughPauses() {
        val talk = parts(*Array(20) { listOf(0.2 to 1.0, 0.03 to 1.0) }.flatMap { it }.toTypedArray())
        val g = gains(SoundSettings.clean("even"), talk)
        val tail = g.drop(g.size / 2)
        assertTrue("the gain swung ${tail.max() - tail.min()} dB", tail.max() - tail.min() < 1.5)
    }

    // a big jump (an explosion, 20 dB over the talk) comes down by at least 6 dB; the talk after it isn't left quieter
    @Test fun evenTamesBigJumps() {
        val s = SoundSettings.clean("even")
        val y = run(s, parts(0.05 to 20.0, 0.5 to 2.0, 0.05 to 5.0), 2)
        val at = { a: Double, b: Double -> SoundDsp.rmsDb(y, (a * rate).toInt() * 2, (b * rate).toInt() * 2, 2, 0) }
        val talk = at(18.0, 20.0)
        val boom = at(21.0, 22.0)
        val after = at(24.0, 25.0)
        assertTrue("the jump came out ${boom - talk} dB over the talk", boom - talk < 20.0 - 6.0)
        assertTrue("the talk after it is ${talk - after} dB quieter", talk - after < 1.5)
    }

    // a quiet scene (16 dB under the talk, for 10 s) stays quiet: the gain doesn't climb to make it loud
    @Test fun evenKeepsQuietScenesQuiet() {
        val g = gains(SoundSettings.clean("even"), parts(0.05 to 20.0, 0.008 to 10.0))
        val before = g[20 * 50 - 1]
        val rose = g.drop(20 * 50).max() - before
        assertTrue("rose $rose dB in the quiet scene", rose < 1.0)
    }

    @Test fun quietIsNotBoosted() {
        val s = SoundSettings.clean("night")
        val hiss = sine(1000.0, 0.001, 5.0)   // (-63 dBFS: below the gate)
        val y = run(s, hiss, 2)
        assertTrue(level(y, 2, 0) < level(hiss, 2, 0) + 1.0)
        val silence = ShortArray(rate * 2)
        assertArrayEquals(silence, run(s, silence, 2))
    }

    @Test fun neverPastTheCeiling() {
        for (mode in listOf("night", "dialogue", "custom", "even")) {
            val s = if (mode == "custom") SoundSettings.clean("custom", 6, 6, 6, "lot") else SoundSettings.clean(mode)
            val loud = sine(150.0, 1.0, 2.0, channels = 6)
            val y = run(s, loud, 6)
            val ceiling = dbToLinear(SoundParams.of(s)!!.ceiling) * 32768
            val peak = y.maxOf { abs(it.toInt()) }
            assertTrue("$mode peak $peak", peak <= ceiling + 2)
        }
    }

    @Test fun neutralCustomIsTheInput() {
        val x = sine(440.0, 0.3, 0.5)
        val y = run(SoundSettings.clean("custom"), x, 2)
        for (i in x.indices) assertTrue("sample $i", abs(x[i] - y[i]) <= 1)
    }

    @Test fun changingSettingsDoesNotClick() {
        val d = SoundDsp(rate, 2)
        val x = sine(300.0, 0.3, 0.2)
        val a = x.copyOf(); d.process(a, a.size / 2, SoundSettings.clean("dialogue"))
        val b = x.copyOf(); d.process(b, b.size / 2, SoundSettings.clean("custom", voice = -6, bass = 6))
        var jump = abs(b[0] - a[a.size - 2])   // (the left channel across the change, and all through the swap)
        for (i in 2 until b.size step 2) jump = maxOf(jump, abs(b[i] - b[i - 2]))
        assertTrue("jump $jump", jump < 1200)   // (a 300 Hz sine at 0.3 moves up to ~400 a sample; the old filters' click was 3351)
    }

    @Test fun anyLayoutAndRate() {
        for (ch in listOf(1, 2, 6, 8)) for (r in listOf(44100, 48000)) {
            val d = SoundDsp(r, ch)
            val x = ShortArray(ch * 4800) { ((it * 37) % 2000 - 1000).toShort() }
            d.process(x, 4800, SoundSettings.clean("night"))
        }
    }

    @Test fun settingsAreCleaned() {
        assertEquals(SoundSettings("off"), SoundSettings.clean("loud"))
        assertEquals(SoundSettings("custom", 6, -6, 0, "off"), SoundSettings.clean("custom", 9, -9, 0, "x"))
        assertEquals(SoundSettings("night"), SoundSettings.clean("night", 3, 3, 3, "lot"))
        assertTrue(!SoundSettings.OFF.active && SoundSettings("even").active)
    }
}
