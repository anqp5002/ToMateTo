import 'dart:math' as math;

import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import 'taste_models.dart';
import 'meal_trail.dart';
import 'taste_repository.dart';

/// Shared in-RAM session controller (H1) across Feed, Search, Nearby, and Detail.
///
/// Owns:
/// - opaque random `sessionId` (zero identity PII)
/// - saved `TasteProfile` (authenticated users only; cleared on logout/switch)
/// - temporary session `intent` (overrides + hard constraints)
/// - `generation` counter to drop stale in-flight responses
/// - session-wide `hiddenPostIds` so hiding removes the post on every surface/page
/// - 30-minute background expiry policy per PROTOCOL.md §1 & APP_ANDROID.md §4.
final class TasteSessionController extends ChangeNotifier {
  TasteSessionController({
    required this.gateway,
    DateTime Function()? clock,
    this.sessionTtl = const Duration(minutes: 30),
  }) : _clock = clock ?? DateTime.now,
       _sessionId = _newOpaqueId('ts');

  final TasteGateway gateway;
  late final MealTrail trail = MealTrail(_clock);
  void setTrailEnabled(bool on) {
    trail.setEnabled(on);
    notifyListeners();
  }

  final DateTime Function() _clock;
  final Duration sessionTtl;

  String _sessionId;
  String? _userId;
  int _generation = 0;
  TasteProfile _savedProfile = TasteProfile.empty;
  bool _profileLoaded = false;
  bool _loadingProfile = false;
  AppFailure? _profileFailure;
  List<TasteOverride> _intent = const <TasteOverride>[];
  List<TasteOverride> _pendingGuestIntent = const <TasteOverride>[];
  final Set<String> _hiddenPostIds = <String>{};
  TasteAreaPreset? _selectedArea;
  DateTime? _backgroundedAt;
  bool _appActive = true;
  bool _disposed = false;

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  String get sessionId => _sessionId;
  String? get userId => _userId;
  bool get isLoggedIn => _userId != null;
  int get generation => _generation;
  TasteProfile get savedProfile => _savedProfile;
  bool get profileLoaded => _profileLoaded;
  bool get loadingProfile => _loadingProfile;
  AppFailure? get profileFailure => _profileFailure;
  List<TasteOverride> get intent => List<TasteOverride>.unmodifiable(_intent);
  List<TasteOverride> get pendingGuestIntent =>
      List<TasteOverride>.unmodifiable(_pendingGuestIntent);
  bool get hasPendingGuestIntent => _pendingGuestIntent.isNotEmpty;
  bool get hasIntent => _intent.isNotEmpty;
  bool get hasHardConstraint => _intent.any((o) => o.isHardConstrained);
  Set<String> get hiddenPostIds => Set<String>.unmodifiable(_hiddenPostIds);
  TasteAreaPreset? get selectedArea => _selectedArea;
  bool get appActive => _appActive;

  bool isHidden(String postId) => _hiddenPostIds.contains(postId);

  /// Synchronize with `SessionController` after `restored == true`.
  void syncAccount(String? nextUserId) {
    if (_userId == nextUserId) return;
    final wasGuest = _userId == null;
    final previousGuestIntent =
        wasGuest && nextUserId != null && _intent.isNotEmpty
        ? List<TasteOverride>.unmodifiable(_intent)
        : const <TasteOverride>[];
    trail.setEnabled(true);
    _userId = nextUserId;
    _generation++;
    _savedProfile = TasteProfile.empty;
    _profileLoaded = false;
    _loadingProfile = false;
    _profileFailure = null;
    _hiddenPostIds.clear();
    _selectedArea = null;
    _backgroundedAt = null;
    // Always mint a fresh session on login/logout/account switch to prevent cross-account leakage.
    // On active guest -> login with temporary intent, offer one-time in-RAM carry-over.
    _intent = const <TasteOverride>[];
    _pendingGuestIntent = previousGuestIntent;
    _sessionId = _newOpaqueId('ts');
    notifyListeners();
    if (_userId != null) {
      loadSavedProfile();
    }
  }

  /// Apply the one-time carried-over guest intent into the newly logged-in session.
  void acceptPendingGuestIntent() {
    if (_pendingGuestIntent.isEmpty) return;
    final carried = _pendingGuestIntent;
    _pendingGuestIntent = const <TasteOverride>[];
    trail.clear();
    _intent = List<TasteOverride>.unmodifiable(carried);
    _generation++;
    notifyListeners();
  }

