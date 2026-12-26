package com.counter.mobile.link;

import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import com.facebook.react.bridge.Arguments;
import com.facebook.react.bridge.LifecycleEventListener;
import com.facebook.react.bridge.Promise;
import com.facebook.react.bridge.ReactApplicationContext;
import com.facebook.react.bridge.ReactContextBaseJavaModule;
import com.facebook.react.bridge.ReactMethod;
import com.facebook.react.bridge.WritableMap;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.util.concurrent.atomic.AtomicBoolean;

/** Source integration for a foreground, synthetic React Native development screen. */
public final class CounterLinkModule extends ReactContextBaseJavaModule implements LifecycleEventListener {
    private final PairedDesktop credentials;
    private final NsdManager nsd;
    private final ConnectivityManager connectivity;
    private Probe probe;
    private Advertisement advertisement;

    CounterLinkModule(ReactApplicationContext context) {
        super(context);
        credentials = new PairedDesktop(context);
        nsd = context.getSystemService(NsdManager.class);
        connectivity = context.getSystemService(ConnectivityManager.class);
        context.addLifecycleEventListener(this);
    }

    @Override
    public String getName() {
        return "CounterMobileLink";
    }

    @ReactMethod
    public synchronized void start(String wifiAddress, Promise promise) {
        try {
            stopProbe();
            if (getCurrentActivity() == null || !getCurrentActivity().hasWindowFocus()) {
                throw new IllegalStateException("Open the private app before starting the probe");
            }
            startOnWifi(wifiAddress);
            promise.resolve(statusMap());
        } catch (Exception failure) {
            stopProbe();
            promise.reject("COUNTER_LINK_START", "Could not start the isolated Wi-Fi probe");
        }
    }

    private void startOnWifi(String wifiAddress) throws Exception {
        for (Network network : connectivity.getAllNetworks()) {
            NetworkCapabilities capabilities = connectivity.getNetworkCapabilities(network);
            LinkProperties properties = connectivity.getLinkProperties(network);
            if (capabilities == null || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || properties == null) {
                continue;
            }
            for (LinkAddress link : properties.getLinkAddresses()) {
                InetAddress address = link.getAddress();
                if (address instanceof Inet4Address && (address.isSiteLocalAddress() || address.isLinkLocalAddress())
                        && address.getHostAddress().equals(wifiAddress)) {
                    PhoneTls identity = new PhoneTls(credentials.read() != null);
                    probe = new Probe(identity.context(), address, identity.fingerprint(), credentials);
                    advertisement = new Advertisement();
                    NsdServiceInfo service = new NsdServiceInfo();
                    service.setNetwork(network);
                    service.setServiceName("COUNTER Mobile Development");
                    service.setServiceType("_counterlink._tcp.");
                    service.setPort(probe.port());
                    nsd.registerService(service, NsdManager.PROTOCOL_DNS_SD, advertisement);
                    return;
                }
            }
        }
        throw new IllegalArgumentException("Select an active private Wi-Fi IPv4 address");
    }

    @ReactMethod
    public synchronized void status(Promise promise) {
        try {
            promise.resolve(statusMap());
        } catch (RuntimeException failure) {
            promise.reject("COUNTER_LINK_STATUS", "Could not read the isolated probe status");
        }
    }

    private WritableMap statusMap() {
        WritableMap status = Arguments.createMap();
        status.putBoolean("listening", probe != null);
        status.putBoolean("advertised", advertisement != null && advertisement.registered.get());
        status.putBoolean("paired", credentials.read() != null);
        String pairingUri = probe == null ? null : probe.pairingUri();
        if (pairingUri != null) {
            status.putString("pairingUri", pairingUri);
        }
        return status;
    }

    @ReactMethod
    public synchronized void stop(Promise promise) {
        stopProbe();
        promise.resolve(null);
    }

    @Override
    public void onHostResume() {}

    @Override
    public synchronized void onHostPause() {
        stopProbe();
    }

    @Override
    public synchronized void onHostDestroy() {
        stopProbe();
    }

    private void stopProbe() {
        if (probe != null) {
            try {
                probe.close();
            } catch (IOException failure) {
                // The listener is being discarded. The app must explicitly start another.
            }
            probe = null;
        }
        if (advertisement != null) {
            advertisement.cancelled.set(true);
            advertisement.unregister();
            advertisement = null;
        }
    }

    private final class Advertisement implements NsdManager.RegistrationListener {
        private final AtomicBoolean registered = new AtomicBoolean();
        private final AtomicBoolean cancelled = new AtomicBoolean();

        @Override
        public void onServiceRegistered(NsdServiceInfo service) {
            registered.set(true);
            if (cancelled.get()) {
                unregister();
            }
        }

        void unregister() {
            if (registered.getAndSet(false)) {
                try {
                    nsd.unregisterService(this);
                } catch (IllegalArgumentException ignored) {
                    // Android has already removed this listener.
                }
            }
        }

        @Override
        public void onRegistrationFailed(NsdServiceInfo service, int errorCode) {}

        @Override
        public void onUnregistrationFailed(NsdServiceInfo service, int errorCode) {}

        @Override
        public void onServiceUnregistered(NsdServiceInfo service) {
            registered.set(false);
        }
    }
}
