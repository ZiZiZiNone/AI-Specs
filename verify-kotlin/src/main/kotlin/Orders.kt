import java.io.IOException

suspend fun loadTotal(load: suspend () -> Int): Int =
    try { load() } catch (e: IOException) { -1 }
