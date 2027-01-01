import 'package:flutter/services.dart';

import 'browser_position.dart';

const MethodChannel _locationChannel = MethodChannel(
  'com.tomateto.tomateto/location',
);

/// Requests a single on-demand coarse location on Android via platform channel.
///
/// Returns `null` cleanly when permission is denied, location services are off,
/// the app is backgrounded mid-request, or the platform channel is unavailable.
Future<Position?> requestAndroidPosition() async {
  try {
    final raw = await _locationChannel.invokeMapMethod<String, Object?>(
      'getCoarseLocation',
    );
    if (raw == null) return null;
    final lat = raw['latitude'];
    final lng = raw['longitude'];
    if (lat is! num || lng is! num) return null;
    final latD = lat.toDouble();
    final lngD = lng.toDouble();
    if (!latD.isFinite ||
        !lngD.isFinite ||
        latD.abs() > 90 ||
        lngD.abs() > 180) {
      return null;
    }
    return (latitude: latD, longitude: lngD);
  } on MissingPluginException {
    return null;
  } on PlatformException {
    return null;
  }
}
