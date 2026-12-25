package io.github.lafarguem.zong.library

import android.net.Uri
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/** What the code on the Mac says: where it is, the secret it asks for, and how to be sure it's that Mac. */
data class Link(val hosts: List<String>, val port: Int, val key: String, val certificate: String) {
    companion object {
        /** Null if the code is something else's. */
        fun from(code: String): Link? {
            val uri = Uri.parse(code)
            val more = Uri.parse("?${uri.encodedFragment.orEmpty()}")
            val certificate = more.getQueryParameter("certificate")?.takeIf { Regex("[0-9a-f]{64}").matches(it) } ?: return null
            val hosts = listOfNotNull(uri.host, more.getQueryParameter("mac")?.takeIf(String::isNotEmpty))
            return Link(hosts, uri.port, (if (uri.isHierarchical) uri.getQueryParameter("key") else null) ?: return null, certificate)
                .takeIf { uri.scheme == "https" && uri.port > 0 && hosts.isNotEmpty() }
        }
    }
}

/** The Mac answered, and said no. */
class Refused(val status: Int) : IOException("the Mac answered $status")

/** Zong on the Mac (phone.py), over the Wi-Fi. Its functions wait for the answer, and throw IOException when it's away. */
class Mac(private val link: Link) {
    private var host = link.hosts.first()  // where it was the last time: its address may change, its name doesn't

    private val sockets = SSLContext.getInstance("TLS").apply {
        init(null, arrayOf(object : X509TrustManager {  // only that Mac's certificate will do
            override fun checkServerTrusted(chain: Array<X509Certificate>, type: String) {
                val digest = MessageDigest.getInstance("SHA-256").digest(chain[0].encoded).joinToString("") { "%02x".format(it) }
                if (digest != link.certificate) throw CertificateException("another Mac")
            }
            override fun checkClientTrusted(chain: Array<X509Certificate>, type: String) = throw CertificateException()
            override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
        }), null)
    }.socketFactory

    private fun <T> ask(path: String, patience: Int = 30_000, prepare: HttpsURLConnection.() -> Unit = {}, answer: (HttpsURLConnection) -> T): T {
        val connection = URL("https", host, link.port, path).openConnection() as HttpsURLConnection
        connection.sslSocketFactory = sockets
        connection.setHostnameVerifier { _, _ -> true }  // the certificate says it's the Mac, whatever its address
        connection.connectTimeout = 3_000
        connection.readTimeout = patience
        connection.setRequestProperty("X-Zong-Key", link.key)
        connection.prepare()
        if (connection.responseCode != 200) { connection.errorStream?.close(); throw Refused(connection.responseCode) }
        return answer(connection)
    }

    /** Finds the Mac among the places it may be. */
    fun find() {
        var away: IOException? = null
        for (place in listOf(host) + (link.hosts - host)) {
            host = place
            try { return ask("/takes", 5_000) { it.inputStream.close() } } catch (refused: Refused) { throw refused } catch (error: IOException) { away = error }
        }
        host = link.hosts.first()
        throw away!!
    }

    fun json(path: String, vararg asked: Pair<String, String>): JSONObject =
        ask(path + query(asked), 120_000) { JSONObject(it.inputStream.use { from -> from.readBytes().decodeToString() }) }

    /** Keeps what the Mac answers in `file`, once it's whole. */
    fun file(file: File, path: String, vararg asked: Pair<String, String>) = ask(path + query(asked), 120_000) {
        val part = file.resolveSibling("${file.name}.${System.nanoTime()}.part")  // it may be asked for twice at once
        it.inputStream.use { from -> part.outputStream().use(from::copyTo) }
        val whole = it.contentLengthLong < 0 || part.length() == it.contentLengthLong
        if (!whole || !part.renameTo(file)) { part.delete(); throw IOException("cut short") }
    }

    fun change(settings: JSONObject) = ask("/settings", prepare = { send(settings.toString().toByteArray()) }) { it.inputStream.close() }

    fun tell(change: Change) = ask(change.path, prepare = { send(JSONObject(change.what).toString().toByteArray()) }) { it.inputStream.close() }

    /** Sends a take, after what was `heard` in it if it's been sorted here: what the Mac calls it. */
    fun send(take: Take, file: File, heard: ByteArray = ByteArray(0)): JSONObject = ask("/takes", 300_000, {
        requestMethod = "POST"
        doOutput = true
        setFixedLengthStreamingMode(heard.size + file.length())
        if (heard.isNotEmpty()) setRequestProperty("X-Heard", "${heard.size}")
        setRequestProperty("Content-Type", "audio/wav")
        setRequestProperty("X-Recorded-At", "${take.started}")
        setRequestProperty("X-Sent-As", take.id)
        if (take.song != null) setRequestProperty("X-Song", Uri.encode(take.song))
        if (take.sungAlong) setRequestProperty("X-Sung-Along", "yes")
        outputStream.use { to -> to.write(heard); file.inputStream().use { it.copyTo(to, 1 shl 18) } }
    }) { JSONObject(it.inputStream.use { from -> from.readBytes().decodeToString() }) }

    /** Sends a song's original, set here: what's kept of it, then its band and its singer. */
    fun give(title: String, artist: String?, folder: File) {
        val parts = listOf(folder.resolve("original.json"), Original.part(folder, "band")!!, Original.part(folder, "voice")!!)
        ask("/library/original", 300_000, {
            requestMethod = "POST"
            doOutput = true
            setFixedLengthStreamingMode(parts.sumOf(File::length))
            setRequestProperty("X-Song", Uri.encode(title))
            if (artist != null) setRequestProperty("X-Artist", Uri.encode(artist))
            setRequestProperty("X-Parts", parts.joinToString(",") { "${it.length()}" })
            outputStream.use { to -> for (part in parts) part.inputStream().use { it.copyTo(to, 1 shl 18) } }
        }) { it.inputStream.close() }
    }

    private fun HttpsURLConnection.send(body: ByteArray) {
        requestMethod = "POST"
        doOutput = true
        setFixedLengthStreamingMode(body.size)
        outputStream.use { it.write(body) }
    }

    private fun query(asked: Array<out Pair<String, String>>) =
        if (asked.isEmpty()) "" else asked.joinToString("&", "?") { (name, value) -> "$name=${Uri.encode(value)}" }
}
