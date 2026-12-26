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
        loadReactNative(this)
        // Initialize the bundled image before the first Fabric surface mounts.
        Fresco.initialize(this)
    }
}
