import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/session/session_store.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

final class SessionController extends ChangeNotifier implements SessionStore {
  SessionController(this._transport, this._store, {this.readDeviceId});

  final GraphQLTransport? _transport;
  final AccountSessionStore _store;
  final Future<String> Function()? readDeviceId;
  String? _userId;
  String? get userId => _userId;
  String? displayName;
  bool busy = false;
  bool restored = false;
  AppFailure? failure;
  Timer? _expiry;
  bool _disposed = false;
  String? _registrationToken;
  Future<String?>? _refreshing;
  VoidCallback? onExpired;

  static const String _authFields =
      'accessToken expiresInSeconds refreshToken refreshExpiresInSeconds user { id displayName }';
  static const String _loginDocument =
      'mutation Login(\$input: LoginInput!) { login(input: \$input) { $_authFields } }';
  static const String _registerDocument = r'''
    mutation Register($input: RegisterInput!) {
      register(input: $input) { accepted registrationToken }
    }
  ''';

  @override
  void notifyListeners() {
    if (!_disposed) super.notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _expiry?.cancel();
    super.dispose();
  }

  void _watchExpiry(SessionSnapshot session) {
    if (_disposed) return;
    _expiry?.cancel();
    _expiry = Timer(
      session.sessionExpiresAt.difference(DateTime.now()),
      () async {
        if (await endLocalSession()) onExpired?.call();
      },
    );
  }

  Future<void> restore() async {
    try {
      final session = await _store.readSession();
      _userId = session?.userId;
      displayName = session?.displayName;
      if (session != null) _watchExpiry(session);
    } on Exception {
      failure = AppFailure(FailureKind.internalError);
    }
    restored = true;
    notifyListeners();
  }

  Future<bool?> registrationUsernameAvailable(String username) async {
    final response = await _transport?.query(
      r'query RegistrationUsername($username: String!) {'
      r' registrationUsernameAvailable(username: $username) }',
      variables: {'username': username},
      auth: AuthMode.none,
    );
    if (response == null || !response.isSuccess) return null;
    final available = response.data?['registrationUsernameAvailable'];
    return available is bool ? available : null;
  }

  Future<bool> authenticate(
    String email,
    String password,
    String? name, {
    String? username,
    String? confirmation,
  }) async {
    if (busy) return false;
    final operation = name == null ? 'login' : 'register';
    return _run(() async {
      final deviceId = name == null ? await readDeviceId?.call() : null;
      final response = await _send(
        name == null ? _loginDocument : _registerDocument,
        variables: {
          'input': {
            'email': email,
            'password': password,
            'deviceId': ?deviceId,
            if (name != null) ...{
              'displayName': name,
              'username': username,
              'confirmPassword': confirmation,
            },
          },
        },
        auth: AuthMode.none,
      );
      if (!response.isSuccess) {
        failure = AppFailure.fromTransport(response, mutation: name != null);
        return false;
      }
      final data = response.data?[operation];
      if (name != null && data is JsonMap && data['accepted'] == true) {
        final ticket = data['registrationToken'];
        if (ticket is String && ticket.isNotEmpty) {
          _registrationToken = ticket;
          return true;
        }
      }
      final session = name == null ? _decodeSession(data) : null;
      if (session == null) {
        failure = AppFailure(FailureKind.internalError);
        return false;
      }
      await _saveSession(session);
      return true;
    });
  }

  Future<bool> verifyRegistration(String email, String otp) => _run(() async {
    final response = await _send(
      'mutation VerifyRegistration(\$input: VerifyRegistrationInput!) {'
      ' verifyRegistration(input: \$input) { $_authFields } }',
      variables: {
        'input': {
          'email': email,
          'otp': otp,
          'registrationToken': _registrationToken,
        },
      },
      auth: AuthMode.none,
    );
    if (!response.isSuccess) {
      failure = AppFailure.fromTransport(response, mutation: true);
      return false;
    }
    final session = _decodeSession(response.data?['verifyRegistration']);
    if (session == null) {
      failure = AppFailure(FailureKind.internalError);
      return false;
    }
    _registrationToken = null;
    await _saveSession(session);
    return true;
  });

