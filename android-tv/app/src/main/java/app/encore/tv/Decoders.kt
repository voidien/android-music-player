package app.encore.tv

import android.content.Context
import android.hardware.display.DisplayManager
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.os.Build
import android.view.Display
import androidx.media3.common.C
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil
import kotlin.math.max
import kotlin.math.min

/**
 * What this phone or TV box decodes in hardware, for the server ("caps", see server/tv.py
 * parse_caps): e.g. "vp9hdr:2160p60,vp9:2160p60,h264:1080p60,opus". Each codec at the biggest size
 * and frame rate its hardware decoder handles, never bigger than the screen (the TV's real panel,
 * even when the box draws its menus at 1080p); phones up to 1440p even on a 1080p screen (Auto
 * still plays the screen's size: ExoPlayer keeps to it; 1440p is there to pick in Quality).
 * "...hdr" when the screen takes HDR10 and the decoder has the HDR10 profile (VP9 profile 2,
 * AV1 Main 10), unless HDR is turned off (the page leaves those out then).
 * Software decoders don't count: they run hot and drop frames.
 * Also "hevc"/"hevchdr" and, without sizes, "dv", "ac3", "eac3", "dts", "truehd" when the device decodes them:
 * Encore TV's movies and shows mark the versions this device can't play (YouTube's plan ignores these).
 */
object Decoders {
    private val FAMILIES = listOf("av1" to MimeTypes.VIDEO_AV1, "vp9" to MimeTypes.VIDEO_VP9, "h264" to MimeTypes.VIDEO_H264,
        "hevc" to MimeTypes.VIDEO_H265)
    private val EXTRAS = listOf("dv" to MimeTypes.VIDEO_DOLBY_VISION, "ac3" to MimeTypes.AUDIO_AC3, "eac3" to MimeTypes.AUDIO_E_AC3,
        "dts" to MimeTypes.AUDIO_DTS, "truehd" to MimeTypes.AUDIO_TRUEHD,
        // old Blu-rays' pictures (their REMUXes): phones have no decoder, some TV boxes do; the page reads these from
        // 1.0.198 on (webOk in web-tv/app.js), so a version the device can't show isn't picked by itself
        "vc1" to MimeTypes.VIDEO_VC1, "mpeg2" to MimeTypes.VIDEO_MPEG2)
    private val SIZES = listOf(2160 to 3840, 1440 to 2560, 1080 to 1920, 720 to 1280, 480 to 854)

    @Volatile
    private var cached: String? = null

    fun isHardware(info: MediaCodecInfo): Boolean {
        if (Build.VERSION.SDK_INT >= 29) return info.isHardwareAccelerated
        val n = info.name.lowercase()
        return !(n.startsWith("omx.google.") || n.startsWith("c2.android.") || n.startsWith("c2.google.") || n.contains(".sw."))
    }

    /** The biggest 16:9 picture worth fetching for this screen. */
    fun screenHeight(context: Context): Int {
        val dm = context.getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        val d = dm.getDisplay(Display.DEFAULT_DISPLAY) ?: return 1080
        var w = 0
        var h = 0
        if (Build.VERSION.SDK_INT >= 23) {
            for (m in d.supportedModes) {
                if (m.physicalWidth.toLong() * m.physicalHeight > w.toLong() * h) {
                    w = m.physicalWidth
                    h = m.physicalHeight
                }
            }
        }
        if (w == 0) {
            val p = android.graphics.Point()
            @Suppress("DEPRECATION")
            d.getRealSize(p)
            w = p.x
            h = p.y
        }
        val long = max(w, h)
        val short = min(w, h)
        return min(short, long * 9 / 16)
    }

    /** The video track playing now is HDR (HDR10, HLG, or Dolby Vision 7/8 played as its HDR10 layer). */
    fun playingHdr(p: Player?): Boolean {
        val f = p?.currentTracks?.groups?.filter { it.type == C.TRACK_TYPE_VIDEO }
            ?.firstNotNullOfOrNull { g -> (0 until g.length).firstOrNull { g.isTrackSelected(it) }?.let { g.getTrackFormat(it) } }
            ?: return false
        val t = f.colorInfo?.colorTransfer
        val codecs = f.codecs ?: ""
        return t == C.COLOR_TRANSFER_ST2084 || t == C.COLOR_TRANSFER_HLG || codecs.contains(".16.09.") ||
            Regex("^(dvhe|dvh1)\\.0[78]").containsMatchIn(codecs)
    }

    /** The screen takes HDR10 (a TV box: the TV it's plugged into, as HDMI tells it). */
    @Suppress("DEPRECATION")
    fun screenHdr10(context: Context): Boolean {
        val dm = context.getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        val d = dm.getDisplay(Display.DEFAULT_DISPLAY) ?: return false
        val hdr10 = Display.HdrCapabilities.HDR_TYPE_HDR10
        if (Build.VERSION.SDK_INT >= 34 && d.mode.supportedHdrTypes.contains(hdr10)) return true
        return d.hdrCapabilities?.supportedHdrTypes?.contains(hdr10) == true
    }

