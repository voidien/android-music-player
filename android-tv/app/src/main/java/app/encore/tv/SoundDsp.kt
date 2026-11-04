package app.encore.tv

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * The player's Sound choice (the page remembers it per show or movie, YouTube apart; the same as the page's `Sound`):
 * off, even (Even volume), dialogue (Clear dialogue), night, custom (voice, bass, treble -6..+6 dB; even: off, little, lot).
 */
data class SoundSettings(val mode: String = "off", val voice: Int = 0, val bass: Int = 0, val treble: Int = 0, val even: String = "off") {
    val active get() = mode in MODES && mode != "off"

    companion object {
        val MODES = listOf("off", "even", "dialogue", "night", "custom")
        val EVENS = listOf("off", "little", "lot")
        val OFF = SoundSettings()
        fun clean(mode: String?, voice: Int = 0, bass: Int = 0, treble: Int = 0, even: String? = "off"): SoundSettings {
            val m = if (mode in MODES) mode!! else "off"
            return if (m != "custom") SoundSettings(m)
            else SoundSettings(m, voice.coerceIn(-6, 6), bass.coerceIn(-6, 6), treble.coerceIn(-6, 6), if (even in EVENS) even!! else "off")
        }
    }
}

/** What a choice means, in numbers (dB, Hz; the page's `Sound.params` is the same table). */
class SoundParams(
    val centre: Double, val surround: Double, val lfe: Double,   // 5.1 / 7.1: the channels' gains
    val hpf: Double, val peak: Double, val low: Double, val high: Double,   // high-pass (0: none), voice peak at 2.5 kHz, shelves 150 Hz / 6 kHz
    val agc: Agc?, val comp: Comp?, val ceiling: Double, val tame: Tame? = null,
) {
    /** The slow gain that evens the volume out: toward [target] (dB), within [down]..[up], moving at most [upRate] /
     *  [downRate] dB a second, held while the sound is below [gate] (quiet: not boosted).
     *  With [relGate] > 0 it goes by the usual level (followed over [window] s) instead of the last 0.4 s, and only
     *  sound within [relGate] dB of it counts: pauses and quiet scenes don't raise the gain, a short loud moment
     *  doesn't lower it (that's [Tame]'s), and a change that lasts [settle] s does count (a louder film). */
    class Agc(val target: Double, val up: Double, val down: Double, val upRate: Double, val downRate: Double, val gate: Double = -45.0,
              val window: Double = 3.0, val relGate: Double = 0.0, val settle: Double = 4.0)
    class Comp(val threshold: Double, val ratio: Double, val attack: Double, val release: Double)
    /** Loud moments come down gently: sound over [threshold] (dB, after the slow gain, over 0.3 s) is lowered by
     *  [ratio], in over [attack] s and back over [release] s (slow, so it doesn't pump). */
    class Tame(val threshold: Double, val ratio: Double, val attack: Double, val release: Double)

    companion object {
        // Even volume, gentle (the owner, 2026-11-04: the first version bounced: it rode a 0.4 s level up in every
        // pause and down at every line): the usual level sets the gain slowly, big jumps over it are tamed
        private val EVEN = Agc(-18.0, 8.0, -10.0, 0.75, 2.0, gate = -50.0, window = 3.0, relGate = 10.0)
        private val EVEN_TAME = Tame(-12.0, 3.0, 0.08, 0.8)
        private val LITTLE = Agc(-16.0, 6.0, -6.0, 2.0, 6.0)
        private val NIGHT = Agc(-18.0, 12.0, -15.0, 4.0, 20.0)
        private val SQUASH = Comp(-26.0, 3.0, 0.005, 0.15)

        fun of(s: SoundSettings): SoundParams? = when (s.mode) {
            "even" -> SoundParams(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, EVEN, null, -1.0, EVEN_TAME)
            "dialogue" -> SoundParams(6.0, -2.0, -3.0, 90.0, 4.0, -2.0, 0.0, null, null, -1.0)
            "night" -> SoundParams(6.0, -3.0, -6.0, 90.0, 3.0, -3.0, 0.0, NIGHT, SQUASH, -2.0)
            "custom" -> SoundParams(min(9.0, s.voice * 1.5), 0.0, 0.0, if (s.voice > 0) 80.0 else 0.0, s.voice.toDouble(), s.bass.toDouble(), s.treble.toDouble(),
                when (s.even) { "little" -> LITTLE; "lot" -> NIGHT; else -> null }, if (s.even == "lot") SQUASH else null, -1.0)
            else -> null
        }
    }
}

