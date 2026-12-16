import org.junit.runner.JUnitCore;
import org.junit.runner.Result;

public class Suite {
    public static void main(String[] args) throws Exception {
        Result run = JUnitCore.runClasses(Class.forName("OrdersTest"));
        System.out.printf("JUnit actual ran=%d ignored=%d failed=%d%n",
            run.getRunCount(), run.getIgnoreCount(), run.getFailureCount());
        if (!run.wasSuccessful() || run.getRunCount() != 2 || run.getIgnoreCount() != 0) {
            run.getFailures().forEach(System.err::println);
            System.exit(1);
        }
    }
}
