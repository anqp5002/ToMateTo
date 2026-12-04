import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart';
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import 'social_models.dart';

/// Repository GraphQL cho tương tác thích/lưu và bộ sưu tập (SPEC S9 mục 3).
final class SocialRepository {
  const SocialRepository(this._transport);

  final GraphQLTransport _transport;

  static const String _setLikeMutation = '''
mutation SetLike(\$postId: ID!, \$liked: Boolean!) {
  setLike(postId: \$postId, liked: \$liked) {
    postId
    liked
    likeCount
  }
}''';

  static const String _savePostMutation = '''
mutation SavePost(\$postId: ID!, \$collectionId: ID) {
  savePost(postId: \$postId, collectionId: \$collectionId) {
    saved
    collectionId
  }
}''';

  static const String _removeSavedPostMutation = '''
mutation RemoveSavedPost(\$postId: ID!, \$collectionId: ID) {
  removeSavedPost(postId: \$postId, collectionId: \$collectionId) {
    saved
    collectionId
  }
}''';

  static const String _myCollectionsQuery = '''
query MyCollections(\$page: PageInput) {
  myCollections(page: \$page) {
    edges {
      cursor
      node {
        id
        name
        isDefault
        itemCount
      }
    }
    pageInfo {
      endCursor
      hasNextPage
    }
  }
}''';

  static const String _collectionItemsQuery = '''
query CollectionItems(\$collectionId: ID!, \$page: PageInput) {
  collectionItems(collectionId: \$collectionId, page: \$page) {
    edges {
      cursor
      node {
        postId
        authorId
        authorDisplayName
        captionExcerpt
        firstImageUrl
        likeCount
        commentCount
        likedByMe
        savedByMe
        createdAt
      }
    }
    pageInfo {
      endCursor
      hasNextPage
    }
  }
}''';

  static const String _savedCollectionQuery = '''
query SavedCollection(\$postId: ID!) {
  savedCollection(postId: \$postId) {
    id
    name
    isDefault
    itemCount
  }
}''';

  static const String _createCollectionMutation = '''
mutation CreateCollection(\$input: CollectionInput!) {
  createCollection(input: \$input) {
    id
    name
    isDefault
    itemCount
  }
}''';

  static const String _renameCollectionMutation = '''
mutation RenameCollection(\$input: RenameCollectionInput!) {
  renameCollection(input: \$input) {
    id
    name
    isDefault
    itemCount
  }
}''';

  static const String _deleteCollectionMutation = '''
mutation DeleteCollection(\$collectionId: ID!) {
  deleteCollection(collectionId: \$collectionId) {
    success
  }
}''';

  Future<Result<LikeState>> setLike({
    required String postId,
    required bool liked,
  }) async {
    final TransportResponse response = await _transport.mutate(
      _setLikeMutation,
      variables: <String, Object?>{'postId': postId, 'liked': liked},
    );
    return _decodeObject(
      response,
      field: 'setLike',
      mutation: true,
      decode: LikeState.fromJson,
    );
  }

  Future<Result<SaveState>> savePost({
    required String postId,
    String? collectionId,
  }) async {
    final TransportResponse response = await _transport.mutate(
      _savePostMutation,
      variables: <String, Object?>{
        'postId': postId,
        'collectionId': ?collectionId,
      },
    );
    return _decodeObject(
      response,
      field: 'savePost',
      mutation: true,
      decode: SaveState.fromJson,
    );
  }

  Future<Result<SaveState>> removeSavedPost({
    required String postId,
    String? collectionId,
  }) async {
    final TransportResponse response = await _transport.mutate(
      _removeSavedPostMutation,
      variables: <String, Object?>{
        'postId': postId,
        'collectionId': ?collectionId,
      },
    );
    return _decodeObject(
      response,
      field: 'removeSavedPost',
      mutation: true,
      decode: SaveState.fromJson,
    );
  }

  Future<Result<Page<CollectionSummary>>> myCollections({
    PageRequest? page,
  }) async {
    final PageRequest resolved = page ?? PageRequest.first();
    final TransportResponse response = await _transport.query(
      _myCollectionsQuery,
      variables: <String, Object?>{'page': resolved.toVariables()},
      auth: AuthMode.required,
    );
    return _decodeConnection(
      response,
      field: 'myCollections',
      decodeNode: CollectionSummary.fromJson,
    );
  }