fun dbToLinear(db: Double) = 10.0.pow(db / 20.0)
fun linearToDb(x: Double) = if (x <= 1e-12) -240.0 else 20.0 * log10(x)

/** One RBJ ("Audio EQ Cookbook") filter, transposed direct form II. */
class Biquad {
    private var b0 = 1.0; private var b1 = 0.0; private var b2 = 0.0; private var a1 = 0.0; private var a2 = 0.0
    private var z1 = 0.0; private var z2 = 0.0
    var flat = true
        private set

    fun highPass(rate: Int, f: Double, q: Double = 0.7071) {
        val w = 2 * PI * f / rate; val alpha = sin(w) / (2 * q); val c = cos(w); val a0 = 1 + alpha
        set((1 + c) / 2 / a0, -(1 + c) / a0, (1 + c) / 2 / a0, -2 * c / a0, (1 - alpha) / a0)
    }

    fun peaking(rate: Int, f: Double, q: Double, db: Double) {
        if (db == 0.0) return none()
        val a = 10.0.pow(db / 40); val w = 2 * PI * f / rate; val alpha = sin(w) / (2 * q); val c = cos(w); val a0 = 1 + alpha / a
        set((1 + alpha * a) / a0, -2 * c / a0, (1 - alpha * a) / a0, -2 * c / a0, (1 - alpha / a) / a0)
    }

    fun lowShelf(rate: Int, f: Double, db: Double) = shelf(rate, f, db, true)
    fun highShelf(rate: Int, f: Double, db: Double) = shelf(rate, f, db, false)

    private fun shelf(rate: Int, f: Double, db: Double, low: Boolean) {
        if (db == 0.0) return none()
        val a = 10.0.pow(db / 40); val w = 2 * PI * f / rate; val c = cos(w); val alpha = sin(w) / 2 * sqrt(2.0)   // (slope 1)
        val sa = 2 * sqrt(a) * alpha
        if (low) {
            val a0 = (a + 1) + (a - 1) * c + sa
            set(a * ((a + 1) - (a - 1) * c + sa) / a0, 2 * a * ((a - 1) - (a + 1) * c) / a0, a * ((a + 1) - (a - 1) * c - sa) / a0,
                -2 * ((a - 1) + (a + 1) * c) / a0, ((a + 1) + (a - 1) * c - sa) / a0)
        } else {
            val a0 = (a + 1) - (a - 1) * c + sa
            set(a * ((a + 1) + (a - 1) * c + sa) / a0, -2 * a * ((a - 1) + (a + 1) * c) / a0, a * ((a + 1) + (a - 1) * c - sa) / a0,
                2 * ((a - 1) - (a + 1) * c) / a0, ((a + 1) - (a - 1) * c - sa) / a0)
        }
    }

    fun none() { flat = true; b0 = 1.0; b1 = 0.0; b2 = 0.0; a1 = 0.0; a2 = 0.0 }

    private fun set(b0: Double, b1: Double, b2: Double, a1: Double, a2: Double) {
        flat = false; this.b0 = b0; this.b1 = b1; this.b2 = b2; this.a1 = a1; this.a2 = a2
    }

    fun reset() { z1 = 0.0; z2 = 0.0 }

    fun run(x: Double): Double {
        if (flat) return x
        val y = b0 * x + z1
        z1 = b1 * x - a1 * y + z2
        z2 = b2 * x - a2 * y
        return y
    }
}

/**
 * The Sound tools on interleaved 16-bit PCM (what the app's player hands its audio processors), in place:
 *  - 5.1 / 7.1 (Android's order: 0 L, 1 R, 2 centre, 3 LFE, 4+ surrounds): the centre (voices) up, surrounds and LFE
 *    down; the voice peak on the centre only; the shelves and high-pass on all but the LFE. Fewer channels: all of it
 *    on every channel.
 *  - Even out: a K-weighted level (about LUFS, 0.4 s) and a slow gain toward the target, a few dB a second at most.
 *  - Night: a fast compressor too. Last, a peak limiter (no clipping) and back to 16 bits.
 * Settings change between buffers without a click (gains are eased over ~50 ms; filters keep their state).
 */