  /// Dismiss the one-time carried-over guest intent banner.
  void dismissPendingGuestIntent() {
    if (_pendingGuestIntent.isEmpty) return;
    _pendingGuestIntent = const <TasteOverride>[];
    notifyListeners();
  }

  /// Called on `AppLifecycleState.inactive / hidden / paused`.
  void onAppBackgrounded() {
    _appActive = false;
    _backgroundedAt ??= _clock();
    notifyListeners();
  }

  /// Called on `AppLifecycleState.resumed`; expires temporary session after >= 30 min.
  void onAppResumed() {
    _appActive = true;
    final since = _backgroundedAt;
    _backgroundedAt = null;
    if (since != null && _clock().difference(since) >= sessionTtl) {
      resetTemporarySession();
      return;
    }
    notifyListeners();
  }

  /// End temporary session while preserving saved profile on the server.
  void resetTemporarySession() {
    trail.clear();
    _generation++;
    _sessionId = _newOpaqueId('ts');
    _intent = const <TasteOverride>[];
    _pendingGuestIntent = const <TasteOverride>[];
    _selectedArea = null;
    notifyListeners();
  }

  void applyIntent(List<TasteOverride> nextIntent) {
    trail.clear();
    _intent = List<TasteOverride>.unmodifiable(nextIntent);
    _pendingGuestIntent = const <TasteOverride>[];
    _generation++;
    notifyListeners();
  }

  void clearIntent() {
    if (_intent.isEmpty) return;
    trail.clear();
    _intent = const <TasteOverride>[];
    _generation++;
    notifyListeners();
  }

  void setSelectedArea(TasteAreaPreset? area) {
    if (_selectedArea?.id == area?.id) return;
    _selectedArea = area;
    _generation++;
    notifyListeners();
  }

  void markHidden(String postId) {
    // Prune immediately across all surfaces without bumping generation so page 2 keeps scroll offset.
    if (_hiddenPostIds.add(postId)) {
      trail.clear();
      notifyListeners();
    }
  }

  void undoHidden(String postId) {
    if (_hiddenPostIds.remove(postId)) {
      notifyListeners();
    }
  }

  Future<void> loadSavedProfile() async {
    final targetUser = _userId;
    if (targetUser == null) return;
    final gen = _generation;
    _loadingProfile = true;
    _profileFailure = null;
    notifyListeners();

    final result = await gateway.myTasteProfile();
    if (_disposed || _userId != targetUser || _generation != gen) return;
    _loadingProfile = false;
    switch (result) {
      case Success<TasteProfile>(:final value):
        _savedProfile = value;
        _profileLoaded = true;
        _profileFailure = null;
      case Failure<TasteProfile>(:final failure):
        _profileFailure = failure;
    }
    notifyListeners();
  }

  Future<Result<TasteProfile>> saveProfile(
    List<TastePreference> preferences, {
    String? requestId,
    int? expectedRevision,
  }) async {
    final targetUser = _userId;
    if (targetUser == null) {
      return Result<TasteProfile>.failed(
        AppFailure(FailureKind.unauthenticated),
      );
    }
    final reqId = requestId ?? _newOpaqueId('tp');
    final rev = expectedRevision ?? _savedProfile.revision;
    final result = await gateway.putTasteProfile(
      requestId: reqId,
      expectedRevision: rev,
      preferences: preferences,
    );
    if (_disposed || _userId != targetUser) {
      return Result<TasteProfile>.failed(
        AppFailure(FailureKind.unauthenticated),
      );
    }
    if (result is Success<TasteProfile>) {
      trail.clear();
      _savedProfile = result.value;
      _profileLoaded = true;
      _profileFailure = null;
      _generation++;
      notifyListeners();
    }
    return result;
  }

  static String nextRequestId(String prefix) => _newOpaqueId(prefix);

  static String _newOpaqueId(String prefix) {
    final rng = math.Random();
    final a = rng.nextInt(1 << 30).toRadixString(36);
    final b = rng.nextInt(1 << 30).toRadixString(36);
    return '$prefix-$a$b';
  }
}