  SessionSnapshot? _decodeSession(Object? data) {
    final user = data is JsonMap ? data['user'] : null;
    final token = data is JsonMap ? data['accessToken'] : null;
    final ttl = data is JsonMap ? data['expiresInSeconds'] : null;
    final refresh = data is JsonMap ? data['refreshToken'] : null;
    final refreshTtl = data is JsonMap ? data['refreshExpiresInSeconds'] : null;
    final id = user is JsonMap ? user['id'] : null;
    final label = user is JsonMap ? user['displayName'] : null;
    if (token is! String ||
        token.isEmpty ||
        ttl is! int ||
        ttl <= 0 ||
        id is! String ||
        id.isEmpty ||
        label is! String) {
      return null;
    }
    final now = DateTime.now().toUtc();
    final hasRefresh =
        refresh is String &&
        refresh.isNotEmpty &&
        refreshTtl is int &&
        refreshTtl > 0;
    return SessionSnapshot(
      id,
      token,
      label,
      now.add(Duration(seconds: ttl)),
      refreshToken: hasRefresh ? refresh : null,
      refreshExpiresAt: hasRefresh
          ? now.add(Duration(seconds: refreshTtl))
          : null,
    );
  }

  Future<void> _saveSession(SessionSnapshot session) async {
    await _store.setSession(session);
    _watchExpiry(session);
    _userId = session.userId;
    displayName = session.displayName;
  }

  @override
  Future<String?> readToken() async {
    final session = await _store.readSession();
    if (session == null) return _store.readToken();
    if (session.refreshToken == null ||
        busy ||
        session.expiresAt.isAfter(
          DateTime.now().add(const Duration(seconds: 15)),
        )) {
      return session.expiresAt.isAfter(DateTime.now()) ? session.token : null;
    }
    final pending = _refreshing;
    if (pending != null) return pending;
    final refresh = _refresh(session);
    _refreshing = refresh;
    try {
      return await refresh;
    } finally {
      _refreshing = null;
    }
  }

  Future<String?> _refresh(SessionSnapshot previous) async {
    final response = await _send(
      'mutation RefreshSession(\$token: String!) { refreshSession(refreshToken: \$token) { $_authFields } }',
      variables: {'token': previous.refreshToken},
      auth: AuthMode.none,
    );
    final next = _decodeSession(response.data?['refreshSession']);
    if (_disposed ||
        (await _store.readSession())?.refreshToken != previous.refreshToken) {
      return null;
    }
    if (response.isSuccess &&
        next != null &&
        next.userId == previous.userId &&
        next.refreshToken != null) {
      await _saveSession(next);
      return next.token;
    }
    if (!response.isSuccess &&
        AppFailure.fromTransport(response, mutation: true).kind ==
            FailureKind.unauthenticated) {
      await _clear();
      notifyListeners();
      if (!_disposed) onExpired?.call();
      return null;
    }
    return previous.expiresAt.isAfter(DateTime.now()) ? previous.token : null;
  }

  Future<bool> logout() => _run(() async {
    await _refreshing;
    final refresh = (await _store.readSession())?.refreshToken;
    final response = await _send(
      refresh == null ? 'mutation Logout { logout { success } }' : r'mutation LogoutWithRefresh($token: String!) { logout(refreshToken: $token) { success } }',
      variables: refresh == null ? const {} : {'token': refresh},
      auth: refresh == null ? AuthMode.required : AuthMode.none,
      handleSessionRejection: false,
    );
    final payload = response.data?['logout'];
    if (!response.isSuccess) {
      final error = AppFailure.fromTransport(response, mutation: true);
      if (error.kind != FailureKind.unauthenticated) {
        failure = error;
        return false;
      }
    } else if (payload is! JsonMap || payload['success'] != true) {
      failure = AppFailure(FailureKind.outcomeUnknown);
      return false;
    }
    await _clear();
    return true;
  });

  Future<bool> endLocalSession() => _run(() async {
    await _refreshing;
    await _clear();
    return true;
  });

  Future<void> handleSessionRejected(String token) async {
    if (_disposed || _userId == null) return;
    final cleared = await _run(() async {
      if ((await _store.readSession())?.token != token) return false;
      await _clear();
      return true;
    });
    if (cleared && !_disposed) onExpired?.call();
  }

  Future<void> _clear() async {
    await _store.clearSession();
    _expiry?.cancel();
    _userId = null;
    displayName = null;
  }

  Future<bool> _run(Future<bool> Function() action) async {
    if (busy) return false;
    busy = true;
    failure = null;
    notifyListeners();
    try {
      return await action();
    } on Exception {
      failure = AppFailure(FailureKind.internalError);
      return false;
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<TransportResponse> _send(
    String query, {
    JsonMap variables = const {},
    AuthMode auth = AuthMode.required,
    bool handleSessionRejection = true,
  }) async {
    return await _transport?.mutate(
          query,
          variables: variables,
          auth: auth,
          handleSessionRejection: handleSessionRejection,
        ) ??
        const TransportResponse(issue: TransportIssue.network);
  }
}
