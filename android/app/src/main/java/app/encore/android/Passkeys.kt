package app.encore.android

import android.app.Activity
import android.os.CancellationSignal
import androidx.credentials.CreateCredentialResponse
import androidx.credentials.CreatePublicKeyCredentialRequest
import androidx.credentials.CredentialManager
import androidx.credentials.CredentialManagerCallback
import androidx.credentials.GetCredentialRequest
import androidx.credentials.GetCredentialResponse
import androidx.credentials.GetPublicKeyCredentialOption
import androidx.credentials.PublicKeyCredential
import androidx.credentials.CreatePublicKeyCredentialResponse
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.CreateCredentialException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.exceptions.NoCredentialException
import org.json.JSONObject

/**
 * Passkeys through Android's own sheet (fingerprint, face or screen lock). The page (passkey.js)
 * gives the server's options as JSON; the answer goes back to it as {response: {...}} or {error}.
 * The sheet only works once Android has checked that this app belongs to the server's address:
 * the server publishes the app's certificate at /.well-known/assetlinks.json (the page tells it
 * when an admin signs in: Bridge.appCert).
 */
object Passkeys {
    private fun fail(message: String) = JSONObject().put("error", message)

    fun create(a: Activity, optionsJson: String, done: (JSONObject) -> Unit) {
        runCatching {
            CredentialManager.create(a).createCredentialAsync(a, CreatePublicKeyCredentialRequest(optionsJson), CancellationSignal(), a.mainExecutor,
                object : CredentialManagerCallback<CreateCredentialResponse, CreateCredentialException> {
                    override fun onResult(result: CreateCredentialResponse) {
                        val json = (result as? CreatePublicKeyCredentialResponse)?.registrationResponseJson
                        if (json == null) return done(fail("Android didn't make a passkey"))
                        val r = JSONObject(json)
                        val resp = r.getJSONObject("response")
                        done(JSONObject().put("response", JSONObject().put("id", r.getString("id"))
                            .put("clientDataJSON", resp.getString("clientDataJSON")).put("attestationObject", resp.getString("attestationObject"))))
                    }
                    override fun onError(e: CreateCredentialException) =
                        done(fail(if (e is CreateCredentialCancellationException) "Cancelled" else (e.message ?: "This device can't make a passkey here")))
                })
        }.onFailure { done(fail(it.message ?: "Passkeys aren't available on this device")) }
    }

    fun get(a: Activity, optionsJson: String, done: (JSONObject) -> Unit) {
        runCatching {
            val request = GetCredentialRequest(listOf(GetPublicKeyCredentialOption(optionsJson)))
            CredentialManager.create(a).getCredentialAsync(a, request, CancellationSignal(), a.mainExecutor,
                object : CredentialManagerCallback<GetCredentialResponse, GetCredentialException> {
                    override fun onResult(result: GetCredentialResponse) {
                        val json = (result.credential as? PublicKeyCredential)?.authenticationResponseJson
                        if (json == null) return done(fail("Android didn't give a passkey"))
                        val r = JSONObject(json)
                        val resp = r.getJSONObject("response")
                        done(JSONObject().put("response", JSONObject().put("id", r.getString("id"))
                            .put("clientDataJSON", resp.getString("clientDataJSON")).put("authenticatorData", resp.getString("authenticatorData"))
                            .put("signature", resp.getString("signature")).put("userHandle", resp.optString("userHandle"))))
                    }
                    override fun onError(e: GetCredentialException) = done(fail(when (e) {
                        is GetCredentialCancellationException -> "Cancelled"
                        is NoCredentialException -> "No passkey for this app on this device: add one first (on the Account page)"
                        else -> e.message ?: "This device can't use a passkey here"
                    }))
                })
        }.onFailure { done(fail(it.message ?: "Passkeys aren't available on this device")) }
    }
}
