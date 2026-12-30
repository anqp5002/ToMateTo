import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

typedef ConversationPage = ({List<JsonMap> rows, String? next});

class AssistantRepository {
  const AssistantRepository(this.api, {this.writes});
  final GraphQLTransport api;
  final GraphQLTransport? writes;
  // Only covers the ask/retry mutation. Each history query has its own
  // deadline from api.timeout and never repeats the write.
  static const mutationDeadline = Duration(seconds: 30);

  Future<ConversationPage> page(String? session, {String? after}) async {
    final response = await api.query(
      session == null
          ? r'''query Conversations($page:PageInput){assistantSessions(page:$page){
          edges{node{id createdAt lastMessageAt}} pageInfo{hasNextPage endCursor}
        }}'''
          : r'''query Conversation($id:ID!,$page:PageInput){assistantHistory(sessionId:$id,page:$page){
          edges{node{id role status content draft{dishName}}} pageInfo{hasNextPage endCursor}
        }}''',
      variables: {
        'id': ?session,
        if (after != null) 'page': {'after': after},
      },
      auth: AuthMode.required,
    );
    final data = _payload(
      response,
      session == null ? 'assistantSessions' : 'assistantHistory',
    );
    final edges = data['edges'];
    if (edges is! List<Object?>) throw const FormatException();
    final nodes = <JsonMap>[];
    for (final edge in edges) {
      if (edge is! JsonMap || edge['node'] is! JsonMap) {
        throw const FormatException();
      }
      final row = edge['node']! as JsonMap;
      if (session == null) {
        if (row['id'] is! String) throw const FormatException();
        // Keep recoverable questions. Only hide sessions with no stored message.
        if (row case {'lastMessageAt': null}) continue;
      }
      nodes.add(row);
    }
    final info = data['pageInfo'];
    final more = info is JsonMap && info['hasNextPage'] == true;
    final cursor = more ? info['endCursor'] : null;
    if (more && (cursor is! String || cursor.isEmpty || cursor == after)) {
      throw const FormatException();
    }
    return (rows: nodes, next: cursor as String?);
  }

  Future<String> send(String? session, String question, String? replyId) async {
    final transport = writes ?? api;
    final response =
        await (replyId == null
                ? transport.mutate(
                    r'''mutation AskAssistant($input:AskAssistantInput!){
          askAssistant(input:$input){sessionId message{id status content}}
        }''',
                    variables: {
                      'input': {'message': question, 'sessionId': ?session},
                    },
                  )
                : transport.mutate(
                    r'''mutation RetryAssistant($id:ID!){
          retryAssistant(input:{messageId:$id}){sessionId message{id status content}}
        }''',
                    variables: {'id': replyId},
                  ))
            .timeout(mutationDeadline);
    if (response.issue == TransportIssue.timeout) {
      throw TimeoutException('Assistant response timed out');
    }
    if (response.issue == TransportIssue.network) {
      throw const _Disconnected();
    }
    final reply = _payload(
      response,
      replyId == null ? 'askAssistant' : 'retryAssistant',
      write: true,
    );
    final id = reply['sessionId'];
    if (id is! String || id.isEmpty || session != null && session != id) {
      throw const FormatException();
    }
    return id;
  }

  Future<JsonMap> draft(String id) async => _payload(
    await api.mutate(
      r'''mutation UseAssistantDraft($id: ID!){
      useAssistantDraft(messageId:$id){dishName caption restaurantName recipe{ingredients instructions}}
    }''',
      variables: {'id': id},
    ),
    'useAssistantDraft',
    write: true,
  );

  JsonMap _payload(
    TransportResponse response,
    String field, {
    bool write = false,
  }) {
    if (!response.isSuccess) {
      throw AppFailure.fromTransport(response, mutation: write);
    }
    final data = response.data?[field];
    if (data is! JsonMap) throw const FormatException();
    return data;
  }
}

class _Disconnected implements Exception {
  const _Disconnected();
}

String _message(Object error) {
  if (error is TimeoutException) {
    return 'Quá thời gian chờ. Hãy kiểm tra lịch sử trước khi gửi lại.';
  }
  if (error is _Disconnected) {
    return 'Kết nối bị gián đoạn. Hãy kiểm tra lịch sử trước khi gửi lại.';
  }
  if (error is AppFailure) {
    if (error.kind == FailureKind.unauthenticated) {
      return 'Phiên đã hết. Vui lòng đăng nhập lại.';
    }
    if (error.apiCode == 'INTEGRATION_UNAVAILABLE' &&
        error.fieldErrors['message'] == 'AI_UNAVAILABLE') {
      return 'Trợ lý AI đang tạm gián đoạn. Hãy kiểm tra lịch sử trước khi gửi lại.';
    }
    if (error.kind == FailureKind.rateLimited) {
      return 'Bạn gửi quá nhanh. Vui lòng thử lại sau.';
    }
    if (error.kind == FailureKind.validation) {
      return 'Kiểm tra lại độ dài và nội dung câu hỏi.';
    }
  }
  return 'Chưa nhận được trả lời. Hãy kiểm tra lịch sử trước khi gửi lại.';
}

class AssistantController extends ChangeNotifier {
  AssistantController(this.repository);
  final AssistantRepository repository;
  List<JsonMap> rows = [];
  String? session, next, error;
  bool loading = false, writing = false;
  bool _historyConfirmed = false;
  int _generation = 0;
  Map<String, JsonMap> _messages = {};
  // Default HTTP deadline 15s, AI deadline 25s, plus 1s for the write.
  static const _pendingDelay = Duration(seconds: 11);
  Timer? _pendingCheck;
  bool _disposed = false;

