package app.encore.tv

import android.app.Activity
import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * The app lock (Account → App lock): when it's on, Encore asks for your fingerprint, face or
 * screen lock when it opens, and when you come back to it after half a minute away. Music keeps
 * playing meanwhile; only the screen is covered. It's off by default, and not offered without a
 * screen lock (nothing to ask) or on a TV.
 */
class AppLock(private val activity: Activity, private val root: FrameLayout, private val allowed: Boolean, private val js: (String) -> Unit) {
    private var locked = enabled()
    private var cover: View? = null
    private var asking = false
    private var away = 0L

    private fun secure() = (activity.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).isDeviceSecure
    fun available() = allowed && secure()
    fun covering() = cover?.visibility == View.VISIBLE
    fun enabled() = available() && Prefs.appLock(activity)

    fun onStart() {
        if (!enabled()) { locked = false; return }
        if (!locked && away > 0 && System.currentTimeMillis() - away > 30_000) locked = true
        if (locked) show()
    }

    fun onStop() { away = System.currentTimeMillis() }

    private fun show() {
        if (cover == null) {
            val dp = activity.resources.displayMetrics.density
            val title = TextView(activity).apply { text = "Encore is locked"; textSize = 20f; setTextColor(Color.WHITE); gravity = Gravity.CENTER }
            val button = Button(activity).apply { text = "Unlock"; setOnClickListener { ask() } }
            val box = LinearLayout(activity).apply {
                orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
                setPadding((24 * dp).toInt(), 0, (24 * dp).toInt(), 0)
                addView(title); addView(button, LinearLayout.LayoutParams(-2, -2).apply { topMargin = (16 * dp).toInt() })
            }
            cover = FrameLayout(activity).apply {
                setBackgroundColor(Color.parseColor("#0F0F10")); isClickable = true; isFocusable = true
                addView(box, FrameLayout.LayoutParams(-1, -2, Gravity.CENTER))
            }
        }
        restack()
        ask()
    }

    /** The screens are rebuilt with root.removeAllViews() (the setup screen, the page): put the cover back on top while locked. */
    fun restack() {
        val c = cover ?: return
        if (!locked) return
        if (c.parent == null) root.addView(c, FrameLayout.LayoutParams(-1, -1))
        c.visibility = View.VISIBLE
        c.bringToFront()
    }

    private fun unlocked() {
        locked = false; asking = false
        cover?.visibility = View.GONE
    }

    /** The system's prompt; [then] is told whether it was passed. */
    private fun authenticate(then: (Boolean) -> Unit) {
        if (asking) return
        asking = true
        if (Build.VERSION.SDK_INT >= 28) {
            val b = BiometricPrompt.Builder(activity).setTitle("Unlock Encore")
            if (Build.VERSION.SDK_INT >= 30) b.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG or BiometricManager.Authenticators.DEVICE_CREDENTIAL)
            else @Suppress("DEPRECATION") b.setDeviceCredentialAllowed(true)
            b.build().authenticate(CancellationSignal(), activity.mainExecutor, object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult?) { asking = false; then(true) }
                override fun onAuthenticationError(code: Int, msg: CharSequence?) { asking = false; then(false) }
            })
        } else {   // Android 8: the screen lock only
            val i = (activity.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).createConfirmDeviceCredentialIntent("Unlock Encore", null)
            if (i == null) { asking = false; then(true) } else { pending = then; activity.startActivityForResult(i, REQUEST) }
        }
    }

    private var pending: ((Boolean) -> Unit)? = null
    fun onResult(request: Int, result: Int): Boolean {
        if (request != REQUEST) return false
        asking = false
        pending?.invoke(result == Activity.RESULT_OK); pending = null
        return true
    }

    private fun ask() = authenticate { ok -> if (ok) unlocked() }

    /** Account's switch. Turning it on is tried first, so it can't lock you out of your own app. */
    fun set(on: Boolean) {
        if (!on) { Prefs.setAppLock(activity, false); js("window.__appLockDone&&window.__appLockDone(false)"); return }
        if (!available()) { js("window.__appLockDone&&window.__appLockDone(false,'Set a screen lock on this phone first')"); return }
        authenticate { ok ->
            if (ok) Prefs.setAppLock(activity, true)
            js("window.__appLockDone&&window.__appLockDone($ok${if (ok) "" else ",'Cancelled'"})")
        }
    }

    companion object { private const val REQUEST = 4801 }
}
