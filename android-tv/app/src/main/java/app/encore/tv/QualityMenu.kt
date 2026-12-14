package app.encore.tv

import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.view.View
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import com.google.android.material.dialog.MaterialAlertDialogBuilder

/**
 * The player's settings (gear) button opens Quality: Auto or one of the video's sizes (from what
 * the stream offers). Media3's own menu behind that button (speed) isn't used. The choice goes to
 * the page too, which remembers it for the profile. A movie or an episode (one file, ids "a:…"):
 * Audio & subtitles instead (TracksMenu).
 */
@UnstableApi
class QualityMenu(private val activity: MainActivity, view: PlayerView, private val player: () -> Player?) {
    val tracks = TracksMenu(activity, player) { stats() }

    init {
        view.findViewById<View>(androidx.media3.ui.R.id.exo_settings)?.apply {
            contentDescription = "Quality, or audio and subtitles"
            setOnClickListener { open() }
        }
    }

    /** (height, frame rate) of each size the stream offers, biggest first. */
    private fun sizes(): List<Pair<Int, Int>> {
        val p = player() ?: return emptyList()
        return formats(p).map { it.height to (if (it.frameRate > 40) 60 else 30) }
            .sortedWith(compareByDescending<Pair<Int, Int>> { it.first }.thenByDescending { it.second })
            .distinctBy { it.first }
    }

    private fun formats(p: Player) = p.currentTracks.groups.filter { it.type == C.TRACK_TYPE_VIDEO }
        .flatMap { g -> (0 until g.length).map { g.getTrackFormat(it) } }
        .filter { it.height > 0 }

    /** The stream is HDR10 (the server sends one or the other, so it's the same for every size). */
    private fun hdr(): Boolean {
        val f = player()?.let { formats(it).firstOrNull() } ?: return false
        val t = f.colorInfo?.colorTransfer
        return t == C.COLOR_TRANSFER_ST2084 || t == C.COLOR_TRANSFER_HLG || (f.codecs ?: "").contains(".16.09.")
    }

    private fun label(h: Int, fps: Int, hdr: Boolean) =
        (if (h >= 2160) "4K" else "${h}p") + (if (fps > 30) "$fps" else "") + (if (h in 1440 until 2160) " (2K)" else "") + if (hdr) " HDR" else ""

    fun open() {
        if (player()?.currentMediaItem?.mediaId?.startsWith("a:") == true) return tracks.open()
        val list = sizes()
        val hdr = hdr()
        val names = (listOf(if (hdr) "Auto (HDR)" else "Auto") + list.map { label(it.first, it.second, hdr) }).toTypedArray()
        val current = activity.player.quality
        val checked = if (current == 0) 0 else list.indexOfFirst { it.first == current } + 1
        // HDR switch: where this screen and decoder take HDR10 and this video has an HDR copy
        val info = activity.videoHdr
        val canHdr = info?.optBoolean("available") == true && Decoders.caps(activity).contains("hdr:")
        val hdrOn = info?.optBoolean("on") == true
        val b = MaterialAlertDialogBuilder(activity)
            .setTitle("Quality")
            .setSingleChoiceItems(names, checked.coerceAtLeast(0)) { d, which ->
                val h = if (which == 0) 0 else list[which - 1].first
                activity.player.setQuality(h)
                activity.toPage(org.json.JSONObject().put("type", "quality").put("height", h))
                d.dismiss()
            }
            .setNegativeButton("Stats") { _, _ -> stats() }
        // the page keeps the setting (Account → Picture too) and plays this video again from here
        if (canHdr) b.setNeutralButton(if (hdrOn) "HDR: on" else "HDR: off") { _, _ ->
            activity.toPage(org.json.JSONObject().put("type", "hdr").put("on", !hdrOn))
        }
        b.show()
    }

    /** What's really playing: the picture's size, the stream, its colours (HDR10 or SDR), the screen. (Also the
     *  standard controls' More: the gear's own dialog hid it for a movie or an episode, behind Audio & subtitles.) */
    /** The decoder playing the picture; or, when its picture has none on this device (a VC-1 REMUX on a phone), what
     *  kind of picture it is. */
    private fun videoDecoderLine(p: Player): String {
        val g = p.currentTracks.groups.firstOrNull { it.type == C.TRACK_TYPE_VIDEO } ?: return PlaybackService.videoDecoder ?: "not yet"
        if (g.isSelected) return PlaybackService.videoDecoder ?: "not yet"
        val f = g.getTrackFormat(0)
        return "none on this device for its picture (" + (f.sampleMimeType ?: f.codecs ?: "not known") + ")"
    }

