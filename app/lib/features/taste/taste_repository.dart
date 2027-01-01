import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import '../../repositories/content_repository.dart';
import 'taste_models.dart';

/// Abstract Taste API gateway so widget tests can inject deterministic fakes.
abstract interface class TasteGateway {
  Future<Result<TasteProfile>> myTasteProfile();

  Future<Result<TasteProfile>> putTasteProfile({
    required String requestId,
    required int expectedRevision,
    required List<TastePreference> preferences,
  });

  Future<Result<TastePage>> browse({
    required TasteSurface surface,
    required String sessionId,
    required List<TasteOverride> intent,
    String? query,
    double? latitude,
    double? longitude,
    int? radiusMeters,
    int first = 10,
    String? after,
  });

  Future<Result<TasteDetail>> detail({
    required String sessionId,
    required String postId,
    required List<TasteOverride> intent,
  });

  Future<Result<TasteAdjustment>> adjustRecipe({
    required String requestId,
    required String token,
    required String recipeVersion,
    required TasteAxis axis,
    int? servings,
  });

  Future<Result<bool>> discardDraft({
    required String draftId,
    required String requestId,
  });

  Future<Result<List<TasteReceipt>>> recordEvents(List<TasteEventDraft> events);
}

const String _myTasteQuery = r'''
query MyTaste {
  myTasteProfile {
    revision
    preferences { axis target weight }
  }
}
''';

const String _changeTasteMutation = r'''
mutation ChangeTaste($input: TasteProfileInput!) {
  putTasteProfile(input: $input) {
    revision
    preferences { axis target weight }
  }
}
''';

const String _browseTasteQuery = r'''
query BrowseTasteHydrated($input: TasteBrowseInput!) {
  tasteBrowse(input: $input) {
    requestId
    policyVersion
    strategy
    usedDefaultLocation
    hits {
      token
      calibratedAxes
      evidence
      matchScore
      reasons
      matchedAxes
      missingAxes
      post {
        id
        dishName
        caption
        address
        priceRange
        feeling
        latitude
        longitude
        recipe { ingredients instructions }
        author { id displayName avatarUrl }
        images { id url position }
        restaurant { id name address }
        likeCount
        isLikedByViewer
        isSavedByViewer
        createdAt
        updatedAt
      }
      place { id name latitude longitude distanceMeters }
    }
    pageInfo { endCursor hasNextPage }
  }
}
''';

const String _detailTasteQuery = r'''
query DetailTaste($input: TasteDetailInput!) {
  tasteDetail(input: $input) {
    token
    recipeVersion
    canAdjust
    activeDraft {
      draftId
      recipeVersion
      axis
      stepIndex
      originalStep
      suggestion
    }
    hints { axis ingredientIndex stepIndex description }
  }
}
''';

const String _adjustRecipeMutation = r'''
mutation AdjustRecipe($input: TasteAdjustmentInput!) {
  adjustTasteRecipe(input: $input) {
    draftId
    recipeVersion
    axis
    stepIndex
    originalStep
    suggestion
  }
}
''';

const String _discardDraftMutation = r'''
mutation DiscardDraft($draftId: ID!, $requestId: ID!) {
  discardTasteDraft(draftId: $draftId, requestId: $requestId)
}
''';

const String _tasteEventsMutation = r'''
mutation TasteEvents($events: [TasteEventInput!]!) {
  recordTasteEvents(events: $events) { eventId accepted }
}
''';

/// GraphQL repository for all Taste operations through the existing `GraphQLTransport`.
final class TasteRepository implements TasteGateway {
  TasteRepository(this._transport, {GraphQLTransport? adjustTransport})
    : _adjustTransport = adjustTransport ?? _transport;

  final GraphQLTransport _transport;
  final GraphQLTransport _adjustTransport;

  @override
  Future<Result<TasteProfile>> myTasteProfile() async {
    final res = await _transport.query(_myTasteQuery, auth: AuthMode.required);
    return _decode(res, (data) => _parseProfile(data['myTasteProfile']));
  }

  @override
  Future<Result<TasteProfile>> putTasteProfile({
    required String requestId,
    required int expectedRevision,
    required List<TastePreference> preferences,
  }) async {
    final res = await _transport.mutate(
      _changeTasteMutation,
      variables: <String, Object?>{
        'input': <String, Object?>{
          'requestId': requestId,
          'expectedRevision': expectedRevision,
          'preferences': <JsonMap>[for (final p in preferences) p.toJson()],
        },
      },
      auth: AuthMode.required,
    );
    return _decode(
      res,
      (data) => _parseProfile(data['putTasteProfile']),
      mutation: true,
    );
  }