class SoundDsp(private val rate: Int, private val channels: Int) {
    private val surroundLayout = channels >= 6
    private var settings: SoundSettings? = null
    private var p: SoundParams? = null
    private val gain = DoubleArray(channels) { 1.0 }
    private val gainTarget = DoubleArray(channels) { 1.0 }
    private val hpf = Array(channels) { Biquad() }
    private val peak = Array(channels) { Biquad() }
    private val low = Array(channels) { Biquad() }
    private val high = Array(channels) { Biquad() }
    private val kHp = Biquad().apply { highPass(rate, 38.0, 0.5) }
    private val kShelf = Biquad().apply { highShelf(rate, 1681.0, 4.0) }
    private val easeK = 1 - exp(-1.0 / (0.05 * rate))
    private val levelK = 1 - exp(-1.0 / (0.4 * rate))
    private var meanSquare = 0.0
    private var pre = 0.0        // dB: room for the fixed boosts (no even-out)
    private var agcDb = 0.0      // dB: the slow gain
    private var agcCount = 0
    private var compEnv = -120.0  // dB
    private var limGain = 1.0
    // a new choice mid-stream: 10 ms out with the old, then in with the new (filters swapped at silence: no click)
    private var pending: SoundSettings? = null
    private var fade = 1.0
    private var fadeDir = 0
    private val fadeStep = 1.0 / (0.01 * rate)
    // what the choice works out to, per sample (configure)
    private var ceiling = 1.0
    private var att = 0.0
    private var rel = 0.0
    private val limRelease = 1 - exp(-1.0 / (0.08 * rate))
    private val agcBlock = max(1, rate / 50)   // (the slow gain moves 50 times a second)
    private val blockSec = agcBlock.toDouble() / rate
    // the usual level (Agc.relGate): a mean square, followed only while the sound is near it; how long it's been far over
    private var usualMs = Double.NaN
    private var overFor = 0.0
    private var holdFor = 0.0   // (s: after a moment outside it, the usual level waits for the sound to settle again)
    // Tame: the level after the slow gain (0.3 s), the lowering it wants (linear) and has
    private val tameK = 1 - exp(-1.0 / (0.3 * rate))
    private var tameMs = 0.0
    private var tameGoal = 1.0
    private var tameGain = 1.0
    private var tameAtt = 0.0
    private var tameRel = 0.0

    /** The gain the even-out uses now, and the level it hears (Stats). */
    @Volatile var gainDb = 0.0
        private set
    @Volatile var levelDb = -120.0
        private set

    fun reset(keepGain: Boolean = true) {
        for (b in hpf + peak + low + high) b.reset()
        kHp.reset(); kShelf.reset()
        meanSquare = 0.0; compEnv = -120.0; limGain = 1.0
        tameMs = 0.0; tameGoal = 1.0; tameGain = 1.0; overFor = 0.0; holdFor = 0.0
        if (!keepGain) { agcDb = 0.0; usualMs = Double.NaN }
    }

    private fun configure(s: SoundSettings) {
        settings = s
        val q = SoundParams.of(s)
        p = q
        if (q == null) return
        for (c in 0 until channels) {
            val lfe = surroundLayout && c == 3
            gainTarget[c] = dbToLinear(when {
                !surroundLayout -> 0.0
                c == 2 -> q.centre
                c == 3 -> q.lfe
                c >= 4 -> q.surround
                else -> 0.0
            })
            if (q.hpf > 0 && !lfe) hpf[c].highPass(rate, q.hpf) else hpf[c].none()
            if (!surroundLayout || c == 2) peak[c].peaking(rate, 2500.0, 0.9, q.peak) else peak[c].none()
            if (!lfe) low[c].lowShelf(rate, 150.0, q.low) else low[c].none()
            if (!lfe) high[c].highShelf(rate, 6000.0, q.high) else high[c].none()
        }
        ceiling = dbToLinear(q.ceiling)
        att = q.comp?.let { 1 - exp(-1.0 / (it.attack * rate)) } ?: 0.0
        rel = q.comp?.let { 1 - exp(-1.0 / (it.release * rate)) } ?: 0.0
        tameAtt = q.tame?.let { 1 - exp(-1.0 / (it.attack * rate)) } ?: 0.0
        tameRel = q.tame?.let { 1 - exp(-1.0 / (it.release * rate)) } ?: 0.0
        if (q.tame == null) { tameGoal = 1.0; tameGain = 1.0 }
        val boost = maxOf(0.0, q.peak, q.low, q.high, if (surroundLayout) q.centre else 0.0)
        pre = if (q.agc == null && boost > 0) -min(6.0, boost) / 2 else 0.0
        if (q.agc == null) agcDb = 0.0
    }

