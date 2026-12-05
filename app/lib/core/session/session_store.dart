import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

abstract interface class SessionStore {
  Future<String?> readToken();
}

final class CallbackSessionStore implements SessionStore {
  const CallbackSessionStore(this._readToken);
  final Future<String?> Function() _readToken;

  @override
  Future<String?> readToken() => _readToken();
}

final class MemorySessionStore implements AccountSessionStore {
  String? _token;
  SessionSnapshot? _session;

  @override
  Future<SessionSnapshot?> readSession() async {
    final session = _session;
    if (session != null && session.sessionExpiresAt.isAfter(DateTime.now())) {
      return session;
    }
    if (session != null) await clearSession();
    return null;
  }

  @override
  Future<void> setSession(SessionSnapshot session) async {
    _session = session;
    _token = session.token;
  }

  @override
  Future<void> clearSession() async {
    _session = null;
    _token = null;
  }

  void setToken(String? token) => _token = token;

  @override
  Future<String?> readToken() async {
    final session = await readSession();
    return session != null && !session.expiresAt.isAfter(DateTime.now())
        ? null
        : _token;
  }
}

final class SessionSnapshot {
  const SessionSnapshot(
    this.userId,
    this.token,
    this.displayName,
    this.expiresAt, {
    this.refreshToken,
    this.refreshExpiresAt,
  });
  final String userId;
  final String token;
  final String displayName;
  final DateTime expiresAt;
  final String? refreshToken;
  final DateTime? refreshExpiresAt;
  DateTime get sessionExpiresAt => refreshExpiresAt ?? expiresAt;
}

abstract interface class AccountSessionStore implements SessionStore {
  Future<SessionSnapshot?> readSession();
  Future<void> setSession(SessionSnapshot session);
  Future<void> clearSession();
}

final class SecureAccountSessionStore implements AccountSessionStore {
  const SecureAccountSessionStore(this._storage);

  final FlutterSecureStorage _storage;
  static const _key = 'tomateto.session';

  @override
  Future<SessionSnapshot?> readSession() async {
    final raw = await _storage.read(key: _key);
    if (raw == null) return null;
    final Object? decoded = jsonDecode(raw);
    if (decoded is Map<String, Object?> &&
        decoded['id'] is String &&
        decoded['token'] is String &&
        decoded['name'] is String &&
        decoded['expiresAt'] is String) {
      final expiresAt = DateTime.tryParse(decoded['expiresAt']! as String);
      final refreshToken = decoded['refreshToken'];
      final refreshExpiry = decoded['refreshExpiresAt'];
      final refreshExpiresAt = refreshToken is String && refreshExpiry is String
          ? DateTime.tryParse(refreshExpiry)
          : null;
      if (expiresAt != null &&
          (refreshExpiresAt ?? expiresAt).isAfter(DateTime.now())) {
        return SessionSnapshot(
          decoded['id']! as String,
          decoded['token']! as String,
          decoded['name']! as String,
          expiresAt,
          refreshToken: refreshExpiresAt == null
              ? null
              : refreshToken as String,
          refreshExpiresAt: refreshExpiresAt,
        );
      }
    }
    await clearSession();
    return null;
  }

  @override
  Future<String?> readToken() async {
    final session = await readSession();
    return session != null && session.expiresAt.isAfter(DateTime.now())
        ? session.token
        : null;
  }

  @override
  Future<void> setSession(SessionSnapshot session) => _storage.write(
    key: _key,
    value: jsonEncode({
      'id': session.userId,
      'token': session.token,
      'name': session.displayName,
      'expiresAt': session.expiresAt.toIso8601String(),
      'refreshToken': session.refreshToken,
      'refreshExpiresAt': session.refreshExpiresAt?.toIso8601String(),
    }),
  );

  @override
  Future<void> clearSession() => _storage.delete(key: _key);
}
