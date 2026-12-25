import 'dart:async';
import 'dart:collection';
import 'dart:developer' as developer;

import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';

/// FIFO limit for like/save verification reads in one viewer's repository.
final class OutcomeReconciler {
  static const _limit = 3;
  static const queueTimeout = Duration(seconds: 8);
  final _waiting = Queue<Completer<void>>();
  int _active = 0;

  Future<T> run<T>(Future<T> Function() read) async {
    if (_active < _limit) {
      _active++;
    } else {
      final slot = Completer<void>();
      _waiting.add(slot);
      // A timed-out waiter must never consume a later handoff.
      await slot.future.timeout(
        queueTimeout,
        onTimeout: () {
          if (_waiting.remove(slot)) {
            throw TimeoutException('Verification queue timeout', queueTimeout);
          }
        },
      );
    }
    try {
      return await read();
    } finally {
      if (_waiting.isEmpty) {
        _active--;
      } else {
        _waiting.removeFirst().complete();
      }
    }
  }
}

/// One lock and optimistic value per post and repository (viewer).
base class PostAction<T> extends ChangeNotifier {
  PostAction(this.value);
  T value;
  bool _disposed = false;
  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  bool busy = false;
  bool stale = false;
  // Deferring releases the write lock but does not confirm the old display.
  bool _deferred = false;
  bool get unverified => stale || _deferred;
  AppFailure? failure;
  bool get observed => hasListeners;

  // A read can confirm the current state without proving which write applied.
  bool reconciled = false;

  Future<AppFailure?> write(
    T pending,
    Future<Result<T>> Function() send, {
    Future<Result<T>> Function()? readBack,
    bool Function(T)? needsRead,
  }) async {
    if (busy || _disposed || stale) return AppFailure(FailureKind.conflict);
    final before = value;
    busy = true;
    failure = null;
    reconciled = false;
    value = pending;
    try {
      var verify = false;
      try {
        notifyListeners();
        switch (await send()) {
          case Success<T>(:final value):
            this.value = value;
            verify = readBack != null && (needsRead?.call(value) ?? false);
            if (!verify) _deferred = false;
          case Failure<T>(:final failure):
            this.failure = failure;
        }
      } catch (error) {
        _diagnose('write', error);
        failure = AppFailure(FailureKind.outcomeUnknown);
      }

      if (failure != null || verify) value = before;
      if (failure?.kind == FailureKind.outcomeUnknown || verify) {
        stale = true;
        if (readBack != null && !_disposed) await _read(readBack);
        if (stale) failure ??= AppFailure(FailureKind.outcomeUnknown);
      }
      return failure;
    } finally {
      busy = false;
      if (!_disposed) notifyListeners();
    }
  }

  void _diagnose(String operation, Object error) {
    if (kDebugMode && error is Error) {
      // No payloads, exception messages, identifiers or stack paths.
      developer.log(
        'PostAction $operation: ${error.runtimeType}',
        name: 'social',
      );
    }
  }

  Future<void> _read(Future<Result<T>> Function() read) async {
    try {
      final result = await read();
      if (_disposed) return;
      switch (result) {
        case Success<T>(:final value):
          this.value = value;
          reconciled = true;
          _deferred = false;
          stale = false;
        case Failure<T>(:final failure):
          if (failure.kind == FailureKind.unauthenticated ||
              failure.kind == FailureKind.notFound ||
              failure.kind == FailureKind.notAvailable) {
            this.failure = failure;
            _deferred = false;
            stale = false;
          }
      }
    } catch (error) {
      _diagnose('read', error);
    }
  }

  // User explicitly keeps the previous display. Never send a write here.
  void dismissStale() {
    if (_disposed || busy || !stale) return;
    _deferred = true;
    stale = false;
    notifyListeners();
  }

  Future<AppFailure?> refresh(Future<Result<T>> Function() read) async {
    if (busy || _disposed || !stale) return AppFailure(FailureKind.conflict);
    busy = true;
    try {
      notifyListeners();
      await _read(read);
      if (reconciled) failure = null;
      return failure;
    } finally {
      busy = false;
      if (!_disposed) notifyListeners();
    }
  }
}

abstract class PostActionController<T> extends ChangeNotifier {
  PostActionController(this._entries, this.postId, T initial) {
    _action = _entries.putIfAbsent(postId, () => PostAction(initial));
    _action.addListener(notifyListeners);
  }

  final Map<String, PostAction<T>> _entries;
  final String postId;
  late final PostAction<T> _action;
  bool _disposed = false;

  T get value => _action.value;
  bool get stale => _action.stale;
  bool get unverified => _action.unverified;
  bool get reconciled => _action.reconciled;

  void dismissStale() {
    if (!_disposed) _action.dismissStale();
  }

  Future<Result<T>> readBack();

  Future<AppFailure?> refresh() async {
    if (_disposed) return AppFailure(FailureKind.conflict);
    try {
      return await _action.refresh(readBack);
    } finally {
      _release();
    }
  }

  bool get isSubmitting => _action.busy;
  AppFailure? get lastFailure => _action.failure;

  Future<AppFailure?> submit(
    T pending,
    Future<Result<T>> Function() send, {
    bool Function(T)? needsRead,
  }) async {
    if (_disposed) return AppFailure(FailureKind.conflict);
    try {
      return await _action.write(
        pending,
        send,
        readBack: readBack,
        needsRead: needsRead,
      );
    } finally {
      _release();
    }
  }

  void _release() {
    if (!_action.observed &&
        !_action.busy &&
        identical(_entries[postId], _action)) {
      _entries.remove(postId);
      _action.dispose();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _action.removeListener(notifyListeners);
    _release();
    super.dispose();
  }
}
