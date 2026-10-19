package app.encore.android

import android.media.audiofx.Visualizer
import android.util.Base64
import org.json.JSONObject
import kotlin.math.hypot
import kotlin.math.log10

/**
 * The visualizer's view of the music. The sound comes from the phone's player, not the web
 * page, so Android's Visualizer reads it and the page draws what it sends.
 * (Android asks for the microphone permission for this; nothing is recorded.)
 */
object VizTap {
    @Volatile
    var audioSession = 0
    private var viz: Visualizer? = null
    private var session = 0

    /** True when starting the visualizer just took the music off the low-power audio chip. */
    var leftLowPower = false
        private set

    fun start(send: (JSONObject) -> Unit): Boolean {
        leftLowPower = false
        if (viz != null && session == audioSession) return true
        stop()
        if (audioSession == 0) return false
        // the low-power audio chip's sound can't be read
        leftLowPower = PlaybackService.instance?.setOffload(false) == true
        return try {
            val v = Visualizer(audioSession)
            v.captureSize = minOf(1024, Visualizer.getCaptureSizeRange()[1])
            v.scalingMode = Visualizer.SCALING_MODE_NORMALIZED
            var wave = ByteArray(0)
            v.setDataCaptureListener(object : Visualizer.OnDataCaptureListener {
                override fun onWaveFormDataCapture(vz: Visualizer, data: ByteArray, rate: Int) {
                    wave = data.copyOf()
                }

                override fun onFftDataCapture(vz: Visualizer, fft: ByteArray, rate: Int) {
                    val n = fft.size / 2
                    val mags = ByteArray(n)
                    for (k in 1 until n) {
                        val m = hypot(fft[2 * k].toDouble(), fft[2 * k + 1].toDouble())
                        val db = if (m > 0) 20 * log10(m / 128.0) else -100.0
                        mags[k] = (((db + 60) / 60) * 255).coerceIn(0.0, 255.0).toInt().toByte()
                    }
                    send(
                        JSONObject().put("type", "viz")
                            .put("f", Base64.encodeToString(mags, Base64.NO_WRAP))
                            .put("w", Base64.encodeToString(wave, Base64.NO_WRAP))
                            .put("rate", vz.samplingRate / 1000),
                    )
                }
            }, Visualizer.getMaxCaptureRate(), true, true)
            v.enabled = true
            viz = v
            session = audioSession
            true
        } catch (e: Exception) {
            android.util.Log.w("Encore", "visualizer", e)
            stop()
            PlaybackService.instance?.setOffload(true)
            false
        }
    }

    /** Stops listening. Returns true when that put the music back on the low-power audio chip. */
    fun stop(): Boolean {
        val had = viz != null
        viz?.runCatching {
            enabled = false
            release()
        }
        viz = null
        return had && PlaybackService.instance?.setOffload(true) == true
    }
}
