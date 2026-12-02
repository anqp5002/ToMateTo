import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart';
import '../../core/result/result.dart';
import 'assistant_repository.dart';

final class AssistantController extends ChangeNotifier {
  AssistantController(this.repository);
  final AssistantRepository? repository;
  List<AssistantSession> sessions = [];
  List<AssistantMessage> messages = [];
  String? sessionId;
  String? sessionsCursor;
  String? historyCursor;
  bool sessionsMore = false;
  bool historyMore = false;
  bool loading = false;
  bool sending = false;
  bool outcomeUnknown = false;
  bool historyChecked = false;
  bool _disposed = false;
  int _generation = 0;
  AppFailure? failure;
  String? pendingQuestion;

  Future<void> loadSessions({bool more = false}) async {
    if (loading || repository == null) {
      if (repository == null) {
        failure = AppFailure(FailureKind.serviceUnavailable);
        _notify();
      }
      return;
    }
    loading = true;
    failure = null;
    _notify();
    final result = await repository!.sessions(more ? sessionsCursor : null);
    if (_disposed) return;
    loading = false;
    switch (result) {
      case Success<Page<AssistantSession>>(:final value):
        sessions = [if (more) ...sessions, ...value.items];
        sessionsMore = value.hasMore;
        sessionsCursor = value.nextCursor;
      case Failure<Page<AssistantSession>>(:final failure):
        this.failure = failure;
    }
    _notify();
  }

  Future<void> openSession(String id, {bool more = false}) async {
    if (repository == null || sending || (loading && more)) return;
    if (outcomeUnknown && id != sessionId && sessionId != null) return;
    final generation = more ? _generation : ++_generation;
    if (!more) {
      loading = false;
      sessionId = id;
      messages = [];
      historyCursor = null;
      historyMore = false;
    }
    loading = true;
    failure = null;
    _notify();
    final result = await repository!.history(id, more ? historyCursor : null);
    if (_disposed || generation != _generation) return;
    loading = false;
    switch (result) {
      case Success<Page<AssistantMessage>>(:final value):
        messages = [if (more) ...messages, ...value.items];
        historyCursor = value.nextCursor;
        historyMore = value.hasMore;
        if (outcomeUnknown && !more) historyChecked = true;
      case Failure<Page<AssistantMessage>>(:final failure):
        this.failure = failure;
    }
    _notify();
  }

  void newSession() {
    if (sending || outcomeUnknown) return;
    ++_generation;
    sessionId = null;
    messages = [];
    historyMore = false;
    historyCursor = null;
    loading = false;
    failure = null;
    pendingQuestion = null;
    _notify();
  }

  Future<void> ask(String raw) async {
    final question = raw.trim();
    if (repository == null || question.isEmpty || sending || outcomeUnknown) {
      return;
    }
    sending = true;
    pendingQuestion = question;
    failure = null;
    _notify();
    final result = await repository!.ask(question, sessionId);
    if (_disposed) return;
    sending = false;
    switch (result) {
      case Success<AssistantReply>(:final value):
        sessionId = value.sessionId;
        pendingQuestion = null;
        await openSession(value.sessionId);
      case Failure<AssistantReply>(:final failure):
        this.failure = failure;
        if (failure.kind == FailureKind.outcomeUnknown ||
            failure.kind == FailureKind.serviceUnavailable) {
          outcomeUnknown = true;
          historyChecked = false;
        }
    }
    _notify();
  }

  Future<void> retryMessage(AssistantMessage message) async {
    if (repository == null ||
        message.role != 'assistant' ||
        message.status != 'FAILED' ||
        sending ||
        outcomeUnknown) {
      return;
    }
    sending = true;
    failure = null;
    _notify();
    final result = await repository!.retry(message.id);
    if (_disposed) return;
    sending = false;
    switch (result) {
      case Success<AssistantReply>(:final value):
        await openSession(value.sessionId);
      case Failure<AssistantReply>(:final failure):
        this.failure = failure;
        if (failure.kind == FailureKind.outcomeUnknown ||
            failure.kind == FailureKind.serviceUnavailable) {
          outcomeUnknown = true;
          historyChecked = false;
        }
    }
    _notify();
  }

  Future<void> checkHistory() async {
    if (sessionId == null) {
      await loadSessions();
    } else {
      await openSession(sessionId!);
    }
  }

  // The user explicitly confirms after inspecting the displayed server history.
  void acknowledgeHistory() {
    if (!historyChecked) return;
    outcomeUnknown = false;
    historyChecked = false;
    pendingQuestion = null;
    failure = null;
    _notify();
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