  @override
  Future<Result<TastePage>> browse({
    required TasteSurface surface,
    required String sessionId,
    required List<TasteOverride> intent,
    String? query,
    double? latitude,
    double? longitude,
    int? radiusMeters,
    int first = 10,
    String? after,
  }) async {
    final Map<String, Object?> input = <String, Object?>{
      'surface': surface.wire,
      'sessionId': sessionId,
      'intent': <JsonMap>[for (final o in intent) o.toJson()],
      'query': ?query,
      if (latitude != null && longitude != null)
        'location': <String, Object?>{
          'latitude': latitude,
          'longitude': longitude,
        },
      'radiusMeters': ?radiusMeters,
      'page': <String, Object?>{
        'first': first,
        if (after != null && after.isNotEmpty) 'after': after,
      },
    };
    final res = await _transport.query(
      _browseTasteQuery,
      variables: <String, Object?>{'input': input},
      auth: AuthMode.optional,
    );
    return _decode(res, (data) => _parsePage(data['tasteBrowse']));
  }

  @override
  Future<Result<TasteDetail>> detail({
    required String sessionId,
    required String postId,
    required List<TasteOverride> intent,
  }) async {
    final res = await _transport.query(
      _detailTasteQuery,
      variables: <String, Object?>{
        'input': <String, Object?>{
          'sessionId': sessionId,
          'postId': postId,
          'intent': <JsonMap>[for (final o in intent) o.toJson()],
        },
      },
      auth: AuthMode.required,
    );
    return _decode(res, (data) => _parseDetail(data['tasteDetail']));
  }

  @override
  Future<Result<TasteAdjustment>> adjustRecipe({
    required String requestId,
    required String token,
    required String recipeVersion,
    required TasteAxis axis,
    int? servings,
  }) async {
    final res = await _adjustTransport.mutate(
      _adjustRecipeMutation,
      variables: <String, Object?>{
        'input': <String, Object?>{
          'requestId': requestId,
          'token': token,
          'recipeVersion': recipeVersion,
          'axis': axis.wire,
          'servings': ?servings,
        },
      },
      auth: AuthMode.required,
    );
    return _decode(
      res,
      (data) => _parseAdjustment(data['adjustTasteRecipe']),
      mutation: true,
    );
  }

  @override
  Future<Result<bool>> discardDraft({
    required String draftId,
    required String requestId,
  }) async {
    final res = await _transport.mutate(
      _discardDraftMutation,
      variables: <String, Object?>{'draftId': draftId, 'requestId': requestId},
      auth: AuthMode.required,
    );
    return _decode(
      res,
      (data) => data['discardTasteDraft'] == true,
      mutation: true,
    );
  }

  @override
  Future<Result<List<TasteReceipt>>> recordEvents(
    List<TasteEventDraft> events,
  ) async {
    if (events.isEmpty) {
      return const Result.success(<TasteReceipt>[]);
    }
    final res = await _transport.mutate(
      _tasteEventsMutation,
      variables: <String, Object?>{
        'events': <JsonMap>[for (final ev in events) ev.toJson()],
      },
      auth: AuthMode.required,
    );
    return _decode(res, (data) {
      final raw = data['recordTasteEvents'];
      if (raw is! List<Object?>) {
        throw const FormatException('Invalid TasteEvents response');
      }
      return <TasteReceipt>[
        for (final item in raw)
          if (item is JsonMap && item['eventId'] is String)
            TasteReceipt(
              eventId: item['eventId']! as String,
              accepted: item['accepted'] == true,
            ),
      ];
    }, mutation: true);
  }

  Result<T> _decode<T>(
    TransportResponse response,
    T Function(JsonMap data) parser, {
    bool mutation = false,
  }) {
    if (!response.isSuccess) {
      return Result<T>.failed(
        AppFailure.fromTransport(response, mutation: mutation),
      );
    }
    final data = response.data;
    if (data == null) {
      return Result<T>.failed(AppFailure(FailureKind.internalError));
    }
    try {
      return Result<T>.success(parser(data));
    } on FormatException {
      return Result<T>.failed(AppFailure(FailureKind.internalError));
    }
  }

  static TasteProfile _parseProfile(Object? raw) {
    if (raw is! JsonMap) throw const FormatException('Invalid TasteProfile');
    final rev = raw['revision'];
    final prefsRaw = raw['preferences'];
    if (rev is! int || prefsRaw is! List<Object?>) {
      throw const FormatException('Invalid TasteProfile fields');
    }
    final prefs = <TastePreference>[];
    for (final item in prefsRaw) {
      if (item is! JsonMap) continue;
      final axis = TasteAxis.tryParse(item['axis']);
      final target = item['target'];
      final weight = item['weight'];
      if (axis != null && target is int && weight is int) {
        prefs.add(TastePreference(axis: axis, target: target, weight: weight));
      }
    }
    return TasteProfile(revision: rev, preferences: prefs);
  }

