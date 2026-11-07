package app.encore.tv

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * A kid's asks on its adult's phone (the server's kids.py: more time at bedtime, a title it can't see): a notification
 * with Yes and No (and Always, for a title), answered right there, the phone unlocked for it. Checked every 15 minutes
 * or so while Encore TV is closed (WorkManager's shortest; the owner's pick, no push service), at night too: a kid's
 * ask can't wait for the morning. Only on a phone whose profile has kids profiles (the page says so: Bridge.setKidAsks).
 * While the page is open, its own bar has them at once.
 */
object KidAsks {
    private const val WORK = "encore-kidasks"
    private const val CHANNEL = "kidasks"
    const val ACTION = "app.encore.tv.KID_ANSWER"
    private val ANSWERS = listOf("yes", "always", "no")

    fun schedule(c: Context) {
        val wm = WorkManager.getInstance(c.applicationContext)
        if (Alerts.isTV(c) || !Prefs.kidAsks(c)) { wm.cancelUniqueWork(WORK); return }
        val req = PeriodicWorkRequestBuilder<KidAsksWorker>(15, TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        wm.enqueueUniquePeriodicWork(WORK, ExistingPeriodicWorkPolicy.KEEP, req)
    }

    /** One check (on WorkManager's thread): the asks waiting that weren't told here yet. Returns how many it told. */
    fun check(c: Context): Int {
        if (Alerts.isTV(c) || !Prefs.kidAsks(c)) return 0
        val server = Prefs.server(c)?.trimEnd('/') ?: return 0
        val list = Http.getJson(c, "/api/kids/asks").optJSONArray("asks") ?: return 0
        val all = (0 until list.length()).map { list.getJSONObject(it) }
        val nm = NotificationManagerCompat.from(c)
        val told = Prefs.kidAsksTold(c).toMutableSet()
        for (a in all) {   // (answered meanwhile: on the TV with the PIN, on another device; its notification goes)
            if (a.optString("status") != "waiting" && a.optInt("id").toString() in told) nm.cancel(note(a.optInt("id")))
        }
        val fresh = all.filter { it.optString("status") == "waiting" && it.optInt("id").toString() !in told }
        if (fresh.isEmpty() || !nm.areNotificationsEnabled()) return 0
        channel(c)
        for (a in fresh) {
            post(c, nm, server, a.optInt("id"), a.optString("words"), a.optString("kind") == "watch", null)
            told += a.optInt("id").toString()
        }
        Prefs.setKidAsksTold(c, told.mapNotNull { it.toIntOrNull() }.sorted().takeLast(100).map { it.toString() }.toSet())
        return fresh.size
    }

    /** Yes / Always / No from the notification (KidAnswer, off the main thread). */
    fun answer(c: Context, ask: Int, answer: String, words: String, watch: Boolean) {
        val nm = NotificationManagerCompat.from(c)
        try {
            Http.postJson(c, "/api/kids/asks/$ask", JSONObject().put("answer", answer))
            nm.cancel(note(ask))
        } catch (e: Exception) {   // (offline, signed out): the same choices again, with what went wrong
            val server = Prefs.server(c)?.trimEnd('/') ?: return
            post(c, nm, server, ask, words, watch, "Couldn't send that (${e.message}): try again, or open Encore TV")
        }
    }

    private fun note(ask: Int) = 0x4B1D0000 + (ask and 0xFFFF)

    private fun channel(c: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val m = c.getSystemService(NotificationManager::class.java)
        if (m.getNotificationChannel(CHANNEL) == null) {
            m.createNotificationChannel(NotificationChannel(CHANNEL, "Kids' asks", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Your kids profiles asking for more time, or to watch something"
            })
        }
    }

    private fun post(c: Context, nm: NotificationManagerCompat, server: String, ask: Int, words: String, watch: Boolean, error: String?) {
        val open = PendingIntent.getActivity(c, note(ask), Intent(Intent.ACTION_VIEW, Uri.parse("$server/#/account"), c, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val b = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))   // (Encore's red on the icon and actions, where Android shows it)
            .setContentTitle(words.ifEmpty { "One of your kids asks" }.take(200))
            .setContentText(error ?: "Yes or no?")
            .setContentIntent(open)
            .setAutoCancel(true)
            .setOnlyAlertOnce(error != null)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .setTimeoutAfter(24 * 3600_000L)   // (the server keeps an ask a day)
        for (ans in ANSWERS) {
            if (ans == "always" && !watch) continue
            val i = Intent(c, KidAnswer::class.java).setAction(ACTION)
                .putExtra("ask", ask).putExtra("answer", ans).putExtra("words", words).putExtra("watch", watch)
            val pi = PendingIntent.getBroadcast(c, (ask and 0xFFFFF) * 4 + ANSWERS.indexOf(ans), i,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            b.addAction(NotificationCompat.Action.Builder(0, ans.replaceFirstChar { it.uppercase() }, pi)
                .setAuthenticationRequired(true)   // (the phone unlocked first: not from its lock screen)
                .setShowsUserInterface(false)
                .build())
        }
        try { nm.notify(note(ask), b.build()) } catch (e: SecurityException) { /* (notifications switched off meanwhile) */ }
    }
}

/** WorkManager's turn (about every 15 minutes): one [KidAsks.check]. A failure (offline, signed out) waits for the next. */
class KidAsksWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        try { KidAsks.check(applicationContext) } catch (e: Exception) { /* next time */ }
        return Result.success()
    }
}

/** A kid's ask answered from its notification. */
class KidAnswer : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        if (i.action != KidAsks.ACTION) return
        val ask = i.getIntExtra("ask", 0)
        val answer = i.getStringExtra("answer") ?: return
        if (ask <= 0 || answer !in listOf("yes", "always", "no")) return
        val words = i.getStringExtra("words") ?: ""
        val watch = i.getBooleanExtra("watch", false)
        val done = goAsync()
        Thread {
            try { KidAsks.answer(c.applicationContext, ask, answer, words, watch) } finally { done.finish() }
        }.start()
    }
}
