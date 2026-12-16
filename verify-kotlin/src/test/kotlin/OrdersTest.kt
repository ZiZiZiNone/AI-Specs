import java.io.IOException
import kotlinx.coroutines.*
import org.junit.Assert.assertEquals
import org.junit.Test

class OrdersTest {
    @Test fun handledIO() = runBlocking {
        assertEquals(7, loadTotal { 7 })
        assertEquals(-1, loadTotal { throw IOException("unavailable") })
    }

    @Test fun canceledLoadNeverWrites() = runBlocking {
        val started = CompletableDeferred<Unit>()
        val writes = mutableListOf<Int>()
        var cleaned = 0
        val worker = launch {
            try {
                writes += loadTotal {
                    started.complete(Unit)
                    awaitCancellation()
                }
            } finally {
                cleaned++
            }
        }
        started.await()
        worker.cancelAndJoin()
        assertEquals(emptyList<Int>(), writes)
        assertEquals(1, cleaned)
    }
}
