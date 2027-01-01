package com.tomateto.tomateto

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.os.CancellationSignal
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    companion object {
        private const val LOCATION_CHANNEL = "com.tomateto.tomateto/location"
        private const val REQ_COARSE_LOCATION = 4102
    }

    private var pendingLocationResult: MethodChannel.Result? = null
    private var locationCancellation: CancellationSignal? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, LOCATION_CHANNEL)
            .setMethodCallHandler { call, result ->
                if (call.method == "getCoarseLocation") {
                    handleGetCoarseLocation(result)
                } else {
                    result.notImplemented()
                }
            }
    }

    private fun handleGetCoarseLocation(result: MethodChannel.Result) {
        cancelPendingLocation()
        if (ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.ACCESS_COARSE_LOCATION
            ) == PackageManager.PERMISSION_GRANTED
        ) {
            fetchCoarseLocation(result)
            return
        }
        pendingLocationResult = result
        ActivityCompat.requestPermissions(
            this,
            arrayOf(Manifest.permission.ACCESS_COARSE_LOCATION),
            REQ_COARSE_LOCATION
        )
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_COARSE_LOCATION) return
        val result = pendingLocationResult ?: return
        pendingLocationResult = null
        val granted = grantResults.isNotEmpty() &&
            grantResults[0] == PackageManager.PERMISSION_GRANTED
        if (!granted) {
            result.success(null)
            return
        }
        fetchCoarseLocation(result)
    }

    @SuppressLint("MissingPermission")
    private fun fetchCoarseLocation(result: MethodChannel.Result) {
        val manager = getSystemService(Context.LOCATION_SERVICE) as? LocationManager
        if (manager == null) {
            result.success(null)
            return
        }

        val lastKnown = bestLastKnownCoarseLocation(manager)
        if (lastKnown != null) {
            result.success(locationMap(lastKnown))
            return
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val provider = when {
                manager.isProviderEnabled(LocationManager.NETWORK_PROVIDER) ->
                    LocationManager.NETWORK_PROVIDER
                manager.isProviderEnabled(LocationManager.PASSIVE_PROVIDER) ->
                    LocationManager.PASSIVE_PROVIDER
                else -> null
            }
            if (provider == null) {
                result.success(null)
                return
            }
            val signal = CancellationSignal()
            locationCancellation = signal
            pendingLocationResult = result
            try {
                manager.getCurrentLocation(provider, signal, mainExecutor) { loc ->
                    val active = pendingLocationResult
                    pendingLocationResult = null
                    locationCancellation = null
                    if (active != null) {
                        active.success(loc?.let(::locationMap))
                    }
                }
            } catch (_: SecurityException) {
                pendingLocationResult = null
                locationCancellation = null
                result.success(null)
            } catch (_: IllegalArgumentException) {
                pendingLocationResult = null
                locationCancellation = null
                result.success(null)
            }
            return
        }

        result.success(null)
    }

    @SuppressLint("MissingPermission")
    private fun bestLastKnownCoarseLocation(manager: LocationManager): Location? {
        val providers = listOf(
            LocationManager.NETWORK_PROVIDER,
            LocationManager.PASSIVE_PROVIDER
        )
        var best: Location? = null
        for (provider in providers) {
            val loc = try {
                manager.getLastKnownLocation(provider)
            } catch (_: SecurityException) {
                null
            } catch (_: IllegalArgumentException) {
                null
            } ?: continue
            if (best == null || loc.time > best.time) {
                best = loc
            }
        }
        return best
    }

    private fun locationMap(location: Location): Map<String, Double> = mapOf(
        "latitude" to location.latitude,
        "longitude" to location.longitude
    )

    private fun cancelPendingLocation() {
        locationCancellation?.cancel()
        locationCancellation = null
        pendingLocationResult?.success(null)
        pendingLocationResult = null
    }

    override fun onStop() {
        cancelPendingLocation()
        super.onStop()
    }
}
