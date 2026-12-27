import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../core/failure/app_failure.dart';
import '../core/session/session_store.dart';
import '../core/transport/graphql_transport.dart';
import '../core/transport/transport_response.dart';

final class ContentFailure implements Exception {
  const ContentFailure(this.failure);
  final AppFailure failure;
}

final class PostData {
  const PostData(this.json);
  final JsonMap json;
  String get id => json['id']! as String;
  String get dishName => json['dishName']! as String;
  String get caption => json['caption'] as String? ?? '';
  String get address => json['address'] as String? ?? '';
  String? get priceRange => json['priceRange'] as String?;
  JsonMap get author => json['author']! as JsonMap;
  List<JsonMap> get images =>
      (json['images']! as List<Object?>).cast<JsonMap>();
}

final class ContentPage {
  const ContentPage(this.posts, this.cursor, this.hasNext);
  final List<PostData> posts;
  final String? cursor;
  final bool hasNext;
}

JsonMap _object(Object? raw) {
  if (raw is! JsonMap) throw const FormatException('Invalid object response');
  return raw;
}

PostData _post(Object? raw) {
  final value = _object(raw);
  final author = _object(value['author']);
  final images = value['images'];
  if (value['id'] is! String ||
      value['dishName'] is! String ||
      author['id'] is! String ||
      images is! List<Object?> ||
      value['likeCount'] is! int) {
    throw const FormatException('Invalid post response');
  }
  for (final key in ['caption', 'address', 'priceRange', 'feeling']) {
    if (value[key] != null && value[key] is! String) {
      throw const FormatException('Invalid text');
    }
  }
  for (final key in ['displayName', 'avatarUrl']) {
    if (author[key] != null && author[key] is! String) {
      throw const FormatException('Invalid author');
    }
  }
  for (final rawImage in images) {
    final image = _object(rawImage);
    if (image['id'] is! String ||
        image['url'] is! String ||
        image['position'] is! int) {
      throw const FormatException('Invalid image response');
    }
  }
  final restaurant = value['restaurant'];
  if (restaurant != null && _object(restaurant)['name'] is! String) {
    throw const FormatException('Invalid restaurant');
  }
  final recipe = value['recipe'];
  if (recipe != null) {
    final data = _object(recipe);
    for (final key in ['ingredients', 'instructions']) {
      final items = data[key];
      if (items != null &&
          (items is! List<Object?> || items.any((item) => item is! String))) {
        throw const FormatException('Invalid recipe');
      }
    }
  }
  return PostData(value);
}

ContentPage _page(Object? raw) {
  final value = _object(raw);
  final info = _object(value['pageInfo']);
  final edges = value['edges'];
  if (edges is! List<Object?> ||
      info['hasNextPage'] is! bool ||
      (info['endCursor'] != null && info['endCursor'] is! String)) {
    throw const FormatException('Invalid page response');
  }
  return ContentPage(
    edges.map((edge) => _post(_object(edge)['node'])).toList(),
    info['endCursor'] as String?,
    info['hasNextPage']! as bool,
  );
}

abstract interface class ContentGateway {
  Future<ContentPage> feed({String? after, String mode = 'LATEST'});
  Future<PostData> post(String id);
  Future<PostData> create(JsonMap input);
  Future<PostData> update(String id, JsonMap input);
  Future<void> delete(String id);
  Future<ContentPage> myPosts({String? after});
  Future<JsonMap> upload(Uint8List bytes, String name);
  Uri imageUri(String path);
}

const String postSelection = '''id dishName caption address priceRange feeling
 latitude longitude recipe{ingredients instructions}
 author{id displayName avatarUrl} images{id url position}
 restaurant{id name address} likeCount isLikedByViewer isSavedByViewer createdAt updatedAt''';

final class GraphQLContentRepository implements ContentGateway {
  GraphQLContentRepository({
    required this.transport,
    required this.client,
    required this.session,
    required this.baseUri,
  });
  final GraphQLTransport transport;
  final http.Client client;
  final SessionStore session;
  final Uri baseUri;

  AppFailure _mapFailure(TransportResponse response, {bool mutation = false}) {
    final base = AppFailure.fromTransport(response, mutation: mutation);
    final FailureKind? overrideKind = switch (base.apiCode) {
      'PAYLOAD_TOO_LARGE' || 'UNSUPPORTED_MEDIA_TYPE' => FailureKind.validation,
      _
          when base.apiCode != 'INTERNAL_ERROR' &&
              base.kind == FailureKind.internalError =>
        switch (response.status) {
          413 || 415 => FailureKind.validation,
          final int status when !mutation && status >= 500 =>
            FailureKind.serviceUnavailable,
          _ => null,
        },
      _ => null,
    };
    if (overrideKind == null || overrideKind == base.kind) return base;
    return AppFailure(
      overrideKind,
      apiCode: base.apiCode,
      requestId: base.requestId,
      retryAfterSeconds: base.retryAfterSeconds,
      fieldErrors: base.fieldErrors,
    );
  }

  Future<JsonMap> _response(
    Future<TransportResponse> pending, {
    bool mutation = false,
  }) async {
    final response = await pending;
    if (!response.isSuccess) {
      throw ContentFailure(_mapFailure(response, mutation: mutation));
    }
    return response.data!;
  }

