import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/result/result.dart';
import 'taste_models.dart';
import 'taste_session_controller.dart';

/// D2 client-side event batcher with impression deduplication and retry on transient failure.
final class TasteEventTracker {
  TasteEventTracker({
    required this.session,
    DateTime Function()? clock,
    this.dwellDuration = const Duration(seconds: 1),
  }) : _clock = clock ?? DateTime.now;

  final TasteSessionController session;
  final DateTime Function() _clock;
  final Duration dwellDuration;

  final List<TasteEventDraft> _queue = <TasteEventDraft>[];
  final Set<String> _sentImpressions = <String>{};
  String? _trackedUserId;
  String? _trackedSessionId;
  int _trackedGeneration = -1;
  bool _flushing = false;

  int get queuedCount {
    _syncGeneration();
    return _queue.length;
  }

  void reset() {
    _queue.clear();
    _sentImpressions.clear();
    _trackedUserId = session.userId;
    _trackedSessionId = session.sessionId;
    _trackedGeneration = session.generation;
  }

  void _syncGeneration() {
    final accountOrSessionChanged =
        _trackedUserId != session.userId ||
        _trackedSessionId != session.sessionId;
    if (accountOrSessionChanged) {
      // Always drop queued events and dedup state on logout, login, account switch, or session reset.
      _queue.clear();
      _sentImpressions.clear();
      _trackedUserId = session.userId;
      _trackedSessionId = session.sessionId;
      _trackedGeneration = session.generation;
      return;
    }
    if (_trackedGeneration != session.generation) {
      if (!session.isLoggedIn) {
        _queue.clear();
        _sentImpressions.clear();
      }
      _trackedGeneration = session.generation;
    }
  }

  Future<Result<List<TasteReceipt>>> sendImmediate(
    TasteEventDraft event,
  ) async {
    _syncGeneration();
    if (!session.isLoggedIn) {
      return const Result.success(<TasteReceipt>[]);
    }
    final owner = session.userId;
    final sid = session.sessionId;
    final result = await session.gateway.recordEvents(<TasteEventDraft>[event]);
    if (session.userId != owner || session.sessionId != sid) {
      _syncGeneration();
      return result;
    }
    if (result is Failure<List<TasteReceipt>>) {
      // Keep event queued for retry with the exact same eventId while session is alive.
      if (!_queue.any((e) => e.eventId == event.eventId)) {
        _queue.add(event);
      }
    }
    return result;
  }

  void recordImpression({required String token, required String postId}) {
    _syncGeneration();
    if (!session.isLoggedIn || !session.appActive) return;
    final dedupKey = '${session.sessionId}|$postId|$token';
    if (!_sentImpressions.add(dedupKey)) return;
    _queue.add(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('imp'),
        token: token,
        action: TasteAction.impression,
        observedAt: _clock().toUtc(),
      ),
    );
    unawaited(flush());
  }

  Future<void> flush() async {
    _syncGeneration();
    if (_flushing || _queue.isEmpty || !session.isLoggedIn) return;
    _flushing = true;
    final batch = _queue.take(30).toList(growable: false);
    final owner = session.userId;
    final sid = session.sessionId;
    try {
      final result = await session.gateway.recordEvents(batch);
      if (session.userId != owner || session.sessionId != sid) {
        _syncGeneration();
        return;
      }
      if (result is Success<List<TasteReceipt>>) {
        final doneIds = batch.map((e) => e.eventId).toSet();
        _queue.removeWhere((e) => doneIds.contains(e.eventId));
      }
    } finally {
      _flushing = false;
    }
  }
}

/// Counts a real impression ONLY after the card remains >=50% inside the viewport for >=1s
/// while the app is active (`resumed`) and the enclosing route is on top (unobscured).
final class TasteImpressionGate extends StatefulWidget {
  const TasteImpressionGate({
    super.key,
    required this.tracker,
    required this.token,
    required this.postId,
    required this.child,
  });

  final TasteEventTracker tracker;
  final String token;
  final String postId;
  final Widget child;

  @override
  State<TasteImpressionGate> createState() => _TasteImpressionGateState();
}

final class _TasteImpressionGateState extends State<TasteImpressionGate> {
  Timer? _dwellTimer;
  ScrollPosition? _scrollPosition;
  bool _reported = false;

  @override
  void initState() {
    super.initState();
    widget.tracker.session.addListener(_evaluate);
    WidgetsBinding.instance.addPostFrameCallback((_) => _evaluate());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final nextPosition = Scrollable.maybeOf(context)?.position;
    if (_scrollPosition != nextPosition) {
      _scrollPosition?.removeListener(_evaluate);
      _scrollPosition = nextPosition;
      _scrollPosition?.addListener(_evaluate);
    }
    WidgetsBinding.instance.addPostFrameCallback((_) => _evaluate());
  }

  @override
  void didUpdateWidget(TasteImpressionGate oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.tracker != widget.tracker) {
      oldWidget.tracker.session.removeListener(_evaluate);
      widget.tracker.session.addListener(_evaluate);
    }
    if (oldWidget.token != widget.token || oldWidget.postId != widget.postId) {
      _cancelTimer();
      _reported = false;
      WidgetsBinding.instance.addPostFrameCallback((_) => _evaluate());
    }
  }

  @override
  void dispose() {
    _scrollPosition?.removeListener(_evaluate);
    _scrollPosition = null;
    widget.tracker.session.removeListener(_evaluate);
    _cancelTimer();
    super.dispose();
  }

  void _cancelTimer() {
    _dwellTimer?.cancel();
    _dwellTimer = null;
  }

  bool _isEligible() {
    if (!mounted || _reported) return false;
    if (!widget.tracker.session.isLoggedIn ||
        !widget.tracker.session.appActive) {
      return false;
    }
    final route = ModalRoute.of(context);
    if (route != null && !route.isCurrent) return false;
    final renderObject = context.findRenderObject();
    if (renderObject is! RenderBox || !renderObject.hasSize) return false;
    final size = renderObject.size;
    if (size.height <= 0 || size.width <= 0) return false;
    final topLeft = renderObject.localToGlobal(Offset.zero);
    final cardRect = Rect.fromLTWH(
      topLeft.dx,
      topLeft.dy,
      size.width,
      size.height,
    );
    final screen = MediaQuery.sizeOf(context);
    Rect viewport = Rect.fromLTWH(0, 0, screen.width, screen.height);
    final scrollableRender = Scrollable.maybeOf(context)?.context
        .findRenderObject();
    if (scrollableRender is RenderBox && scrollableRender.hasSize) {
      final sTopLeft = scrollableRender.localToGlobal(Offset.zero);
      final sRect = Rect.fromLTWH(
        sTopLeft.dx,
        sTopLeft.dy,
        scrollableRender.size.width,
        scrollableRender.size.height,
      );
      viewport = viewport.intersect(sRect);
    }
    final visible = cardRect.intersect(viewport);
    if (visible.width <= 0 || visible.height <= 0) return false;
    final visibleRatio =
        (visible.width * visible.height) / (size.width * size.height);
    return visibleRatio >= 0.5;
  }

  void _evaluate() {
    if (!_isEligible()) {
      _cancelTimer();
      return;
    }
    if (_dwellTimer != null) return;
    _dwellTimer = Timer(widget.tracker.dwellDuration, () {
      _dwellTimer = null;
      if (_isEligible()) {
        _reported = true;
        widget.tracker.recordImpression(
          token: widget.token,
          postId: widget.postId,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
