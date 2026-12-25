enum UserIntent { like, save, follow, createPost }

final class InternalTarget {
  static InternalTarget? tryParse(String? path) {
    if (path == null) return null;
    try {
      return InternalTarget.parse(path);
    } on FormatException {
      return null;
    }
  }

  factory InternalTarget.parse(String path) {
    final Uri? uri = Uri.tryParse(path);
    final List<String>? parts = uri?.pathSegments;
    if (uri == null ||
        uri.hasScheme ||
        uri.hasAuthority ||
        (uri.hasQuery &&
            (uri.path != '/search' ||
                uri.queryParametersAll['q']?.length != 1 ||
                uri.queryParametersAll.keys.any(
                  (key) => key != 'q' && key != 'type',
                ) ||
                uri.queryParametersAll['type'] != null &&
                    (uri.queryParametersAll['type']!.length != 1 ||
                        !const {
                          'DISH',
                          'RESTAURANT',
                          'POST',
                        }.contains(uri.queryParameters['type'])))) ||
        uri.hasFragment ||
        !path.startsWith('/') ||
        !(const {
              '/',
              '/collections',
              '/explore',
              '/trending',
              '/nearby',
              '/random',
              '/notifications',
              '/assistant',
              '/me/edit',
              '/posts/new',
            }.contains(path) ||
            uri.path == '/search' ||
            parts != null &&
                parts.length == 3 &&
                parts.first == 'posts' &&
                parts.last == 'edit' &&
                RegExp(r'^[A-Za-z0-9_-]+$').hasMatch(parts[1]) ||
            parts != null &&
                parts.length == 2 &&
                const {
                  'posts',
                  'collections',
                  'profiles',
                }.contains(parts.first) &&
                RegExp(r'^[A-Za-z0-9_-]+$').hasMatch(parts.last))) {
      throw FormatException('Invalid internal destination', path);
    }
    return InternalTarget._(path);
  }

  const InternalTarget._(this.path);
  final String path;

  bool get requiresSession {
    final route = Uri.parse(path).path;
    return const {
          '/posts/new',
          '/assistant',
          '/notifications',
          '/collections',
          '/me/edit',
        }.contains(route) ||
        route.startsWith('/collections/') ||
        route.startsWith('/posts/') && route.endsWith('/edit');
  }

  String authPath(String authRoute) =>
      Uri(path: authRoute, queryParameters: {'returnTo': path}).toString();
}

final class NavigationContext {
  static const InternalTarget feed = InternalTarget._('/');
  InternalTarget? _target;
  UserIntent? _pendingIntent;

  UserIntent? get pendingIntent => _pendingIntent;

  void remember(InternalTarget target, UserIntent intent) {
    _target = target;
    _pendingIntent = intent;
  }

  void rememberTarget(InternalTarget target) {
    _target = target;
    _pendingIntent = null;
  }

  InternalTarget resume(bool authenticated) {
    final InternalTarget destination = _target ?? feed;
    if (authenticated) clear();
    return destination;
  }

  InternalTarget openPost(String id) => InternalTarget.parse('/posts/$id');
  InternalTarget openCollection(String id) =>
      InternalTarget.parse('/collections/$id');
  InternalTarget openProfile(String id) =>
      InternalTarget.parse('/profiles/$id');
  InternalTarget back() => _target ?? feed;

  void clear() {
    _target = null;
    _pendingIntent = null;
  }
}
