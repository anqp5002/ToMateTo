import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import 'browser_position.dart';

typedef Place = ({String name, int distance, Position? location});
typedef Nearby = ({bool defaultLocation, List<Place> places});
typedef Suggestion = ({String name, String reason});
typedef Trends = ({bool waiting, List<String> names});

final class DiscoveryRepository {
  const DiscoveryRepository(this.api);
  final GraphQLTransport api;

  Future<Trends> trends() async {
    final response = await api.query(
      'query Trends {trending {state edges{node{name}}}}',
    );
    final data = response.data?['trending'];
    if (!response.isSuccess || data is! JsonMap) throw const FormatException();
    if (data['state'] == 'WAITING') return (waiting: true, names: <String>[]);
    final edges = data['edges'];
    if (edges is! List<Object?>) throw const FormatException();
    final names = <String>[];
    for (final edge in edges) {
      if (edge case {'node': {'name': final String name}}) {
        names.add(name);
      } else {
        throw const FormatException();
      }
    }
    return (waiting: false, names: names);
  }

  Future<Suggestion?> random() async {
    final response = await api.query(
      'query PickDish {randomDish {state reason dish{name}}}',
    );
    if (!response.isSuccess || !response.data!.containsKey('randomDish')) {
      throw const FormatException();
    }
    final item = response.data?['randomDish'];
    if (item == null || (item is JsonMap && item['state'] == 'EMPTY')) {
      return null;
    }
    if (item case {'dish': {'name': final String name}}) {
      final reason = (item as JsonMap)['reason'];
      return (name: name, reason: reason is String ? reason : 'Món gợi ý');
    }
    throw const FormatException();
  }

  Future<Nearby> nearby(Position? position) async {
    final response = await api.query(
      r'''query Nearby($location: LocationInput) {
        nearbyPlaces(location: $location) {
          usedDefaultLocation places { id name latitude longitude distanceMeters }
        }
      }''',
      variables: {
        if (position != null)
          'location': {
            'latitude': position.latitude,
            'longitude': position.longitude,
          },
      },
    );
    final payload = response.data?['nearbyPlaces'];
    if (!response.isSuccess || payload is! JsonMap) {
      throw const FormatException();
    }
    final rows = payload['places'];
    if (rows is! List<Object?>) throw const FormatException();
    final places = <Place>[];
    for (final row in rows) {
      if (row is! JsonMap) throw const FormatException();
      final distance = row['distanceMeters'];
      final name = row['name'];
      if (distance is! int || name is! String) throw const FormatException();
      if (distance < 0 || distance > 5000) continue;
      final lat = row['latitude'], lng = row['longitude'];
      final location =
          lat is num && lng is num && lat.abs() <= 90 && lng.abs() <= 180
          ? (latitude: lat.toDouble(), longitude: lng.toDouble())
          : null;
      places.add((name: name, distance: distance, location: location));
    }
    places.sort((a, b) => a.distance.compareTo(b.distance));
    return (
      defaultLocation:
          payload['usedDefaultLocation'] as bool? ?? position == null,
      places: places.take(50).toList(),
    );
  }
}
