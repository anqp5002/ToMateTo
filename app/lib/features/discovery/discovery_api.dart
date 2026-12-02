import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

typedef DeviceLocation = ({double latitude, double longitude});
typedef LocationReader = Future<DeviceLocation?> Function();
typedef NearbyPlaces = ({
  bool usedDefaultLocation,
  List<({String id, String name, int distanceMeters})> places,
});
typedef DishSuggestion = ({String name, String? reason});

final class DiscoveryApi {
  const DiscoveryApi(this._transport);
  final GraphQLTransport _transport;

  Future<Result<NearbyPlaces>> nearby(DeviceLocation? location) async {
    final response = await _transport.query(
      r'''query Nearby($location: LocationInput) {
        nearbyPlaces(location: $location) {
          usedDefaultLocation places { id name distanceMeters }
        }
      }''',
      variables: {
        'location': location == null
            ? null
            : {'latitude': location.latitude, 'longitude': location.longitude},
      },
      auth: AuthMode.none,
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      final data = response.data!['nearbyPlaces'] as JsonMap;
      return Result.success((
        usedDefaultLocation: data['usedDefaultLocation'] as bool,
        places: (data['places'] as List<Object?>)
            .cast<JsonMap>()
            .map(
              (place) => (
                id: place['id'] as String,
                name: place['name'] as String,
                distanceMeters: place['distanceMeters'] as int,
              ),
            )
            .toList(),
      ));
    } on TypeError {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }

  Future<Result<DishSuggestion?>> randomDish() async {
    final response = await _transport.query(
      'query RandomDish { randomDish { state dish { name } reason } }',
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      final data = response.data!['randomDish'] as JsonMap?;
      if (data == null || data['state'] == 'EMPTY') {
        return const Result.success(null);
      }
      if (data['state'] != 'READY') {
        return Result.failed(AppFailure(FailureKind.internalError));
      }
      final dish = data['dish'] as JsonMap;
      return Result.success((
        name: dish['name'] as String,
        reason: data['reason'] as String?,
      ));
    } on TypeError {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }
}
