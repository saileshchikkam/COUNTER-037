import com.counter.mobile.pilot.DiscoveryHint;
import com.counter.mobile.pilot.DiscoveryOffer;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

/** Runs against the compiled Android verifier using a disposable Windows offer. */
public class DiscoveryProbe {
    private static void check(boolean condition) {
        if (!condition) throw new AssertionError("Discovery verification failed");
    }

    public static void main(String[] args) {
        byte[] packet = Base64.getDecoder().decode(args[0]);
        String pin = args[1];
        String source = "192.168.41.20";
        DiscoveryOffer verifier = DiscoveryOffer.INSTANCE;
        DiscoveryHint valid = verifier.verify(packet, source, pin);
        check(valid != null && valid.getPort() == 3039 && valid.getHost().equals(source));
        check(verifier.verify(packet, "192.168.41.21", pin) == null);
        check(verifier.verify(packet, source, "0".repeat(64)) == null);
        String altered = new String(packet, StandardCharsets.US_ASCII).replace("\n3039\n", "\n3040\n");
        check(!altered.equals(new String(packet, StandardCharsets.US_ASCII)));
        check(verifier.verify(altered.getBytes(StandardCharsets.US_ASCII), source, pin) == null);
        check(verifier.verify(new byte[1501], source, pin) == null);
        check(verifier.verify(new byte[]{1, 2, 3}, source, pin) == null);
        System.out.println("Android JVM discovery verifier: 6 checks passed");
    }
}