  Future<Result<Page<SocialPostSummary>>> collectionItems({
    required String collectionId,
    PageRequest? page,
  }) async {
    final PageRequest resolved = page ?? PageRequest.first();
    final TransportResponse response = await _transport.query(
      _collectionItemsQuery,
      variables: <String, Object?>{
        'collectionId': collectionId,
        'page': resolved.toVariables(),
      },
      auth: AuthMode.required,
    );
    return _decodeConnection(
      response,
      field: 'collectionItems',
      decodeNode: SocialPostSummary.fromJson,
    );
  }

  Future<Result<CollectionSummary?>> savedCollection({
    required String postId,
  }) async {
    final TransportResponse response = await _transport.query(
      _savedCollectionQuery,
      variables: <String, Object?>{'postId': postId},
      auth: AuthMode.required,
    );
    if (!response.isSuccess) {
      return Result<CollectionSummary?>.failed(
        AppFailure.fromTransport(response),
      );
    }
    final Object? raw = response.data?['savedCollection'];
    if (raw == null) {
      return const Result<CollectionSummary?>.success(null);
    }
    if (raw is! JsonMap) {
      return Result<CollectionSummary?>.failed(
        AppFailure(FailureKind.internalError, requestId: response.requestId),
      );
    }
    try {
      return Result<CollectionSummary?>.success(
        CollectionSummary.fromJson(raw),
      );
    } on FormatException {
      return Result<CollectionSummary?>.failed(
        AppFailure(FailureKind.internalError, requestId: response.requestId),
      );
    }
  }

  Future<Result<CollectionSummary>> createCollection({
    required String name,
  }) async {
    final TransportResponse response = await _transport.mutate(
      _createCollectionMutation,
      variables: <String, Object?>{
        'input': <String, Object?>{'name': name},
      },
    );
    return _decodeObject(
      response,
      field: 'createCollection',
      mutation: true,
      decode: CollectionSummary.fromJson,
    );
  }

  Future<Result<CollectionSummary>> renameCollection({
    required String collectionId,
    required String name,
  }) async {
    final TransportResponse response = await _transport.mutate(
      _renameCollectionMutation,
      variables: <String, Object?>{
        'input': <String, Object?>{'collectionId': collectionId, 'name': name},
      },
    );
    return _decodeObject(
      response,
      field: 'renameCollection',
      mutation: true,
      decode: CollectionSummary.fromJson,
    );
  }

  Future<Result<bool>> deleteCollection({required String collectionId}) async {
    final TransportResponse response = await _transport.mutate(
      _deleteCollectionMutation,
      variables: <String, Object?>{'collectionId': collectionId},
    );
    if (!response.isSuccess) {
      return Result<bool>.failed(
        AppFailure.fromTransport(response, mutation: true),
      );
    }
    final Object? payload = response.data?['deleteCollection'];
    final Object? success = payload is JsonMap ? payload['success'] : null;
    return success is bool
        ? Result<bool>.success(success)
        : Result<bool>.failed(
            AppFailure(
              FailureKind.outcomeUnknown,
              requestId: response.requestId,
            ),
          );
  }

  Result<T> _decodeObject<T>(
    TransportResponse response, {
    required String field,
    required bool mutation,
    required T Function(JsonMap) decode,
  }) {
    if (!response.isSuccess) {
      return Result<T>.failed(
        AppFailure.fromTransport(response, mutation: mutation),
      );
    }
    final Object? raw = response.data?[field];
    if (raw is! JsonMap) {
      return Result<T>.failed(
        AppFailure(
          mutation ? FailureKind.outcomeUnknown : FailureKind.internalError,
          requestId: response.requestId,
        ),
      );
    }
    try {
      return Result<T>.success(decode(raw));
    } on FormatException {
      return Result<T>.failed(
        AppFailure(
          mutation ? FailureKind.outcomeUnknown : FailureKind.internalError,
          requestId: response.requestId,
        ),
      );
    }
  }

  Result<Page<T>> _decodeConnection<T>(
    TransportResponse response, {
    required String field,
    required T Function(JsonMap) decodeNode,
  }) {
    if (!response.isSuccess) {
      return Result<Page<T>>.failed(AppFailure.fromTransport(response));
    }
    final Object? raw = response.data?[field];
    if (raw is! JsonMap) {
      return Result<Page<T>>.failed(
        AppFailure(FailureKind.internalError, requestId: response.requestId),
      );
    }
    try {
      return Result<Page<T>>.success(Page<T>.fromConnection(raw, decodeNode));
    } on FormatException {
      return Result<Page<T>>.failed(
        AppFailure(FailureKind.internalError, requestId: response.requestId),
      );
    }
  }
}
