package com.counter.mobile.link;

import java.io.IOException;
import java.net.InetAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.KeyStore;
import java.security.MessageDigest;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;

public final class ProbeFixture {
    public static void main(String[] args) throws Exception {
        char[] password = "test-fixture".toCharArray();
        KeyStore keys = KeyStore.getInstance("PKCS12");
        try (var source = Files.newInputStream(Path.of(args[0]))) {
            keys.load(source, password);
        }
        KeyManagerFactory manager = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        manager.init(keys, password);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(manager.getKeyManagers(), null, null);
        String pin = Probe.hex(MessageDigest.getInstance("SHA-256")
                .digest(keys.getCertificate("fixture").getEncoded()));
        Path saved = Path.of(args[1]);
        Probe.Credentials credentials = new Probe.Credentials() {
            @Override
            public byte[] read() {
                try {
                    return Files.exists(saved) ? Files.readAllBytes(saved) : null;
                } catch (IOException error) {
                    throw new IllegalStateException(error);
                }
            }

            @Override
            public boolean enroll(byte[] digest) {
                try {
                    Files.write(saved, digest, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE,
                            StandardOpenOption.SYNC);
                    return true;
                } catch (IOException error) {
                    throw new IllegalStateException(error);
                }
            }
        };
        try (Probe probe = new Probe(context, InetAddress.getByName("127.0.0.1"), pin, credentials)) {
            System.out.println(probe.port());
            System.out.println(probe.pairingUri());
            System.in.read();
        }
    }
}
