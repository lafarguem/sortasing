package io.github.lafarguem.zong.library

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption

fun JSONArray.objects() = (0 until length()).map(::getJSONObject)
fun JSONArray.strings() = (0 until length()).map(::getString)
fun JSONObject.text(name: String): String? = if (isNull(name)) null else getString(name)
fun JSONObject.number(name: String): Double? = if (isNull(name)) null else getDouble(name)

/** Writes a file whole: cut short, it's as it was. */
fun File.replace(text: String) {
    val new = resolveSibling("$name.new")
    new.writeText(text)
    Files.move(new.toPath(), toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
}