  void _cancelCheck() {
    _pendingCheck?.cancel();
    _pendingCheck = null;
  }

  bool get busy => loading || writing;

  Future<void> select(String? id) async {
    if (_disposed || writing) return;
    _messages.clear();
    _historyConfirmed = false;
    session = id;
    rows = [];
    next = null;
    await refresh();
  }

  Future<void> refresh({bool more = false}) async {
    if (_disposed || writing || more && (loading || next == null)) return;
    _cancelCheck();
    final ticket = ++_generation;
    error = null;
    loading = true;
    notifyListeners();
    await _read(ticket, more: more);
  }

  Future<void> _read(int ticket, {bool more = false}) async {
    try {
      final page = await repository.page(session, after: more ? next : null);
      if (ticket != _generation) return;
      final seen = <Object?>{
        if (more)
          for (final row in rows) row['id'],
      };
      rows = [
        if (more) ...rows,
        for (final row in page.rows)
          if (row['id'] == null || seen.add(row['id'])) row,
      ];
      _messages = {
        if (session != null)
          for (final row in rows)
            if (row['id'] case final String id when id.isNotEmpty) id: row,
      };
      next = page.next;
      _historyConfirmed = true;
    } catch (e) {
      if (ticket != _generation) return;
      _historyConfirmed = false;
      if (e is AppFailure && e.kind == FailureKind.unauthenticated) {
        rows = [];
        next = null;
        error = _message(e);
      } else {
        error ??= 'Không tải được lịch sử. Vui lòng thử lại.';
      }
    } finally {
      if (ticket == _generation) {
        loading = false;
        writing = false;
        notifyListeners();
      }
    }
  }

  bool canRefresh(JsonMap row) =>
      !_disposed &&
      session != null &&
      _historyConfirmed &&
      row['role'] == 'assistant' &&
      row['status'] == 'PENDING' &&
      _messages[row['id']]?['role'] == 'assistant' &&
      _messages[row['id']]?['status'] == 'PENDING';

  bool canRetry(JsonMap row) =>
      _historyConfirmed &&
      session != null &&
      row['role'] == 'assistant' &&
      row['status'] == 'FAILED' &&
      row['id'] is String &&
      (row['id'] as String).isNotEmpty &&
      _messages[row['id']]?['role'] == 'assistant' &&
      _messages[row['id']]?['status'] == 'FAILED';
  bool canDraft(JsonMap row) =>
      _historyConfirmed &&
      session != null &&
      row['role'] == 'assistant' &&
      row['id'] is String &&
      (row['status'] == 'OK' || row['status'] == 'FALLBACK') &&
      row['draft'] is JsonMap &&
      _messages[row['id']]?['role'] == 'assistant' &&
      _messages[row['id']]?['status'] == row['status'] &&
      _messages[row['id']]?['draft'] is JsonMap;

  Future<bool> send(String text, {JsonMap? retry}) async {
    final question = text.trim();
    if (_disposed ||
        busy ||
        (retry == null ? question.isEmpty : !canRetry(retry))) {
      return false;
    }
    _cancelCheck();
    final ticket = ++_generation;
    writing = true;
    error = null;
    notifyListeners();
    bool accepted = false;
    bool timedOut = false;
    try {
      final id = await repository.send(
        session,
        question,
        retry?['id'] as String?,
      );
      if (ticket != _generation) return false;
      if (session == null) {
        rows = [];
        next = null;
      }
      session = id;
      accepted = true;
    } catch (e) {
      if (ticket != _generation) return false;
      timedOut = e is TimeoutException;
      error = _message(e);
      if (e is AppFailure && e.kind == FailureKind.unauthenticated) {
        rows = [];
        next = null;
        writing = false;
        notifyListeners();
        return false;
      }
    }
    // Even a lost response may have been committed. Read, never auto-resend.
    _historyConfirmed = false;
    notifyListeners();
    await _read(ticket);
    // Only refresh the known session, never infer a new conversation or repeat a mutation.
    if (ticket == _generation &&
        timedOut &&
        _historyConfirmed &&
        session != null &&
        rows.any(
          (row) => row['role'] == 'assistant' && row['status'] == 'PENDING',
        )) {
      _cancelCheck();
      _pendingCheck = Timer(_pendingDelay, () {
        _pendingCheck = null;
        if (_disposed || ticket != _generation || busy) return;
        unawaited(refresh());
      });
    }
    return accepted;
  }

  Future<JsonMap?> draft(JsonMap row) async {
    if (_disposed || busy || !canDraft(row)) return null;
    _cancelCheck();
    final ticket = ++_generation;
    writing = true;
    error = null;
    notifyListeners();
    try {
      final data = await repository.draft(row['id']! as String);
      if (ticket == _generation) return data;
    } catch (e) {
      if (ticket == _generation) {
        if (e is AppFailure && e.kind == FailureKind.unauthenticated) {
          rows = [];
          next = null;
          error = _message(e);
        } else {
          error = 'Chưa tải được bản nháp. Vui lòng thử lại.';
        }
      }
    } finally {
      if (ticket == _generation) {
        writing = false;
        notifyListeners();
      }
    }
    return null;
  }

  @override
  void dispose() {
    _disposed = true;
    _cancelCheck();
    _generation++;
    super.dispose();
  }
}