    // MediaCodecInfo.CodecProfileLevel: VP9Profile2HDR / VP9Profile2HDR10Plus, AV1ProfileMain10HDR10 / ...HDR10Plus
    private val HDR_PROFILES = mapOf("vp9" to setOf(0x1000, 0x4000), "av1" to setOf(0x1000, 0x2000),
        "hevc" to setOf(MediaCodecInfo.CodecProfileLevel.HEVCProfileMain10HDR10, 0x2000))   // (0x2000: HDR10+)

    private fun isTv(context: Context) =
        (context.getSystemService(Context.UI_MODE_SERVICE) as android.app.UiModeManager).currentModeType == android.content.res.Configuration.UI_MODE_TYPE_TELEVISION

    fun caps(context: Context): String {
        cached?.let { return it }
        val screen = if (isTv(context)) screenHeight(context) else max(screenHeight(context), 1440)
        val hdrScreen = runCatching { screenHdr10(context) }.getOrDefault(false)
        val out = mutableListOf<String>()
        val codecs = runCatching { MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.toList() }.getOrDefault(emptyList())
        val capped = SIZES.map { it.first }.filter { it <= max(screen + 8, 480) }.maxOrNull() ?: 480
        for ((fam, mime) in FAMILIES) {
            var best: Pair<Int, Int>? = null
            var bestHdr: Pair<Int, Int>? = null
            for (info in codecs) {
                if (info.isEncoder || !isHardware(info) || info.supportedTypes.none { it.equals(mime, true) }) continue
                val type = runCatching { info.getCapabilitiesForType(mime) }.getOrNull() ?: continue
                val vc = type.videoCapabilities ?: continue
                val hdr = hdrScreen && type.profileLevels.any { it.profile in (HDR_PROFILES[fam] ?: emptySet()) }
                for ((h, w) in SIZES) {
                    val fps = when {
                        runCatching { vc.areSizeAndRateSupported(w, h, 60.0) }.getOrDefault(false) -> 60
                        runCatching { vc.areSizeAndRateSupported(w, h, 30.0) }.getOrDefault(false) -> 30
                        else -> 0
                    }
                    if (fps > 0) {
                        if (best == null || h > best.first || (h == best.first && fps > best.second)) best = h to fps
                        if (hdr && (bestHdr == null || h > bestHdr.first || (h == bestHdr.first && fps > bestHdr.second))) bestHdr = h to fps
                        break
                    }
                }
            }
            bestHdr?.let { (h, fps) -> out.add("${fam}hdr:${min(h, capped)}p$fps") }
            best?.let { (h, fps) -> out.add("$fam:${min(h, capped)}p$fps") }
        }
        val opus = codecs.any { !it.isEncoder && it.supportedTypes.any { t -> t.equals(MimeTypes.AUDIO_OPUS, true) } }
        if (out.isNotEmpty() && opus) out.add("opus")
        for ((name, mime) in EXTRAS) {
            if (codecs.any { !it.isEncoder && it.supportedTypes.any { t -> t.equals(mime, true) } }) out.add(name)
        }
        return out.joinToString(",").also { cached = it }
    }

    /** This device's Dolby Vision decoders and the profiles each lists, up to which level, for Stats (the owner,
     *  2026-12-13: their onn showed Dolby Vision for a profile 7 file but HDR10 for a profile 8 one): e.g.
     *  "c2.amlogic.dolby.decoder: 5 (to 9), 8 (to 9)", "none", or a decoder listing nothing. Android's constants are
     *  DolbyVisionProfile = 1 << profile and DolbyVisionLevel = 1 << (level - 1). */
    fun dolbyVision(): String = runCatching {
        val found = MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.filter { !it.isEncoder }.mapNotNull { info ->
            info.supportedTypes.firstOrNull { it.equals(MimeTypes.VIDEO_DOLBY_VISION, true) }?.let { info to it }
        }
        if (found.isEmpty()) "none"
        else found.joinToString("; ") { (info, type) ->
            val top = sortedMapOf<Int, Int>()
            for (pl in info.getCapabilitiesForType(type).profileLevels) {
                if (pl.profile <= 0) continue
                val profile = Integer.numberOfTrailingZeros(pl.profile)
                val level = if (pl.level > 0) Integer.numberOfTrailingZeros(pl.level) + 1 else 0
                top[profile] = max(top[profile] ?: 0, level)
            }
            info.name + ": " + (top.entries.joinToString(", ") { (p, l) -> if (l > 0) "$p (to level $l)" else "$p" }
                .ifEmpty { "no profiles listed" })
        }
    }.getOrDefault("(not known)")

    /**
     * ExoPlayer's decoder choice, video in hardware only: software video decoders are left out
     * whenever a hardware one exists for that format (the server only sends codecs listed in caps,
     * so this is a safety net). Audio decoders are unchanged.
     */
    @UnstableApi
    val hardwareFirst = MediaCodecSelector { mimeType, secure, tunneling ->
        val all = MediaCodecUtil.getDecoderInfos(mimeType, secure, tunneling)
        if (!MimeTypes.isVideo(mimeType)) return@MediaCodecSelector all
        val hw = all.filter { it.hardwareAccelerated }
        hw.ifEmpty { all }
    }
}
