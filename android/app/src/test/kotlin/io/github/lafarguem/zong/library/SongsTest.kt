package io.github.lafarguem.zong.library

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class SongsTest {
    @get:Rule val folder = TemporaryFolder()
    private val library get() = folder.root.resolve("songs")
    private val originals by lazy { Originals(folder.root.resolve("originals")) }

    private fun songs() = Songs(library, folder.root.resolve("heard"), Later(folder.root.resolve("later.json")), Takes(folder.root.resolve("takes")), originals)

    private fun fromTheMac(title: String): File {
        library.mkdirs()
        val list = library.resolve("songs.json")
        val listed = if (list.exists()) JSONArray(list.readText()) else JSONArray()
        list.writeText(listed.put(JSONObject().put("title", title).put("original", true)).toString())
        return library.resolve(hashed(title)).apply(File::mkdirs)
    }

    @Test fun `when a take was recorded is read as it's written, and nothing else is`() {
        val at = 1_790_000_040_000  // to the minute
        assertEquals(at, stamped(stamp(at)))
        for (other in listOf("", "Demo", "2026-13-40 25:61", "2026-09-22")) assertNull(stamped(other))
    }

    @Test fun `takes sung alone or along are picked apart only when there are both`() {
        fun take(number: Int, along: Boolean) = Filed("$number", "Harbor Lights", number, "", along, Rated.from(JSONObject()))
        val both = listOf(take(1, false), take(2, true), take(3, false))
        assertEquals(listOf(1, 2, 3), Kind.All.of(both).map(Filed::number))
        assertEquals(listOf(1, 3), Kind.Alone.of(both).map(Filed::number))
        assertEquals(listOf(2), Kind.Along.of(both).map(Filed::number))
        val alone = both.filterNot(Filed::sungAlong)
        assertEquals(alone, Kind.Along.of(alone))
    }

    @Test fun `a song rates as its latest take, sung along or not`() {
        fun take(number: Int, along: Boolean, overall: Double) =
            Filed("$number", "Harbor Lights", number, "", along, Rated.from(JSONObject().put("overall", overall)))
        assertEquals(8.0, Song("Harbor Lights", listOf(take(1, false, 6.0), take(2, true, 8.0))).rating!!, 0.0)
    }

    @Test fun `a song that can't be read doesn't hide the others, and is got again`() {
        fromTheMac("Harbor Lights").resolve("takes.json").writeText("{\"takes\": []}")
        fromTheMac("Gravel Road").resolve("takes.json").writeText("{\"tak")
        assertEquals(listOf("Harbor Lights"), songs().all.map(Song::title))
    }

    @Test fun `an original of the Mac's being changed isn't this phone's until it is`() {
        val place = fromTheMac("Harbor Lights")
        place.resolve("takes.json").writeText("{\"takes\": []}")
        place.resolve("original.json").writeText("{}")
        place.resolve("about.json").writeText(About("Harbor Lights", "It", false, null).json().toString())
        assertNotNull(songs().own("Harbor Lights"))
        assertTrue(originals.place("Harbor Lights").resolve("original.json").exists())
        assertFalse("Harbor Lights" in Originals(folder.root.resolve("originals")).kept)  // the app was killed meanwhile
    }
}
