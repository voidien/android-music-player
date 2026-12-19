package app.encore.tv

import android.app.Activity
import android.content.Context
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONObject
import org.unifiedpush.android.connector.FailedReason
import org.unifiedpush.android.connector.PushService
import org.unifiedpush.android.connector.UnifiedPush
import org.unifiedpush.android.connector.data.PushEndpoint
import org.unifiedpush.android.connector.data.PushMessage

/**
 * Nudges from the server through the phone's ntfy app (UnifiedPush; the server's push.py): Get it ready moved on, so
 * [ReadyNotes] looks at once. The ntfy app (pointed at the server's ntfy: Profiles & server → Push to phones) gives
 * this app an address of its own; it's handed to the server for the profile the app is signed in to, again at each
 * start and about hourly (a profile switched meanwhile). A nudge carries nothing but what kind of thing changed.
 * Phones only; without the ntfy app nothing happens (the 15-minute looks still run).
 */
object PushNudges {
    private const val HAND = "encore-push-hand"

    /** At start (an Activity: the first time, ntfy may want to confirm the link). */
    fun start(a: Activity) {
        if (!ReadyNotes.wanted(a)) return
        try {
            UnifiedPush.tryUseCurrentOrDefaultDistributor(a) { ok ->
                if (ok) UnifiedPush.register(a, messageForDistributor = "Encore TV: Get it ready on this phone")
            }
        } catch (e: Exception) { /* (no distributor, or it refused: the looks every 15 minutes still run) */ }
        handSoon(a)
    }

    /** Hand the address to the server, in the background. */
    fun handSoon(c: Context) {
        if (Prefs.pushEndpoint(c) == null) return
        val req = OneTimeWorkRequestBuilder<PushHandWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(c.applicationContext).enqueueUniqueWork(HAND, ExistingWorkPolicy.REPLACE, req)
    }

    /** Hand it now (a worker's thread). */
    fun hand(c: Context) {
        val ep = Prefs.pushEndpoint(c) ?: return
        if (!ReadyNotes.wanted(c)) return
        Http.postJson(c, "/api/tv/push", JSONObject().put("endpoint", ep))
    }

    /** The admin's Test (Profiles & server → Push to phones): said here, so they know this phone gets them. */
    fun tested(c: Context) {
        val nm = NotificationManagerCompat.from(c)
        if (!nm.areNotificationsEnabled()) return
        ReadyNotes.look(c, 0)   // (and its channels made)
        val n = NotificationCompat.Builder(c, "alerts")
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))
            .setContentTitle("Encore can reach this phone")
            .setContentText("Get it ready will show here as it happens")
            .setAutoCancel(true)
            .build()
        try { nm.notify("push-test".hashCode(), n) } catch (e: SecurityException) { }
    }
}

/** UnifiedPush's events for this app (declared in the manifest, not exported). */
class EncorePushService : PushService() {
    override fun onNewEndpoint(endpoint: PushEndpoint, instance: String) {
        Prefs.setPushEndpoint(this, endpoint.url)
        PushNudges.handSoon(this)
    }

    override fun onMessage(message: PushMessage, instance: String) {
        val kind = try { JSONObject(String(message.content)).optString("k") } catch (e: Exception) { "" }
        if (kind == "test") PushNudges.tested(this) else ReadyNotes.look(this, 0)
    }

    override fun onRegistrationFailed(reason: FailedReason, instance: String) { /* (the 15-minute looks still run) */ }

    override fun onUnregistered(instance: String) {
        Prefs.setPushEndpoint(this, null)
    }
}

class PushHandWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        try { PushNudges.hand(applicationContext) } catch (e: Exception) { /* at the next start or hour */ }
        return Result.success()
    }
}
