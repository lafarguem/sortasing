package io.github.lafarguem.zong.library

import org.json.JSONArray
import org.json.JSONObject
import uniffi.zong_core.Guess
import uniffi.zong_core.Heard
import uniffi.zong_core.HeardWord
import uniffi.zong_core.Listened
import uniffi.zong_core.Note
import uniffi.zong_core.Pitch
import uniffi.zong_core.Playing
import java.nio.ByteBuffer
import java.nio.ByteOrder

// What's heard in takes and references, as the Mac writes it (melody.py, rating.py).
private const val MELODY = 1
private const val METRICS = 2
private const val NOTES = 12  // in a chord

private fun floats(bytes: ByteArray) = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)

private fun JSONArray.arrays() = (0 until length()).map(::getJSONArray)

/** Null if it's from another version. */
fun heard(json: JSONObject): Heard? = if (json.getInt("version") != MELODY) null else Heard(
    json.getJSONArray("lines").strings(),
    json.getJSONArray("words").arrays().map { HeardWord(it.getString(0), it.getDouble(1), it.getDouble(2), it.getInt(3).toUInt()) },
    json.getJSONArray("notes").arrays().map { Note(it.getDouble(0), it.getDouble(1), it.getDouble(2).toFloat()) },
    json.optJSONArray("chords")?.arrays()?.let { chords ->
        val bytes = floats(ByteArray(chords.size * NOTES * Float.SIZE_BYTES))
        for (chord in chords) for (note in 0 until NOTES) bytes.putFloat(chord.getDouble(note).toFloat())
        bytes.array()
    })

private fun hundredths(seconds: Double) = Math.round(seconds * 100) / 100.0
private fun thousandths(value: Float) = Math.round(value * 1000.0) / 1000.0

fun Listened.json(): JSONObject = JSONObject()
    .put("start", playing.start).put("end", playing.end)
    .put("metrics", JSONObject().put("version", METRICS).put("pitch_cents", pitch?.off).put("pitch_lean_cents", pitch?.lean).put("tempo_spread", tempo))
    .put("melody", JSONObject().put("version", MELODY).put("lines", JSONArray(heard.lines))
        .put("words", JSONArray(heard.words.map { JSONArray(listOf(it.text, hundredths(it.start), hundredths(it.end), it.line.toInt())) }))
        .put("notes", JSONArray(heard.notes.map { JSONArray(listOf(hundredths(it.start), hundredths(it.end), thousandths(it.pitch))) }))
        .put("chords", heard.chords?.let { chords -> floats(chords).let { JSONArray(List(chords.size / NOTES / Float.SIZE_BYTES) { _ -> JSONArray(List(NOTES) { _ -> thousandths(it.getFloat()) }) }) } } ?: JSONObject.NULL))

fun listened(json: JSONObject): Listened? {
    val metrics = json.getJSONObject("metrics")
    return Listened(Playing(json.getDouble("start"), json.getDouble("end")), heard(json.getJSONObject("melody")) ?: return null,
        metrics.number("pitch_cents")?.let { Pitch(it, metrics.number("pitch_lean_cents")) }, metrics.number("tempo_spread"))
}

fun Guess.json(): JSONObject = JSONObject().put("title", title).put("artist", artist).put("id", id).put("sure", sure)
fun guess(json: JSONObject) = Guess(json.getString("title"), json.getString("artist"), json.getLong("id"), json.getBoolean("sure"))
