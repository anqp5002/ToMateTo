import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

class SearchHit {
  const SearchHit(
    this.name,
    this.kind,
    this.postId, {
    this.address,
    this.caption,
    this.author,
    this.imageUrl,
  });
  final String? caption, author, imageUrl;
  final String? address;
  final String name;
  final String kind;
  final String? postId;
}

final class DiscoverySearchRepository {
  const DiscoverySearchRepository(this._transport);

  final GraphQLTransport _transport;

  Future<Result<List<SearchHit>>> search(
    String query, {
    bool postsOnly = false,
    String? type,
  }) async {
    final TransportResponse response = await _transport.query(
      r'''query DiscoverySearch($query: String!, $type: SearchType) {
        search(query: $query, type: $type) {
          edges { node {
            dish { name }
            restaurant { name address }
            post { id dishName caption author { displayName } images { url } }
          } }
        }
      }''',
      variables: {
        'query': query,
        if (postsOnly || type != null) 'type': postsOnly ? 'POST' : type,
      },
    );
    if (!response.isSuccess) {
      return Result<List<SearchHit>>.failed(AppFailure.fromTransport(response));
    }
    final Object? connection = response.data?['search'];
    final Object? edges = connection is JsonMap ? connection['edges'] : null;
    if (edges is! List<Object?>) {
      return Result<List<SearchHit>>.failed(
        AppFailure(FailureKind.internalError),
      );
    }
    final results = edges
        .whereType<JsonMap>()
        .map((edge) => edge['node'])
        .whereType<JsonMap>()
        .map(_name)
        .whereType<SearchHit>()
        .toList();
    return Result<List<SearchHit>>.success(results);
  }

  SearchHit? _name(JsonMap node) {
    for (final (String key, String name) in [
      ('dish', 'name'),
      ('restaurant', 'name'),
      ('post', 'dishName'),
    ]) {
      final Object? value = node[key];
      if (value is JsonMap && value[name] is String) {
        return SearchHit(
          value[name] as String,
          key,
          key == 'post' ? value['id'] as String? : null,
          address: key == 'restaurant' ? value['address'] as String? : null,
          caption: value['caption'] as String?,
          author: switch (value['author']) {
            {'displayName': final String name} => name,
            _ => null,
          },
          imageUrl: switch (value['images']) {
            [{'url': final String url}, ...] when url.isNotEmpty => url,
            _ => null,
          },
        );
      }
    }
    return null;
  }
}
