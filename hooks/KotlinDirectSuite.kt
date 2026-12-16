import java.io.File
import java.lang.reflect.Modifier
import java.util.jar.JarFile
import org.junit.Test
import org.junit.runner.JUnitCore
import org.junit.runner.RunWith

private fun classes(input: File): List<Class<*>> = JarFile(input).use { jar ->
    jar.entries().asSequence().map { it.name }.filter { it.endsWith(".class") }.sorted().map {
        Class.forName(it.removeSuffix(".class").replace('/', '.'), false, Thread.currentThread().contextClassLoader)
    }.toList()
}

fun main(args: Array<String>) {
    require(args.size == 1)
    val all = classes(File(args[0]))
    require(all.none { it.getAnnotation(RunWith::class.java) != null }) { "custom JUnit runners are not supported" }
    val candidates = all.filter { c -> c.methods.any { it.getAnnotation(Test::class.java) != null } }
    require(candidates.isNotEmpty()) { "no JUnit tests found" }
    require(candidates.none { it.isMemberClass || Modifier.isAbstract(it.modifiers) }) {
        "abstract or nested test classes require their project test runner"
    }
    val expected = candidates.sumOf { c -> c.methods.count { it.getAnnotation(Test::class.java) != null } }
    val actual = JUnitCore.runClasses(*candidates.toTypedArray())
    println("JUNIT-EVIDENCE ${actual.runCount} ${actual.ignoreCount} ${actual.failureCount} expected=$expected assumptions=${actual.assumptionFailureCount}")
    if (!actual.wasSuccessful() || actual.runCount != expected || actual.ignoreCount != 0 || actual.assumptionFailureCount != 0) {
        actual.failures.forEach(System.err::println)
        kotlin.system.exitProcess(1)
    }
}
