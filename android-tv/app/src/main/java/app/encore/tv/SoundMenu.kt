package app.encore.tv

import android.content.DialogInterface
import android.text.SpannableString
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.util.TypedValue
import android.view.Gravity
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import kotlin.math.roundToInt

/**
 * The player's Sound list (the big controls' "Sound: …" button, the standard controls' button, More, the gear): each
 * choice with what it does, like Picture size; Custom… opens − / + bars a remote moves with left and right. A pick goes
 * to the page, which remembers it for the show or movie (YouTube apart).
 */
@UnstableApi
class SoundMenu(private val activity: MainActivity) {
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()

    private val what = mapOf(
        "off" to "The sound as it was mixed",
        "even" to "Loud moments come down gently and quiet dubs come up; quiet scenes stay quiet",
        "dialogue" to "Voices brought forward: the centre channel up on surround sound, the voice range lifted on stereo",
        "night" to "Loud moments squashed and quiet ones lifted, voices kept clear: nothing makes you reach for the remote",
        "custom" to "Your own: voices, bass and treble, and how much to even out the volume",
    )

    /** A note on the sound now playing, for the list: what a tool does to passthrough here. */
    private fun note(): String? {
        val f = activity.player.controller?.let { c ->
            c.currentTracks.groups.filter { it.type == androidx.media3.common.C.TRACK_TYPE_AUDIO }
                .firstNotNullOfOrNull { g -> (0 until g.length).firstOrNull { g.isTrackSelected(it) }?.let { g.getTrackFormat(it) } }
        } ?: return null
        val mime = f.sampleMimeType ?: return null
        if (mime == MimeTypes.AUDIO_RAW || mime !in Sound.bitstreamable) return null
        return if (Sound.canDecode(mime)) "This ${Sound.kindOf(mime)} track goes to your TV or receiver as it is: with a Sound choice on, it's decoded here instead (no Atmos or lossless while it's on)."
        else "This ${Sound.kindOf(mime)} track goes to your TV or receiver as it is, and this device can't decode it: Sound can't change it (pick another sound track under Audio)."
    }

    fun open() {
        val modes = SoundSettings.MODES
        val cur = Sound.settings
        val items = modes.map { m ->
            val name = Sound.name(m)
            val desc = what[m] ?: ""
            SpannableString("$name\n$desc").apply {
                val from = name.length + 1
                setSpan(RelativeSizeSpan(0.78f), from, length, 0)
                setSpan(ForegroundColorSpan(0xB3FFFFFF.toInt()), from, length, 0)
            }
        }.toTypedArray<CharSequence>()
        val b = MaterialAlertDialogBuilder(activity)
            .setSingleChoiceItems(items, modes.indexOf(cur.mode).coerceAtLeast(0)) { d, which ->
                d.dismiss()
                val m = modes[which]
                if (m == "custom") custom(if (cur.mode == "custom") cur else SoundSettings("custom"))
                else Sound.pick(SoundSettings.clean(m)) { activity.toPage(it) }
            }
        // (a list and a message can't share a dialog: the note goes under the title)
        val n = note()
        if (n != null) b.setCustomTitle(TextView(activity).apply {
            text = SpannableString("Sound\n$n").apply {
                setSpan(RelativeSizeSpan(0.7f), 6, length, 0)
                setSpan(ForegroundColorSpan(0xB3FFFFFF.toInt()), 6, length, 0)
            }
            textSize = 20f
            setPadding(dp(24), dp(20), dp(24), dp(8))
        }) else b.setTitle("Sound")
        b.show()
    }

    /** Custom: voices, bass, treble (−6..+6 dB) and evening out (off, a little, a lot), heard as you move them. */
    private fun custom(start: SoundSettings) {
        var s = start
        val box = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(24), dp(8), dp(24), 0) }
        fun label(k: String) = when (k) {
            "even" -> when (s.even) { "little" -> "A little"; "lot" -> "A lot"; else -> "Off" }
            else -> { val v = when (k) { "voice" -> s.voice; "bass" -> s.bass; else -> s.treble }; (if (v > 0) "+" else "") + "$v dB" }
        }
        val bars = mutableListOf<Pair<SeekBar, TextView>>()
        fun row(k: String, name: String) {
            val title = TextView(activity).apply { text = name; textSize = 16f }
            val value = TextView(activity).apply { text = label(k); textSize = 16f; gravity = Gravity.END; minWidth = dp(72) }
            val bar = SeekBar(activity).apply {
                max = if (k == "even") 2 else 12
                progress = when (k) { "voice" -> s.voice + 6; "bass" -> s.bass + 6; "treble" -> s.treble + 6; else -> SoundSettings.EVENS.indexOf(s.even).coerceAtLeast(0) }
                keyProgressIncrement = 1
                isFocusable = true
                setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                    override fun onProgressChanged(sb: SeekBar, p: Int, fromUser: Boolean) {
                        s = when (k) {
                            "voice" -> s.copy(voice = p - 6)
                            "bass" -> s.copy(bass = p - 6)
                            "treble" -> s.copy(treble = p - 6)
                            else -> s.copy(even = SoundSettings.EVENS[p.coerceIn(0, 2)])
                        }
                        value.text = label(k)
                        Sound.preview(s)
                    }
                    override fun onStartTrackingTouch(sb: SeekBar) {}
                    override fun onStopTrackingTouch(sb: SeekBar) {}
                })
            }
            bars += bar to value
            box.addView(LinearLayout(activity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                addView(title, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
                addView(value)
            })
            box.addView(bar, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(8) })
        }
        row("voice", "Voices")
        row("bass", "Bass")
        row("treble", "Treble")
        row("even", "Even out the volume")
        Sound.preview(s)
        val d = MaterialAlertDialogBuilder(activity)
            .setTitle("Custom sound")
            .setView(box)
            .setPositiveButton("Done") { _, _ -> Sound.pick(s) { activity.toPage(it) } }
            .setNeutralButton("Flat", null)
            .setOnCancelListener { Sound.pick(s) { activity.toPage(it) } }   // (Back keeps what you hear)
            .show()
        d.getButton(DialogInterface.BUTTON_NEUTRAL)?.setOnClickListener {   // (Flat: all back to 0, the dialog stays)
            for ((i, pair) in bars.withIndex()) pair.first.progress = if (i == 3) 0 else 6
        }
        bars.firstOrNull()?.first?.requestFocus()
    }
}
