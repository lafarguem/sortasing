package io.github.lafarguem.zong.library

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import uniffi.zong_core.Wav
import java.io.File

class TakesTest {
    @get:Rule val folder = TemporaryFolder()
    private val rate = 48_000

    private fun record(takes: Takes, seconds: Double): Take {
        val take = takes.begin(null, "Phone microphone")
        Wav.create(takes.file(take).path, rate.toUInt()).use { it.write(List((seconds * rate).toInt()) { 0.1f }) }  // it isn't finished
        return take
    }

    @Test fun `a take cut short is kept, but not a slip of the finger`() {
        val takes = Takes(folder.root)
        val (long, short) = record(takes, 3.0) to record(takes, 0.5)
        val again = Takes(folder.root)  // the app was killed meanwhile
        assertEquals(listOf(long.id), again.all.map(Take::id))
        assertEquals(State.Kept, again.all[0].state)
        assertEquals(3.0, again.all[0].seconds, 0.01)
        assertNull(again[short.id])
    }

    @Test fun `a take that can't be mended isn't deleted`() {
        val takes = Takes(folder.root)
        val take = record(takes, 3.0)
        val file = takes.file(take)
        file.setWritable(false)
        val kept = takes.end(take)
        file.setWritable(true)
        assertNotNull(kept)
        assertEquals(3.0, kept!!.seconds, 0.01)
        assertTrue(file.exists())
    }

    @Test fun `one that can't be written down is still there`() {
        val takes = Takes(folder.root)
        val take = takes.end(record(takes, 2.0))!!
        val own = File(folder.root, take.id)
        own.setWritable(false)  // as when the storage is full
        takes.put(take.copy(state = State.Failed, why = "no"))
        own.setWritable(true)
        assertEquals(State.Failed, takes[take.id]!!.state)
    }

    @Test fun `why it couldn't be sorted is remembered`() {
        val takes = Takes(folder.root)
        takes.put(takes.end(record(takes, 2.0))!!.copy(state = State.Failed, why = NOTHING_HEARD))
        assertEquals(NOTHING_HEARD, Takes(folder.root).all[0].why)
    }
}
