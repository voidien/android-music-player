package app.encore.tv

import android.content.DialogInterface
import android.widget.Toast
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject
import java.util.Locale

/**
 * A movie's or an episode's Audio & subtitles (the gear, or the big controls' button): the file's sound tracks
 * (language, codec, channels) and its subtitles plus the addon's (the page hands those over with the video). The pick
 * goes to the page too, which remembers it for the show.
 */
@UnstableApi
class TracksMenu(private val activity: MainActivity, private val player: () -> Player?, private val stats: () -> Unit) {
    private class Choice(val group: Tracks.Group, val index: Int, val name: String, val selected: Boolean, val playable: Boolean = true)

    private fun lang(f: Format): String? =
        f.language?.takeIf { it.isNotEmpty() && it != C.LANGUAGE_UNDETERMINED }?.let { Util.normalizeLanguageCode(it) }

    private fun langName(code: String?): String {
        if (code == null) return "Unknown language"
        val name = Locale.forLanguageTag(code).getDisplayLanguage(Locale.ENGLISH)
        return if (name.isNullOrEmpty()) code else name
    }

    private fun audioName(f: Format): String {
        val channels = when (f.channelCount) {
            Format.NO_VALUE -> ""
            1 -> "mono"
            2 -> "stereo"
            6 -> "5.1"
            8 -> "7.1"
            else -> "${f.channelCount} channels"
        }
        val codec = when (f.sampleMimeType) {
            MimeTypes.AUDIO_E_AC3_JOC -> "Dolby Atmos"
            MimeTypes.AUDIO_E_AC3 -> "Dolby Digital Plus"
            MimeTypes.AUDIO_AC3 -> "Dolby Digital"
            MimeTypes.AUDIO_TRUEHD -> "TrueHD"
            MimeTypes.AUDIO_DTS, MimeTypes.AUDIO_DTS_HD, MimeTypes.AUDIO_DTS_EXPRESS -> "DTS"
            MimeTypes.AUDIO_AAC -> "AAC"
            MimeTypes.AUDIO_OPUS -> "Opus"
            MimeTypes.AUDIO_FLAC -> "FLAC"
            else -> ""
        }
        return (named(f) + listOf(codec, channels).filter { it.isNotEmpty() }.joinToString(" "))
            .filter { it.isNotBlank() }.distinct().joinToString(" · ")
    }

    /** The language and the track's own label, once: "English (from the 1080p version)", not "English · English (from…)". */
    private fun named(f: Format): List<String> {
        val l = langName(lang(f))
        val label = f.label ?: ""
        return if (l.isNotEmpty() && label.startsWith(l, ignoreCase = true)) listOf(label) else listOf(l, label)
    }

    private fun textName(f: Format): String {
        val forced = (f.selectionFlags and C.SELECTION_FLAG_FORCED) != 0
        return (named(f) + (if (forced) "forced" else "")).filter { it.isNotBlank() }.distinct().joinToString(" · ")
    }

    /** [all]: the ones this device can't play too (marked), so a sound track in the file never just goes missing (the
     *  owner, 2026-11-04: an anime's English dub didn't show up, only Japanese). */
    private fun choices(p: Player, type: Int, all: Boolean = false): List<Choice> {
        val out = mutableListOf<Choice>()
        for (g in p.currentTracks.groups) {
            if (g.type != type) continue
            for (i in 0 until g.length) {
                val ok = g.isTrackSupported(i)
                if (!ok && !all) continue
                val f = g.getTrackFormat(i)
                out += Choice(g, i, if (type == C.TRACK_TYPE_AUDIO) audioName(f) else textName(f), g.isTrackSelected(i), ok)
            }
        }
        return out
    }

