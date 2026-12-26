package com.counter.mobile.link;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.SocketException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;

/** Foreground connectivity probe. Its only operations are enrollment and liveness. */
public final class Probe implements Closeable {
    public interface Credentials {
        byte[] read();
        boolean enroll(byte[] digest);
    }

    private static final long ENROLLMENT_NANOS = TimeUnit.MINUTES.toNanos(2);
    private final SSLServerSocket listener;
    private final Credentials credentials;
    private final byte[] nonce = new byte[32];
    private final long openedAt = System.nanoTime();
    private final String fingerprint;
    private final AtomicReference<SSLSocket> active = new AtomicReference<>();

    public Probe(SSLContext tls, InetAddress address, String fingerprint, Credentials credentials)
            throws IOException {
        if (!(address instanceof java.net.Inet4Address)
                || !(address.isSiteLocalAddress() || address.isLinkLocalAddress() || address.isLoopbackAddress())) {
            throw new IllegalArgumentException("Probe requires one private IPv4 address");
        }
        this.credentials = credentials;
        this.fingerprint = fingerprint;
        new SecureRandom().nextBytes(nonce);
        listener = (SSLServerSocket) tls.getServerSocketFactory().createServerSocket();
        try {
            listener.setEnabledProtocols(new String[]{"TLSv1.2"});
            listener.bind(new InetSocketAddress(address, 0), 4);
        } catch (IOException | RuntimeException error) {
            listener.close();
            throw error;
        }
        Thread worker = new Thread(this::serve, "counter-link-probe");
        worker.setDaemon(true);
        worker.start();
    }

    public int port() {
        return listener.getLocalPort();
    }

    public String pairingUri() {
        if (credentials.read() != null || enrollmentExpired()) {
            return null;
        }
        return "counterlink://pair?host=" + listener.getInetAddress().getHostAddress()
                + "&port=" + port() + "&fingerprint=" + fingerprint + "&nonce=" + hex(nonce);
    }

    public static String hex(byte[] bytes) {
        char[] digits = "0123456789abcdef".toCharArray();
        char[] output = new char[bytes.length * 2];
        for (int i = 0; i < bytes.length; i++) {
            output[2 * i] = digits[(bytes[i] & 255) >>> 4];
            output[2 * i + 1] = digits[bytes[i] & 15];
        }
        return new String(output);
    }

    private static byte[] bytes(String value) {
        if (!value.matches("[0-9a-f]{64}")) {
            return null;
        }
        byte[] result = new byte[32];
        for (int i = 0; i < result.length; i++) {
            result[i] = (byte) Integer.parseInt(value.substring(2 * i, 2 * i + 2), 16);
        }
        return result;
    }

    private void serve() {
        while (!listener.isClosed()) {
            try (SSLSocket peer = (SSLSocket) listener.accept()) {
                active.set(peer);
                if (listener.isClosed()) {
                    return;
                }
                peer.setSoTimeout(2_000);
                peer.startHandshake();
                String response = process(readLine(peer.getInputStream())) ? "OK\n" : "DENIED\n";
                peer.getOutputStream().write(response.getBytes(StandardCharsets.US_ASCII));
            } catch (SocketException error) {
                if (listener.isClosed()) {
                    return;
                }
            } catch (IOException | IllegalStateException ignored) {
                // The client can retry when the response or connection is lost.
            } finally {
                active.set(null);
            }
        }
    }

    private static String readLine(InputStream input) throws IOException {
        StringBuilder line = new StringBuilder(145);
        long started = System.nanoTime();
        for (int i = 0; i < 145; i++) {
            int next = input.read();
            if (next == '\n') {
                return line.toString();
            }
            if (next < 32 || next > 126 || System.nanoTime() - started > TimeUnit.SECONDS.toNanos(3)) {
                break;
            }
            line.append((char) next);
        }
        throw new IOException("Invalid probe request");
    }

    private boolean process(String line) {
        String[] parts = line.split(" ", -1);
        byte[] saved = credentials.read();
        if (parts.length == 3 && parts[0].equals("COUNTER/1") && parts[1].equals("PROBE")) {
            return matches(saved, digest(parts[2]));
        }
        if (parts.length != 4 || !parts[0].equals("COUNTER/1") || !parts[1].equals("PAIR")
                || enrollmentExpired()
                || !matches(nonce, bytes(parts[2]))) {
            return false;
        }
        byte[] received = digest(parts[3]);
        return received != null && (saved == null ? credentials.enroll(received) : matches(saved, received));
    }

    private boolean enrollmentExpired() {
        return System.nanoTime() - openedAt >= ENROLLMENT_NANOS;
    }

    private static byte[] digest(String token) {
        byte[] decoded = bytes(token);
        if (decoded == null) {
            return null;
        }
        try {
            return MessageDigest.getInstance("SHA-256").digest(decoded);
        } catch (java.security.NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }

    private static boolean matches(byte[] actual, byte[] expected) {
        return actual != null && expected != null && MessageDigest.isEqual(actual, expected);
    }

    @Override
    public void close() throws IOException {
        listener.close();
        SSLSocket peer = active.getAndSet(null);
        if (peer != null) {
            peer.close();
        }
    }
}
