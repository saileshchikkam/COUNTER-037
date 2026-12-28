package com.counter.mobile.pilot

import android.app.Application
import com.facebook.drawee.backends.pipeline.Fresco
import com.facebook.react.PackageList
import com.facebook.react.ReactApplication
import com.facebook.react.ReactHost
import com.facebook.react.ReactNativeApplicationEntryPoint.loadReactNative
import com.facebook.react.defaults.DefaultReactHost.getDefaultReactHost

class MainApplication : Application(), ReactApplication {
    override val reactHost: ReactHost by lazy {
        getDefaultReactHost(
            context = applicationContext,
            packageList = PackageList(this).packages.apply { add(PilotPackage()) },
        )
    }

    override fun onCreate() {
        super.onCreate()
        // Preview variants use the launcher's explicit ADB reverse tunnel. The
        // physical release packages retain the original network configuration.
        if (BuildConfig.DEBUG && packageName.endsWith(".preview")) {
            com.facebook.react.packagerconnection.PackagerConnectionSettings(this)
                .debugServerHost = "127.0.0.1:8081"
        }
        loadReactNative(this)
        // Initialize the bundled image before the first Fabric surface mounts.
        Fresco.initialize(this)
    }
}
