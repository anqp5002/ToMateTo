import 'dart:convert';
import 'dart:math';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// A resettable installation signal for login rate limiting.
final class LoginDeviceId {
  LoginDeviceId(this._storage);

  final FlutterSecureStorage _storage;
  static const _key = 'tomateto.login-device';
  Future<String>? _id;

  Future<String> read() => _id ??= _load();

  Future<String> _load() async {
    try {
      final saved = await _storage.read(key: _key);
      if (saved != null && RegExp(r'^[A-Za-z0-9_-]{32}$').hasMatch(saved)) {
        return saved;
      }
    } on Exception {
      // Login remains usable when browser storage is unavailable.
    }
    final random = Random.secure();
    final id = base64UrlEncode(List.generate(24, (_) => random.nextInt(256)));
    try {
      await _storage.write(key: _key, value: id);
    } on Exception {
      // Keep the same ID in memory for the lifetime of this app instance.
    }
    return id;
  }
}