  @override
  Future<ContentPage> feed({String? after, String mode = 'LATEST'}) async {
    final data = await _response(
      transport.query(
        'query(\$mode:FeedMode!,\$page:PageInput){feed(mode:\$mode,page:\$page){edges{node{$postSelection}}pageInfo{endCursor hasNextPage}}}',
        variables: {
          'mode': mode,
          'page': {'first': 10, 'after': ?after},
        },
      ),
    );
    return _page(data['feed']);
  }

  @override
  Future<PostData> post(String id) async {
    final data = await _response(
      transport.query(
        'query(\$id:ID!){post(id:\$id){$postSelection}}',
        variables: {'id': id},
      ),
    );
    final rawPost = data['post'];
    if (rawPost == null) {
      throw ContentFailure(AppFailure(FailureKind.notFound));
    }
    return _post(rawPost);
  }

  @override
  Future<PostData> create(JsonMap input) async {
    final data = await _response(
      transport.mutate(
        'mutation(\$input:CreatePostInput!){createPost(input:\$input){$postSelection}}',
        variables: {'input': input},
      ),
      mutation: true,
    );
    return _post(data['createPost']);
  }

  @override
  Future<PostData> update(String id, JsonMap input) async {
    final data = await _response(
      transport.mutate(
        'mutation(\$id:ID!,\$input:UpdatePostInput!){updatePost(id:\$id,input:\$input){$postSelection}}',
        variables: {'id': id, 'input': input},
      ),
      mutation: true,
    );
    return _post(data['updatePost']);
  }

  @override
  Future<void> delete(String id) async {
    final data = await _response(
      transport.mutate(
        'mutation(\$id:ID!){deletePost(id:\$id){success}}',
        variables: {'id': id},
      ),
      mutation: true,
    );
    if (_object(data['deletePost'])['success'] != true) {
      throw const FormatException('Unconfirmed deletion');
    }
  }

  @override
  Future<ContentPage> myPosts({String? after}) async {
    final data = await _response(
      transport.query(
        'query(\$page:PageInput){myPosts(page:\$page){edges{node{$postSelection}}pageInfo{endCursor hasNextPage}}}',
        auth: AuthMode.required,
        variables: {
          'page': {'first': 10, 'after': ?after},
        },
      ),
    );
    return _page(data['myPosts']);
  }

  @override
  Future<JsonMap> upload(Uint8List bytes, String name) =>
      _upload(bytes, name, 'POST');

  Future<JsonMap> uploadAvatar(Uint8List bytes, String name) =>
      _upload(bytes, name, 'AVATAR');

  Future<Uint8List?> readAvatar(Uri uri) async {
    if (uri.origin != baseUri.origin || !uri.path.startsWith('/media/')) {
      return null;
    }
    try {
      final token = await session.readToken();
      if (token == null || token.isEmpty) return null;
      final response = await client
          .get(uri, headers: {'Authorization': 'Bearer $token'})
          .timeout(const Duration(seconds: 15));
      return response.statusCode == 200 ? response.bodyBytes : null;
    } on Exception {
      return null;
    }
  }

  Future<JsonMap> _upload(Uint8List bytes, String name, String purpose) async {
    if (bytes.length > 10 * 1024 * 1024) {
      throw ContentFailure(
        AppFailure(FailureKind.validation, apiCode: 'PAYLOAD_TOO_LARGE'),
      );
    }
    final token = await session.readToken();
    if (token == null || token.isEmpty) {
      throw ContentFailure(AppFailure(FailureKind.unauthenticated));
    }
    final request =
        http.MultipartRequest('POST', baseUri.resolve('/media/uploads'))
          ..headers['Authorization'] = 'Bearer $token'
          ..fields['purpose'] = purpose
          ..files.add(
            http.MultipartFile.fromBytes('file', bytes, filename: name),
          );
    try {
      final response = await http.Response.fromStream(
        await client.send(request).timeout(const Duration(seconds: 30)),
      ).timeout(const Duration(seconds: 30));
      JsonMap? data;
      final bodyText = utf8
          .decode(response.bodyBytes, allowMalformed: true)
          .trim();
      if (bodyText.isNotEmpty) {
        try {
          final decoded = jsonDecode(bodyText);
          if (decoded is JsonMap) data = decoded;
        } on FormatException {
          // Non-JSON responses (e.g. proxy 413/415/502/401) still map by status.
        }
      }
      if (response.statusCode == 201) {
        if (data == null || data['uploadId'] is! String) {
          throw const FormatException('Invalid upload response');
        }
        return data;
      }
      final error = data?['error'];
      throw ContentFailure(
        _mapFailure(
          TransportResponse(
            status: response.statusCode,
            errors: [
              if (error is JsonMap) {'extensions': error},
            ],
            requestId: response.headers['x-request-id'],
          ),
        ),
      );
    } on TimeoutException {
      throw ContentFailure(AppFailure(FailureKind.serviceUnavailable));
    } on http.ClientException {
      throw ContentFailure(AppFailure(FailureKind.serviceUnavailable));
    }
  }

  @override
  Uri imageUri(String path) => baseUri.resolve(path);
}
