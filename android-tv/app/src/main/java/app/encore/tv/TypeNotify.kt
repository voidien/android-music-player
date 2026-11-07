package app.encore.tv

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.RemoteInput
import org.json.JSONObject

/**
 * Type with your phone (on a phone): while this phone controls a TV and the TV opens a text box (a search, say), the
 * page asks for this notification when its remote isn't in front. Its reply field types onto the TV (the page sends
 * it, with Enter). A password box, or the PIN lock on: no reply field; tapping it opens the remote (after the PIN).
 * "Turn off" stops these on this phone (Account turns them back on). Only while controlling a TV: the page is open
 * then, so the reply goes straight to it.
 */
object TypeNotify {
    private const val CHANNEL = "typing"
    private const val ID = 7301
    const val ACTION_REPLY = "app.encore.tv.TYPE_REPLY"
    const val ACTION_OFF = "app.encore.tv.TYPE_OFF"
    const val KEY_TEXT = "text"

    /** A reply (or a tap) that came while the page wasn't open; the page takes it once it's back (Bridge.takeTypeReply). */
    @Volatile
    var pending: JSONObject? = null

    fun take(): String = pending?.also { pending = null }?.toString() ?: ""

    private fun channel(c: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val m = c.getSystemService(NotificationManager::class.java)
        if (m.getNotificationChannel(CHANNEL) == null) {
            m.createNotificationChannel(NotificationChannel(CHANNEL, "Typing on your TV", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "While this phone controls your TV: type into a text box the TV opened"
                setSound(null, null)
            })
        }
    }

    /** {screen, label, kind, field, locked} from the page. */
    fun show(c: Context, o: JSONObject) {
        if (!Prefs.typeNotify(c)) return
        val nm = NotificationManagerCompat.from(c)
        if (!nm.areNotificationsEnabled()) return
        channel(c)
        val label = o.optString("label").ifEmpty { "Text" }.take(80)
        val field = o.optString("field").take(24)
        val open = PendingIntent.getActivity(c, ID, Intent(c, MainActivity::class.java).putExtra("encore.type", "open")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val off = PendingIntent.getBroadcast(c, ID + 1, Intent(c, TypeReply::class.java).setAction(ACTION_OFF), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val locked = o.optBoolean("locked")
        val password = o.optString("kind") == "password"
        val b = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))   // (Encore's red on the icon and actions, where Android shows it)
            .setContentTitle("Type on ${o.optString("screen").ifEmpty { "your TV" }.take(60)}")
            .setContentText(if (locked) "$label · unlock Encore TV to type" else if (password) "$label · tap to type it on the remote" else label)
            .setContentIntent(open)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .setTimeoutAfter(15 * 60_000L)
            .addAction(0, "Turn off", off)
        if (!locked && !password) {   // (a password typed into a notification would show in it: the remote instead)
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            val reply = PendingIntent.getBroadcast(c, ID + 2, Intent(c, TypeReply::class.java).setAction(ACTION_REPLY).putExtra("field", field), flags)
            val input = RemoteInput.Builder(KEY_TEXT).setLabel(label).build()
            b.addAction(NotificationCompat.Action.Builder(R.drawable.ic_notification, "Type", reply)
                .addRemoteInput(input)
                .setAllowGeneratedReplies(false)
                .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_REPLY)
                .setShowsUserInterface(false)
                .build())
        }
        try { nm.notify(ID, b.build()) } catch (e: SecurityException) { /* (notifications switched off meanwhile) */ }
    }

    fun cancel(c: Context) = NotificationManagerCompat.from(c).cancel(ID)

    /** A reply that couldn't go (the page wasn't open): kept, and a tap opens the app, which sends it. */
    fun waiting(c: Context) {
        val nm = NotificationManagerCompat.from(c)
        if (!nm.areNotificationsEnabled()) return
        channel(c)
        val open = PendingIntent.getActivity(c, ID, Intent(c, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val b = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))   // (Encore's red on the icon and actions, where Android shows it)
            .setContentTitle("Open Encore TV to send it to your TV")
            .setContentIntent(open)
            .setAutoCancel(true)
            .setTimeoutAfter(5 * 60_000L)
        try { nm.notify(ID, b.build()) } catch (e: SecurityException) { }
    }
}

/** The typing notification's reply field and its Turn off button. */
class TypeReply : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        when (i.action) {
            TypeNotify.ACTION_OFF -> {
                Prefs.setTypeNotify(c, false)
                TypeNotify.cancel(c)
            }
            TypeNotify.ACTION_REPLY -> {
                val text = RemoteInput.getResultsFromIntent(i)?.getCharSequence(TypeNotify.KEY_TEXT)?.toString()?.take(300) ?: return
                val msg = JSONObject().put("type", "typereply").put("text", text).put("field", i.getStringExtra("field") ?: "")
                if (NativeEvents.pageOpen) {
                    TypeNotify.cancel(c)   // (done: otherwise Android keeps showing it as sending)
                    NativeEvents.emit(msg)
                } else {
                    TypeNotify.pending = msg
                    TypeNotify.waiting(c)
                }
            }
        }
    }
}