    fun open() {
        val p = player() ?: return
        val audio = choices(p, C.TRACK_TYPE_AUDIO)
        val text = choices(p, C.TRACK_TYPE_TEXT)
        val textOff = p.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_TEXT)
        val a = audio.firstOrNull { it.selected }?.name ?: if (audio.isEmpty()) "none" else "automatic"
        val t = if (textOff) "Off" else text.firstOrNull { it.selected }?.name ?: "Off"
        val items = arrayOf("Audio: $a", "Subtitles: $t", "Picture size: " + (PictureSize.NAMES[activity.picture.mode] ?: "Fit"),
            "Sound: " + Sound.name(Sound.settings.mode), "Subtitle timing: " + Sync.subsLabel(), "Audio delay: " + Sync.audioLabel())
        MaterialAlertDialogBuilder(activity)
            .setTitle("Audio, subtitles, picture & sound")
            .setItems(items) { d, which ->
                d.dismiss()
                when (which) {
                    0 -> pickAudio(choices(p, C.TRACK_TYPE_AUDIO, all = true))
                    1 -> pickText(text, textOff)
                    2 -> pickPicture()
                    3 -> activity.soundMenu.open()
                    4 -> sync(subs = true)
                    else -> sync(subs = false)
                }
            }
            .setNegativeButton("Stats") { _, _ -> stats() }
            .show()
    }

    /** The player's Audio button. */
    fun openAudio() { player()?.let { pickAudio(choices(it, C.TRACK_TYPE_AUDIO, all = true)) } }

    /** The phone remote's Audio and Subtitles as a list on the phone (the owner's pick, 2026-11-07): this video's sound
     *  tracks and subtitles with this menu's names ({audio: [{label, on}], text: [...], textOff}); the page passes it on. */
    fun listJson(): org.json.JSONObject {
        val p = player() ?: return org.json.JSONObject()
        fun arr(l: List<Choice>) = org.json.JSONArray().apply { l.forEach { put(org.json.JSONObject().put("label", it.name).put("on", it.selected)) } }
        val text = choices(p, C.TRACK_TYPE_TEXT)
        val off = p.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_TEXT) || text.none { it.selected }
        return org.json.JSONObject().put("audio", arr(choices(p, C.TRACK_TYPE_AUDIO))).put("text", arr(text)).put("textOff", off)
    }

    /** A pick from the phone's list: [index] in listJson's order (subtitles -1: off), told to the page as a pick here is. */
    fun pickFromPhone(kind: String, index: Int) {
        val p = player() ?: return
        if (kind == "audio") {
            val c = choices(p, C.TRACK_TYPE_AUDIO).getOrNull(index) ?: return
            p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
                .setOverrideForType(TrackSelectionOverride(c.group.mediaTrackGroup, c.index)).build()
            tell(lang(c.group.getTrackFormat(c.index)) ?: "", null)
            return
        }
        val b = p.trackSelectionParameters.buildUpon()
        if (index < 0) {
            p.trackSelectionParameters = b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
            tell(null, "off")
            return
        }
        val c = choices(p, C.TRACK_TYPE_TEXT).getOrNull(index) ?: return
        p.trackSelectionParameters = b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
            .setOverrideForType(TrackSelectionOverride(c.group.mediaTrackGroup, c.index)).build()
        tell(null, lang(c.group.getTrackFormat(c.index)) ?: "und")
    }

    /** The player's Subtitles button: the subtitles, plus their look and place. */
    fun openSubtitles() {
        val p = player() ?: return
        pickText(choices(p, C.TRACK_TYPE_TEXT), p.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_TEXT), true)
    }

    /** The player's Picture size button: each size with what it does. */
    fun openPicture() = pickPicture()

    /** English sound from another version of this one, as the page offers it ("English from the 1080p version…"; the
     *  server's borrow.py), or null. Picked: the page gets it ready ({type: "borrow", id}). */
    var lendOffer: String? = null

    private fun pickAudio(list: List<Choice>) {
        if (list.none { it.playable }) Toast.makeText(activity, "This version has no sound track Encore can play here", Toast.LENGTH_SHORT).show()
        val checked = list.indexOfFirst { it.selected }
        val names = list.map { if (it.playable) it.name else "${it.name} · this box can't play it" }
        val offer = lendOffer
        val extra = listOfNotNull(offer, "Audio delay: ${Sync.audioLabel()}…")
        MaterialAlertDialogBuilder(activity)
            .setTitle("Audio")
            .setSingleChoiceItems((names + extra).toTypedArray(), checked) { d, which ->
                d.dismiss()
                if (offer != null && which == list.size) {
                    val id = player()?.currentMediaItem?.mediaId ?: return@setSingleChoiceItems
                    activity.toPage(org.json.JSONObject().put("type", "borrow").put("id", id))
                    return@setSingleChoiceItems
                }
                if (which >= list.size) { sync(subs = false); return@setSingleChoiceItems }
                val p = player() ?: return@setSingleChoiceItems
                val c = list[which]
                if (!c.playable) {   // (in the file, but neither the box nor the TV or receiver takes that kind of sound)
                    Toast.makeText(activity, "This box can't play ${c.name}. Another version may have it in a kind it can (AAC, Dolby Digital).",
                        Toast.LENGTH_LONG).show()
                    return@setSingleChoiceItems
                }
                p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
                    .setOverrideForType(TrackSelectionOverride(c.group.mediaTrackGroup, c.index))
                    .build()
                tell(lang(c.group.getTrackFormat(c.index)) ?: "", null)
            }
            .show()
    }

    private fun pickText(list: List<Choice>, off: Boolean, look: Boolean = false) {
        if (list.isEmpty() && !look) {
            Toast.makeText(activity, "No subtitles for this version", Toast.LENGTH_SHORT).show()
            return
        }
        val extra = if (look) listOf("Subtitle style…", "Move subtitles…", "Subtitle timing: ${Sync.subsLabel()}…") else emptyList()
        val names = (listOf(if (list.isEmpty()) "Off (this version has none)" else "Off") + list.map { it.name } + extra).toTypedArray()
        val sel = list.indexOfFirst { it.selected }
        val checked = if (off || sel < 0) 0 else sel + 1
        MaterialAlertDialogBuilder(activity)
            .setTitle("Subtitles")
            .setSingleChoiceItems(names, checked) { d, which ->
                d.dismiss()
                if (which > list.size) {   // (the look: Account → Captions; moving them; their timing)
                    when (which - list.size) { 1 -> activity.openCaptionStyle(); 2 -> activity.captions.move(); else -> sync(subs = true) }
                    return@setSingleChoiceItems
                }
                val p = player() ?: return@setSingleChoiceItems
                val b = p.trackSelectionParameters.buildUpon()
                if (which == 0) {
                    b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                    p.trackSelectionParameters = b.build()
                    tell(null, "off")
                } else {
                    val c = list[which - 1]
                    b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                        .setOverrideForType(TrackSelectionOverride(c.group.mediaTrackGroup, c.index))
                    p.trackSelectionParameters = b.build()
                    tell(null, lang(c.group.getTrackFormat(c.index)) ?: "und")
                }
            }
            .show()
    }

    /** Subtitle timing (per version: the page remembers it) or the audio delay (this device): a bar the remote moves
     *  with left and right, heard and seen at once; Done keeps it, "As it is" puts it back to 0. */
    fun sync(subs: Boolean) {
        val step = if (subs) Sync.SUB_STEP_MS else Sync.AUDIO_STEP_MS
        val max = if (subs) Sync.SUB_MAX_MS else Sync.AUDIO_MAX_MS
        val steps = max / step
        val start = if (subs) Sync.subsMs else Sync.audioMs
        val dp = { n: Int -> (n * activity.resources.displayMetrics.density).toInt() }
        val value = android.widget.TextView(activity).apply { textSize = 18f; gravity = android.view.Gravity.CENTER }
        val note = android.widget.TextView(activity).apply {
            textSize = 13f; setTextColor(0xB3FFFFFF.toInt())
            text = if (subs) "Left: later. Right: earlier. Remembered for this version."
            else "Left: the sound earlier (a receiver or Bluetooth that lags). Right: later. For this device."
        }
        fun label(ms: Int) = if (subs) Sync.subsLabel(ms) else Sync.audioLabel(ms)
        fun setMs(ms: Int) { if (subs) Sync.setSubsMs(ms) else Sync.setAudioMs(ms); value.text = label(ms) }
        val bar = android.widget.SeekBar(activity).apply {
            this.max = steps * 2
            progress = start / step + steps
            keyProgressIncrement = 1
            isFocusable = true
            setOnSeekBarChangeListener(object : android.widget.SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: android.widget.SeekBar, p: Int, fromUser: Boolean) = setMs((p - steps) * step)
                override fun onStartTrackingTouch(sb: android.widget.SeekBar) {}
                override fun onStopTrackingTouch(sb: android.widget.SeekBar) {}
            })
        }
        value.text = label(start)
        val box = android.widget.LinearLayout(activity).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            setPadding(dp(24), dp(8), dp(24), 0)
            addView(value)
            addView(bar)
            addView(note)
        }
        val keep = {
            val ms = if (subs) Sync.subsMs else Sync.audioMs
            if (subs) {
                val id = player()?.currentMediaItem?.mediaId ?: ""
                activity.toPage(org.json.JSONObject().put("type", "subshift").put("id", id).put("ms", ms))   // (remembered for this version)
            } else Prefs.setAudioDelay(activity, ms)
        }
        val d = MaterialAlertDialogBuilder(activity)
            .setTitle(if (subs) "Subtitle timing" else "Audio delay")
            .setView(box)
            .setPositiveButton("Done") { _, _ -> keep() }
            .setNeutralButton("As it is", null)
            .setOnCancelListener { keep() }   // (Back keeps what you see and hear)
            .show()
        d.getButton(DialogInterface.BUTTON_NEUTRAL)?.setOnClickListener { bar.progress = steps }
        bar.requestFocus()
    }

    private fun pickPicture() {
        val modes = PictureSize.MODES
        // each size's name, and under it (smaller, dimmer) what it does to the picture
        val items = modes.map { m ->
            val name = PictureSize.NAMES[m] ?: m
            val what = PictureSize.WHAT[m] ?: ""
            android.text.SpannableString("$name\n$what").apply {
                val from = name.length + 1
                setSpan(android.text.style.RelativeSizeSpan(0.78f), from, length, 0)
                setSpan(android.text.style.ForegroundColorSpan(0xB3FFFFFF.toInt()), from, length, 0)
            }
        }.toTypedArray<CharSequence>()
        MaterialAlertDialogBuilder(activity)
            .setTitle("Picture size: how the picture fits the screen")
            .setSingleChoiceItems(items, modes.indexOf(activity.picture.mode)) { d, which ->
                d.dismiss()
                activity.picture.pick(modes[which])
            }
            .show()
    }

    /** The page remembers the pick for the show (it starts that way next time). */
    private fun tell(audio: String?, text: String?) {
        val o = JSONObject().put("type", "tracks").put("id", player()?.currentMediaItem?.mediaId ?: "")
        if (audio != null) o.put("audio", audio)
        if (text != null) o.put("text", text)
        activity.toPage(o)
    }
}