    fun stats() {
        val p = player() ?: return
        val f = p.currentTracks.groups.filter { it.type == C.TRACK_TYPE_VIDEO }
            .firstNotNullOfOrNull { g -> (0 until g.length).firstOrNull { g.isTrackSelected(it) }?.let { g.getTrackFormat(it) } }
        val vs = p.videoSize
        val lines = mutableListOf<String>()
        lines += "Picture: " + (if (vs.width > 0) "${vs.width} × ${vs.height}" else "not yet") +
            (f?.frameRate?.takeIf { it > 0 }?.let { " at ${Math.round(it)} fps" } ?: "")
        if (f != null) lines += "Stream: ${f.width} × ${f.height}, ${f.codecs ?: f.sampleMimeType ?: "?"}" +
            (if (f.bitrate > 0) ", ${f.bitrate / 1000} kbps" else "")
        lines += "Colours: " + colours(f)
        val ahead = (p.bufferedPosition - p.currentPosition).coerceAtLeast(0) / 1000
        lines += "Loaded ahead: $ahead s · stopped to load ${activity.player.stalls} time" + (if (activity.player.stalls == 1) "" else "s") + " (not counting the start or seeks)"
        val est = runCatching { androidx.media3.exoplayer.upstream.DefaultBandwidthMeter.getSingletonInstance(activity).bitrateEstimate }.getOrDefault(0L)
        if (est > 0) lines += "Connection speed (the player's estimate): ${String.format(java.util.Locale.US, "%.1f", est / 1e6)} Mbps"
        val af = p.currentTracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
            .firstNotNullOfOrNull { g -> (0 until g.length).firstOrNull { g.isTrackSelected(it) }?.let { g.getTrackFormat(it) } }
        lines += "Sound: " + Sound.describe(af)
        lines += "Connected by: " + connectedBy()
        lines += "This screen takes HDR10: " + if (runCatching { Decoders.screenHdr10(activity) }.getOrDefault(false)) "yes" else "no"
        lines += "Screen right now: " + screenNow()
        lines += "This device can play: " + Decoders.caps(activity).ifEmpty { "(not known)" }
        lines += "Video decoder: " + videoDecoderLine(p)
        lines += "Dolby Vision decoders: " + Decoders.dolbyVision()
        MaterialAlertDialogBuilder(activity)
            .setTitle("Stats")
            .setMessage(lines.joinToString("\n"))
            .setPositiveButton("OK", null)
            .show()
    }

    /** Which way this device reaches the server: the home network (its address), Tailscale (the app's VPN on), or
     * Funnel (the Tailscale name with no Tailscale here: Tailscale's public relay, speed-limited). */
    private fun connectedBy(): String {
        val server = Prefs.server(activity) ?: return "?"
        val host = runCatching { android.net.Uri.parse(server).host }.getOrNull() ?: return "?"
        if (Regex("^(10\\.|192\\.168\\.|172\\.(1[6-9]|2\\d|3[01])\\.)").containsMatchIn(host)) return "your home network ($host)"
        if (host.endsWith(".ts.net")) {
            val cm = activity.getSystemService(ConnectivityManager::class.java)
            val vpn = runCatching { cm?.getNetworkCapabilities(cm.activeNetwork)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true }.getOrDefault(false)
            return if (vpn) "Tailscale ($host)" else "Tailscale Funnel ($host): no Tailscale on this device, so Tailscale's public relay, which is speed-limited"
        }
        return host
    }

    /** Whether the screen is showing HDR at this moment: Android 14+ tells how much brighter than white it lets highlights
     * go (1 = not HDR). Android only does that while an HDR video fills at least half the screen. */
    private fun screenNow(): String {
        if (Build.VERSION.SDK_INT < 34) return "Android 14 or newer tells this"
        val d = activity.display ?: return "not known"
        if (!d.isHdrSdrRatioAvailable) return if (activity.isTV) "the TV shows it (its HDR badge or picture mode)" else "this screen doesn't tell"
        val r = d.hdrSdrRatio
        return if (r > 1.05f) "HDR, highlights up to ${String.format(java.util.Locale.US, "%.1f", r)}× brighter than white"
        else "not HDR" + if (activity.resources.configuration.orientation != android.content.res.Configuration.ORIENTATION_LANDSCAPE && !activity.isTV)
            " (Android shows HDR when the video fills the screen: try full screen)" else ""
    }

    private fun colours(f: androidx.media3.common.Format?): String {
        val c = f?.colorInfo
        val codecs = f?.codecs ?: ""
        // Dolby Vision ("dvhe.08.06": profile 8): with no Dolby Vision decoder, Media3 plays its base layer with the HEVC
        // decoder (profiles 8 and 7: HDR10; 5 has none, its colours come out wrong)
        val dv = Regex("^(dvhe|dvh1|dav1|dvav|dva1)\\.(\\d{2})").find(codecs)
        if (dv != null || f?.sampleMimeType == androidx.media3.common.MimeTypes.VIDEO_DOLBY_VISION) {
            val profile = dv?.groupValues?.get(2)?.toIntOrNull()
            val hasDv = Regex("(^|,)dv(:|,|$)").containsMatchIn(Decoders.caps(activity))
            return when {
                hasDv -> "Dolby Vision" + (profile?.let { " (profile $it)" } ?: "")
                profile == 5 -> "Dolby Vision profile 5: this device has no Dolby Vision decoder, so its colours are wrong (pick another version)"
                else -> "HDR10 (the HDR10 layer of Dolby Vision" + (profile?.let { " profile $it" } ?: "") + "; this device has no Dolby Vision decoder)"
            }
        }
        return when {
            c?.colorTransfer == C.COLOR_TRANSFER_ST2084 -> "HDR10 (PQ, BT.2020)"
            c?.colorTransfer == C.COLOR_TRANSFER_HLG -> "HDR (HLG)"
            codecs.contains(".16.09.") -> "HDR10 (PQ, BT.2020; from the stream's codecs)"
            f == null -> "?"
            // HEVC Main 10 ("hvc1.2…") with no colours in the file's labels: the video itself says (HDR10 copies do)
            c == null && Regex("^(hvc1|hev1)\\.2\\.").containsMatchIn(codecs) -> "10-bit HEVC, not labelled in the file (HDR10 if the video stream carries it)"
            else -> "SDR"
        }
    }
}
