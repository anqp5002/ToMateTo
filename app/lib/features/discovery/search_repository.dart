import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

final class DiscoverySearchRepository {
  const DiscoverySearchRepository(this._transport);

  final GraphQLTransport _transport;

  Future<Result<List<String>>> search(String query) async {
    final TransportResponse response = await _transport.query(
      r'''query DiscoverySearch($query: String!) {
        search(query: $query) {
          edges { node {
            dish { name }
            restaurant { name }
            post { dishName }
          } }
        }
      }''',
      variables: {'query': query},
    );
    if (!response.isSuccess) {
      return Result<List<String>>.failed(AppFailure.fromTransport(response));
    }
    final Object? connection = response.data?['search'];
    final Object? edges = connection is JsonMap ? connection['edges'] : null;
    if (edges is! List<Object?>) {
      return Result<List<String>>.failed(AppFailure(FailureKind.internalError));
    }
    final results = edges
        .whereType<JsonMap>()
        .map((edge) => edge['node'])
        .whereType<JsonMap>()
        .map(_name)
        .whereType<String>()
        .toList();
    return Result<List<String>>.success(results);
  }

  String? _name(JsonMap node) {
    for (final (String key, String name) in [
      ('dish', 'name'),
      ('restaurant', 'name'),
      ('post', 'dishName'),
    ]) {
      final Object? value = node[key];
      if (value is JsonMap && value[name] is String) {
        return value[name] as String;
      }
    }
    return null;
  }
}
