import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart';
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import 'post_action.dart';
import 'social_models.dart';

/// Repository GraphQL cho tương tác thích/lưu và bộ sưu tập (SPEC S9 mục 3).
final class SocialRepository {
  SocialRepository(this._transport);

  Future<Result<CollectionSummary?>> findCollection(String id) async {
    var request = PageRequest.first(50);
    final cursors = <String>{};
    while (true) {
      final result = await myCollections(page: request);
      if (result case Failure<Page<CollectionSummary>>(:final failure)) {
        return Result.failed(failure);
      }
      final page = (result as Success<Page<CollectionSummary>>).value;
      for (final item in page.items) {
        if (item.id == id) return Result.success(item);
      }
      final next = page.nextCursor;
      if (!page.hasMore || next == null || !cursors.add(next)) {
        return const Result.success(null);
      }
      request = PageRequest.next(next, 50);
    }
  }

  // AppHome shares this repository across the feed and pushed routes.
  final reconciliation = OutcomeReconciler();
  final likes = <String, PostAction<LikeState>>{};
  final saves = <String, PostAction<SaveState>>{};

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

  Future<Result<LikeState>> readLike(String postId) async {
    final response = await _transport.query(
      r'''query ReadPostLike($id: ID!) {
        post(id: $id) { id isLikedByViewer likeCount }
      }''',
      variables: {'id': postId},
      auth: AuthMode.required,
    );
    // Missing data or a transport failure is not evidence of a hidden post.
    if (response.isSuccess &&
        response.data?.containsKey('post') == true &&
        response.data?['post'] == null) {
      return Result.failed(AppFailure(FailureKind.notAvailable));
    }
    return _decodeObject(
      response,
      field: 'post',
      mutation: false,
      decode: (json) {
        if (json['id'] != postId ||
            json['isLikedByViewer'] is! bool ||
            json['likeCount'] is! int ||
            (json['likeCount'] as int) < 0) {
          throw const FormatException();
        }
        return LikeState(
          postId: postId,
          liked: json['isLikedByViewer'] as bool,
          likeCount: json['likeCount'] as int,
        );
      },
    );
  }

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
      decode: (json) {
        final state = LikeState.fromJson(json);
        if (state.postId != postId || state.likeCount < 0) {
          throw const FormatException('Unexpected like result');
        }
        return state;
      },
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
      decode: (json) {
        final result = SaveState.fromJson(json);
        if (result.saved ||
            (collectionId != null &&
                result.collectionId != null &&
                result.collectionId != collectionId)) {
          throw const FormatException('Unexpected removal result');
        }
        return result;
      },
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
    if (!response.data!.containsKey('savedCollection')) {
      return Result.failed(AppFailure(FailureKind.internalError));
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
    return success == true
        ? const Result<bool>.success(true)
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