    /** [pcm] holds [frames] × channels samples. */
    fun process(pcm: ShortArray, frames: Int, s: SoundSettings) {
        if (settings == null || p == null) configure(s)   // (the first: at once)
        else if (s != settings && s != pending) { pending = s; fadeDir = -1 }
        if (p == null) return
        val y = DoubleArray(channels)
        for (i in 0 until frames) {
            val base = i * channels
            if (fadeDir == -1) {
                fade -= fadeStep
                if (fade <= 0.0) { fade = 0.0; pending?.let { configure(it) }; pending = null; fadeDir = 1 }
            } else if (fadeDir == 1) {
                fade += fadeStep
                if (fade >= 1.0) { fade = 1.0; fadeDir = 0 }
            }
            val q = p ?: return
            val comp = q.comp
            var sq = 0.0
            var n = 0
            for (c in 0 until channels) {
                gain[c] += (gainTarget[c] - gain[c]) * easeK
                var x = pcm[base + c] / 32768.0 * gain[c]
                x = high[c].run(low[c].run(peak[c].run(hpf[c].run(x))))
                y[c] = x
                if (!(surroundLayout && c == 3)) {   // (the level: all but the LFE, surrounds counted a bit more, as loudness does)
                    val w = if (surroundLayout && c >= 4) 1.41 else 1.0
                    val k = kShelf.run(kHp.run(x))
                    sq += w * k * k; n++
                }
            }
            // (one K-weighting filter shared by all channels: a rough mono sum, fine for a level)
            meanSquare += ((if (n > 0) sq / n else 0.0) - meanSquare) * levelK
            val agc = q.agc
            val tame = q.tame
            if ((agc != null || tame != null) && ++agcCount >= agcBlock) {
                agcCount = 0
                val level = 10 * log10(meanSquare + 1e-12) + 3
                levelDb = level
                if (agc != null && level > agc.gate) {
                    var ref = level
                    var counts = true
                    if (agc.relGate > 0) {
                        if (usualMs.isNaN()) usualMs = meanSquare
                        val off = level - (10 * log10(usualMs + 1e-12) + 3)
                        when {
                            off < -agc.relGate -> { counts = false; overFor = 0.0; holdFor = 1.0 }   // (a pause, a quiet scene: held)
                            off > agc.relGate -> {   // (a loud moment: Tame's; one that lasts is the new level)
                                overFor += blockSec; counts = overFor >= agc.settle
                                if (!counts) holdFor = 1.0
                            }
                            holdFor > 0 -> { holdFor -= blockSec; counts = false; overFor = 0.0 }   // (coming back from one)
                            else -> overFor = 0.0
                        }
                        if (counts) usualMs += (meanSquare - usualMs) * min(1.0, blockSec / agc.window)
                        ref = 10 * log10(usualMs + 1e-12) + 3
                    }
                    if (counts) {
                        val goal = (agc.target - ref).coerceIn(agc.down, agc.up)
                        val step = (if (goal > agcDb) agc.upRate else agc.downRate) * blockSec
                        agcDb += (goal - agcDb).coerceIn(-step, step)
                    }
                }
                if (tame != null) {
                    val over = 10 * log10(tameMs + 1e-12) + 3 - tame.threshold
                    tameGoal = if (over > 0) dbToLinear(-over * (1 - 1 / tame.ratio)) else 1.0
                }
                gainDb = agcDb
            }
            var g = dbToLinear(pre + agcDb)
            if (tame != null) {
                var s2 = 0.0
                for (c in 0 until channels) s2 += y[c] * y[c]
                tameMs += (s2 / channels * g * g - tameMs) * tameK
                tameGain += (tameGoal - tameGain) * (if (tameGoal < tameGain) tameAtt else tameRel)
                g *= tameGain
            }
            if (comp != null) {
                var pk = 0.0
                for (c in 0 until channels) pk = max(pk, abs(y[c] * g))
                val e = linearToDb(pk)
                compEnv += (e - compEnv) * (if (e > compEnv) att else rel)
                if (compEnv > comp.threshold) g *= dbToLinear(-(compEnv - comp.threshold) * (1 - 1 / comp.ratio))
            }
            var pk = 0.0
            for (c in 0 until channels) pk = max(pk, abs(y[c] * g))
            limGain += (1.0 - limGain) * limRelease
            if (pk * limGain > ceiling) limGain = ceiling / pk
            g *= limGain * fade
            for (c in 0 until channels) {
                val v = (y[c] * g * 32768.0).roundToInt()
                pcm[base + c] = v.coerceIn(-32768, 32767).toShort()
            }
        }
    }

    companion object {
        /** (For tests: the RMS of a buffer, in dB below full scale.) */
        fun rmsDb(x: ShortArray, from: Int = 0, to: Int = x.size, step: Int = 1, offset: Int = 0): Double {
            var s = 0.0; var n = 0
            var i = from + offset
            while (i < to) { val v = x[i] / 32768.0; s += v * v; n++; i += step }
            return 10 * log10(s / max(1, n) + 1e-15)
        }
    }
}