  static TastePage _parsePage(Object? raw) {
    if (raw is! JsonMap) throw const FormatException('Invalid TastePage');
    final requestId = raw['requestId'];
    final policyVersion = raw['policyVersion'];
    final hitsRaw = raw['hits'];
    final pageInfo = raw['pageInfo'];
    if (requestId is! String ||
        policyVersion is! String ||
        hitsRaw is! List<Object?> ||
        pageInfo is! JsonMap) {
      throw const FormatException('Invalid TastePage fields');
    }
    final hits = <TasteHit>[];
    for (final item in hitsRaw) {
      if (item is! JsonMap) continue;
      final token = item['token'];
      final postRaw = item['post'];
      // Per INTEGRATION.md §1: drop the entire hit if federated post is null or incomplete.
      if (token is! String || postRaw is! JsonMap) continue;
      if (postRaw['id'] is! String ||
          postRaw['dishName'] is! String ||
          postRaw['author'] is! JsonMap ||
          postRaw['images'] is! List<Object?>) {
        continue;
      }
      final placeRaw = item['place'];
      TastePlaceHit? place;
      if (placeRaw is JsonMap &&
          placeRaw['id'] is String &&
          placeRaw['name'] is String &&
          placeRaw['distanceMeters'] is int) {
        place = TastePlaceHit(
          id: placeRaw['id']! as String,
          name: placeRaw['name']! as String,
          distanceMeters: placeRaw['distanceMeters']! as int,
          latitude: (placeRaw['latitude'] as num?)?.toDouble(),
          longitude: (placeRaw['longitude'] as num?)?.toDouble(),
        );
      }
      hits.add(
        TasteHit(
          token: token,
          post: PostData(postRaw),
          place: place,
          evidence: TasteEvidence.parse(item['evidence']),
          matchScore: (item['matchScore'] as num?)?.toDouble(),
          reasons: _parseReasons(item['reasons']),
          matchedAxes: _parseAxes(item['matchedAxes']),
          missingAxes: _parseAxes(item['missingAxes']),
          calibratedAxes: _parseAxes(item['calibratedAxes']),
        ),
      );
    }
    return TastePage(
      requestId: requestId,
      strategy: TasteStrategy.parse(raw['strategy']),
      policyVersion: policyVersion,
      usedDefaultLocation: raw['usedDefaultLocation'] == true,
      hits: hits,
      endCursor: pageInfo['endCursor'] as String?,
      hasNextPage: pageInfo['hasNextPage'] == true,
    );
  }

  static TasteDetail _parseDetail(Object? raw) {
    if (raw is! JsonMap) throw const FormatException('Invalid TasteDetail');
    final token = raw['token'];
    final hintsRaw = raw['hints'];
    if (token is! String || hintsRaw is! List<Object?>) {
      throw const FormatException('Invalid TasteDetail fields');
    }
    final hints = <TasteHint>[];
    for (final item in hintsRaw) {
      if (item is! JsonMap) continue;
      final axis = TasteAxis.tryParse(item['axis']);
      final ingIdx = item['ingredientIndex'];
      final stepIdx = item['stepIndex'];
      final desc = item['description'];
      if (axis != null && ingIdx is int && stepIdx is int && desc is String) {
        hints.add(
          TasteHint(
            axis: axis,
            ingredientIndex: ingIdx,
            stepIndex: stepIdx,
            description: desc,
          ),
        );
      }
    }
    final draftRaw = raw['activeDraft'];
    return TasteDetail(
      token: token,
      recipeVersion: raw['recipeVersion'] as String?,
      hints: hints,
      canAdjust: raw['canAdjust'] == true,
      activeDraft: draftRaw is JsonMap ? _parseAdjustment(draftRaw) : null,
    );
  }

  static TasteAdjustment _parseAdjustment(Object? raw) {
    if (raw is! JsonMap) throw const FormatException('Invalid TasteAdjustment');
    final draftId = raw['draftId'];
    final rv = raw['recipeVersion'];
    final axis = TasteAxis.tryParse(raw['axis']);
    final stepIdx = raw['stepIndex'];
    final orig = raw['originalStep'];
    final sug = raw['suggestion'];
    if (draftId is! String ||
        rv is! String ||
        axis == null ||
        stepIdx is! int ||
        orig is! String ||
        sug is! String) {
      throw const FormatException('Invalid TasteAdjustment fields');
    }
    return TasteAdjustment(
      draftId: draftId,
      recipeVersion: rv,
      axis: axis,
      stepIndex: stepIdx,
      originalStep: orig,
      suggestion: sug,
    );
  }

  static List<TasteAxis> _parseAxes(Object? raw) {
    if (raw is! List<Object?>) return const <TasteAxis>[];
    return <TasteAxis>[for (final item in raw) ?TasteAxis.tryParse(item)];
  }

  static List<TasteReason> _parseReasons(Object? raw) {
    if (raw is! List<Object?>) return const <TasteReason>[];
    return <TasteReason>[for (final item in raw) ?TasteReason.tryParse(item)];
  }
}
