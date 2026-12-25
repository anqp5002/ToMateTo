import 'dart:async';
import 'dart:js_interop';

@JS('navigator.geolocation')
external _Geo? get _geolocation;

extension type _Geo(JSObject _) implements JSObject {
  external void getCurrentPosition(
    JSFunction success,
    JSFunction error,
    JSObject options,
  );
}

extension type _Position(JSObject _) implements JSObject {
  external _Coords get coords;
}

extension type _Coords(JSObject _) implements JSObject {
  external double get latitude;
  external double get longitude;
}

Future<({double latitude, double longitude})?> requestPosition() async {
  final pending = Completer<({double latitude, double longitude})?>();
  try {
    final geo = _geolocation;
    if (geo == null) return null;
    geo.getCurrentPosition(
      ((_Position position) {
        final c = position.coords;
        if (!pending.isCompleted) {
          pending.complete((latitude: c.latitude, longitude: c.longitude));
        }
      }).toJS,
      ((JSObject error) {
        if (!pending.isCompleted) pending.complete(null);
      }).toJS,
      <String, Object>{'timeout': 8000, 'maximumAge': 0}.jsify() as JSObject,
    );
    return await pending.future.timeout(
      const Duration(seconds: 9),
      onTimeout: () => null,
    );
  } catch (_) {
    // Permission and secure-context failures differ between browsers.
    return null;
  }
}
