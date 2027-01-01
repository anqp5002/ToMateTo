import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import 'taste_events.dart';
import 'taste_models.dart';
import 'taste_session_controller.dart';
import 'meal_ranking.dart';

/// D1 controller for the "Hợp khẩu vị" feed tab, fully decoupled from `FeedController` (LATEST/TRENDING).
final class TasteFeedController extends ChangeNotifier {
  TasteFeedController({required this.session, required this.tracker}) {
    session.addListener(_onSessionChanged);
  }

  final TasteSessionController session;
  final TasteEventTracker tracker;

  final List<TasteHit> _hits = <TasteHit>[];
  TasteStrategy _strategy = TasteStrategy.empty;
  String? _cursor;
  bool _hasNext = true;
  bool _busy = false;
  AppFailure? _failure;
  int _lastGeneration = -1;
  bool _disposed = false;
  int _requestToken = 0;
  ({String token, String reason})? _choice;
  String? _firstToken;
  String? get preferredToken =>
      session.trail.enabled ? _choice?.token ?? _firstToken : _firstToken;
  String? reasonFor(String token) =>
      session.trail.enabled && _choice?.token == token ? _choice?.reason : null;
  void _clearPick() {
    _choice = null;
    _firstToken = null;
  }

  List<TasteHit> get hits => List<TasteHit>.unmodifiable(_hits);
  TasteStrategy get strategy => _strategy;
  bool get busy => _busy;
  bool get hasNext => _hasNext;
  AppFailure? get failure => _failure;
  bool get failed => _failure != null;

  void _onSessionChanged() {
    // Immediately prune newly hidden posts from loaded pages without waiting for a reload.
    if (!session.trail.enabled && _choice != null) {
      _choice = null;
      notifyListeners();
    }
    final before = _hits.length;
    _hits.removeWhere((h) => session.isHidden(h.post.id));
    if (_hits.length != before) {
      _choice = null;
      _cursor = null; // Invalidate stale cursor when hidden set changes.
      notifyListeners();
    }
    if (_lastGeneration != session.generation) {
      _clearPick();
      _hits.clear();
      _strategy = TasteStrategy.empty;
      _lastGeneration = session.generation;
      refresh();
    }
  }

  Future<void> refresh() => loadMore(replace: true);

  Future<void> loadMore({bool replace = false, int autoFollowDepth = 0}) async {
    if (_disposed) return;
    if (_busy && !replace && autoFollowDepth == 0) return;
    if (!replace && !_hasNext) return;
    final token = ++_requestToken;
    final expectedGen = session.generation;
    _lastGeneration = expectedGen;
    _busy = true;
    _failure = null;
    if (replace) {
      _cursor = null;
      _hasNext = true;
    }
    notifyListeners();

    final result = await session.gateway.browse(
      surface: TasteSurface.feed,
      sessionId: session.sessionId,
      intent: session.intent,
      first: 10,
      after: replace ? null : _cursor,
    );
    if (_disposed ||
        token != _requestToken ||
        expectedGen != session.generation) {
      return;
    }

    _busy = false;
    var added = 0;
    switch (result) {
      case Success<TastePage>(:final value):
        _strategy = value.strategy;
        _cursor = value.endCursor;
        _hasNext = value.hasNextPage;
        final existing = replace
            ? <String>{}
            : _hits.map((h) => h.post.id).toSet();
        if (replace) {
          _clearPick();
          _hits.clear();
        }
        for (final hit in value.hits) {
          if (!session.isHidden(hit.post.id) && existing.add(hit.post.id)) {
            _hits.add(hit);
            added++;
          }
        }
        if (_firstToken == null && _hits.isNotEmpty) {
          final ranked = mealOptions(_hits, _strategy, session);
          if (ranked.isNotEmpty) {
            _firstToken = ranked.first.token;
            _choice = session.trail.take(ranked);
          }
        }
        _failure = null;
      case Failure<TastePage>(:final failure):
        _failure = failure;
        if (failure.kind == FailureKind.conflict ||
            failure.apiCode == 'CONFLICT') {
          _cursor = null;
        }
    }
    notifyListeners();

    // Per INTEGRATION.md §1: if every hit on this page was dropped (post==null/hidden),
    // automatically fetch the next page when available (bounded to prevent loops).
    if (result is Success<TastePage> &&
        added == 0 &&
        _hasNext &&
        _cursor != null &&
        autoFollowDepth < 2) {
      await loadMore(replace: false, autoFollowDepth: autoFollowDepth + 1);
    }
  }

  /// Hide a post immediately across all surfaces & send `NOT_INTERESTED`, returning an undo closure.
  Future<void> hideHit(TasteHit hit) async {
    session.markHidden(hit.post.id);
    _hits.removeWhere((item) => item.post.id == hit.post.id);
    notifyListeners();
    await tracker.sendImmediate(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('hide'),
        token: hit.token,
        action: TasteAction.notInterested,
        observedAt: DateTime.now().toUtc(),
      ),
    );
  }

  Future<void> undoHide(TasteHit hit) async {
    session.undoHidden(hit.post.id);
    await tracker.sendImmediate(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('undo'),
        token: hit.token,
        action: TasteAction.undoHide,
        observedAt: DateTime.now().toUtc(),
      ),
    );
    await refresh();
  }

  @override
  void dispose() {
    _disposed = true;
    _requestToken++;
    session.removeListener(_onSessionChanged);
    super.dispose();
  }
}
