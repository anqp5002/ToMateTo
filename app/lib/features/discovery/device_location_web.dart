import 'dart:async';
import 'dart:js_interop';

@JS('navigator.geolocation')
external Geolocation? get _geolocation;

extension type Geolocation(JSObject _) implements JSObject {
  external void getCurrentPosition(JSFunction success, JSFunction error);
}

extension type _Position(JSObject _) implements JSObject {
  external _Coordinates get coords;
}

extension type _Coordinates(JSObject _) implements JSObject {
  external double get latitude;
  external double get longitude;
}

Future<({double latitude, double longitude})?> readDeviceLocation() async {
  final service = _geolocation;
  if (service == null) return null;
  final result = Completer<({double latitude, double longitude})?>();
  service.getCurrentPosition(
    ((_Position position) {
      final coordinates = position.coords;
      result.complete((
        latitude: coordinates.latitude,
        longitude: coordinates.longitude,
      ));
    }).toJS,
    ((JSObject _) => result.complete(null)).toJS,
  );
  return result.future.timeout(
    const Duration(seconds: 8),
    onTimeout: () => null,
  );
}
