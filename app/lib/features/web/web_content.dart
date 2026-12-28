import 'package:flutter/material.dart' hide Page;
import 'package:go_router/go_router.dart';

import '../../core/result/page.dart';
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../core/transport/graphql_transport.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/brand_header.dart';
import '../app_home.dart';
import '../auth/session_controller.dart';
import '../content/compose_screen.dart';
import '../content/edit_post_screen.dart';
import '../content/feed_screen.dart';
import '../content/post_detail_screen.dart';
import '../discovery/explore.dart';
import '../discovery/search_repository.dart';
import '../discovery/search_screen.dart';
import '../notifications/notification_screen.dart';
import '../profile/profile_controller.dart';
import '../profile/profile_repository.dart';
import '../profile/web_profile_screen.dart';
import '../social/collection_detail_screen.dart';
import '../social/collection_list_screen.dart';
import '../social/social_models.dart';
import '../social/social_repository.dart';

String webLoginLocation(String path) =>
    Uri(path: '/login', queryParameters: {'returnTo': path}).toString();

const _sideMenuMinWidth = 820.0;

class WebContent {
  WebContent({
    required this.gateway,
    required this.transport,
    required this.session,
    required this.logout,
    this.assistantTransport,
  }) : social = SocialRepository(transport),
       profiles = ProfileRepository(transport),
       search = DiscoverySearchRepository(transport);

  final ContentGateway gateway;
  final GraphQLTransport transport;
  final GraphQLTransport? assistantTransport;
  final SessionController session;
  final Future<void> Function(BuildContext) logout;
  final SocialRepository social;
  final ProfileRepository profiles;
  final DiscoverySearchRepository search;
  final _profileEditor = GlobalKey<WebProfileEditorState>();
  final _postComposer = GlobalKey<ComposeScreenState>();
  int _feedRevision = 0;

  static String _post(String id) => '/posts/${Uri.encodeComponent(id)}';
  static String _profile(String id) => '/profiles/${Uri.encodeComponent(id)}';
  static String _collection(String id) =>
      '/collections/${Uri.encodeComponent(id)}';
  static const _sections = {
    Section.trends: '/trending',
    Section.places: '/nearby',
    Section.dish: '/random',
    Section.notifications: '/notifications',
    Section.assistant: '/assistant',
  };
  static const _searchTypes = {'DISH', 'RESTAURANT', 'POST'};

  String _searchLocation(String query, String? type) => Uri(
    path: '/search',
    queryParameters: {
      'q': query,
      if (_searchTypes.contains(type)) 'type': type!,
    },
  ).toString();

  Widget _explore(BuildContext context, {Section? section}) => Explore(
    section: section,
    transport: transport,
    assistantTransport: assistantTransport,
    loggedIn: session.userId != null,
    login: () => _login(context),
    onOpenSection: (mode) => context.push<void>(_sections[mode]!),
    onSearch: (query) => context.push<void>(_searchLocation(query, 'POST')),
    onOpenPost: (id) => context.push<void>(_post(id)),
    onOpenNotification: (target, id) async {
      await context.push<void>(
        target == NotificationTarget.post ? _post(id) : _profile(id),
      );
      return true;
    },
    onDraft: (draft) => context.push<void>('/posts/new', extra: draft),
  );

  String? _requireSession(BuildContext context, GoRouterState state) =>
      session.userId == null ? webLoginLocation(state.uri.toString()) : null;

  void _login(BuildContext context) {
    final uri = GoRouterState.of(context).uri;
    context.go(webLoginLocation(uri.toString()));
  }

  Widget _actions(BuildContext context, PostData post) => PostActions(
    key: ObjectKey(post),
    post: post,
    repo: social,
    login: () => _login(context),
    openAuthor: () => context.push<void>(_profile(post.author['id'] as String)),
    openSaved: () async {
      final result = await social.savedCollection(postId: post.id);
      if (!context.mounted) return;
      final item = result is Success<CollectionSummary?> ? result.value : null;
      await context.push<void>(
        item == null ? '/collections' : _collection(item.id),
        extra: item,
      );
    },
  );

  RouteBase get routes => ShellRoute(
    builder: (context, state, child) => BrandHomeAction(
      onPressed:
          state.uri.path == '/posts/new' || state.uri.path.endsWith('/edit')
          ? null
          : () {
              void reload() => context.go('/', extra: ++_feedRevision);
              if (state.uri.path == '/') {
                Router.neglect(context, reload);
              } else {
                reload();
              }
            },
      child: _WebLayout(path: state.uri.path, session: session, child: child),
    ),
    routes: [
      GoRoute(
        path: '/',
        builder: (context, state) =>
            _home(context, state.extra is int ? state.extra! as int : null),
        routes: [
          GoRoute(
            path: 'posts/new',
            redirect: _requireSession,
            onExit: (_, _) => session.userId == null
                ? true
                : _postComposer.currentState?.confirmExit() ?? true,
            builder: (context, state) => ComposeScreen(
              key: _postComposer,
              gateway: gateway,
              confirmDiscard: true,
              onCreated: (_) => context.go('/', extra: ++_feedRevision),
              draft: state.extra is Map<String, dynamic>
                  ? state.extra! as Map<String, dynamic>
                  : null,
            ),
          ),
          GoRoute(
            path: 'posts/:id',
            builder: (context, state) {
              final id = state.pathParameters['id']!;
              return ListenableBuilder(
                listenable: session,
                builder: (context, _) => PostDetailScreen(
                  key: ValueKey((id, session.userId)),
                  id: id,
                  gateway: gateway,
                  viewerId: session.userId,
                  actions: (post) => _actions(context, post),
                  openEditor: (post) => context.push<PostData>(
                    '${_post(post.id)}/edit',
                    extra: post,
                  ),
                ),
              );
            },
            routes: [
              GoRoute(
                path: 'edit',
                redirect: _requireSession,
                builder: (_, state) => _EditRoute(
                  key: ValueKey(state.pathParameters['id']),
                  id: state.pathParameters['id']!,
                  viewerId: session.userId!,
                  gateway: gateway,
                  initialPost: state.extra is PostData
                      ? state.extra! as PostData
                      : null,
                ),
              ),
            ],
          ),
          GoRoute(
            path: 'profiles/:id',
            builder: (context, state) {
              final id = state.pathParameters['id']!;
              return _ProfileRoute(
                key: ValueKey(id),
                id: id,
                repository: profiles,
                session: session,
                gateway: gateway,
                onOwnPosts: _ownPosts,
                onOpenPost: (id) => context.push<void>(_post(id)),
                onCreate: () => context.push<void>('/posts/new'),
                onEdit: () => context.push<void>('/me/edit'),
                onCollections: () => context.push<void>('/collections'),
                onLogin: () => _login(context),
              );
            },
          ),
          GoRoute(
            path: 'me/edit',
            redirect: _requireSession,
            onExit: (_, _) => session.userId == null
                ? true
                : _profileEditor.currentState?.confirmExit() ?? true,
            builder: (context, _) {
              final userId = session.userId!;
              return WebProfileEditor(
                key: _profileEditor,
                load: () async {
                  final result = await profiles.profile(userId);
                  return result is Success<Profile> ? result.value : null;
                },
                sessionName: session.displayName,
                imageUri: gateway.imageUri,
                onBack: () => context.go(_profile(userId)),
              );
            },
          ),
          GoRoute(
            path: 'collections',
            redirect: _requireSession,
            builder: (context, _) => _CollectionListRoute(
              repository: social,
              onLogin: () => _login(context),
              open: (item) =>
                  context.push<void>(_collection(item.id), extra: item),
            ),
            routes: [
              GoRoute(
                path: ':id',
                builder: (context, state) {
                  final id = state.pathParameters['id']!;
                  final item = state.extra;
                  return _CollectionRoute(
                    key: ValueKey(id),
                    load: () => item is CollectionSummary && item.id == id
                        ? Future.value(item)
                        : _findCollection(id),
                    repository: social,
                    onLogin: () => _login(context),
                    onOpenPost: (id) => context.push<void>(_post(id)),
                  );
                },
              ),
            ],
          ),
          GoRoute(
            path: 'search',
            builder: (context, state) => DiscoverySearchScreen(
              repository: search,
              initialQuery: state.uri.queryParameters['q'] ?? '',
              initialType:
                  _searchTypes.contains(state.uri.queryParameters['type'])
                  ? state.uri.queryParameters['type']
                  : null,
              onQueryChanged: (query, type) {
                final target = _searchLocation(query, type);
                if (state.uri.toString() != target) {
                  Router.neglect(context, () => context.replace(target));
                }
              },
              onOpenPost: (id) => context.push<void>(_post(id)),
            ),
          ),
          GoRoute(path: 'explore', builder: (context, _) => _explore(context)),
          for (final MapEntry(:key, :value) in _sections.entries)
            GoRoute(
              path: value.substring(1),
              redirect: key == Section.notifications || key == Section.assistant
                  ? _requireSession
                  : null,
              builder: (context, _) => _explore(context, section: key),
            ),
        ],
      ),
    ],
  );

  Widget _home(BuildContext context, int? refreshRevision) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => ContentHome(
      key: ValueKey(session.userId),
      refreshRevision: refreshRevision,
      gateway: gateway,
      session: session,
      viewerId: session.userId,
      openComposer: () => context.push<Object?>('/posts/new'),
      openPost: (id) => context.push<bool>(_post(id)),
      actions: (post) => _actions(context, post),
      headerActions: [
        IconButton(
          tooltip: 'Tìm kiếm',
          icon: const Icon(Icons.search),
          onPressed: () => context.push<void>('/search'),
        ),
        IconButton(
          tooltip: 'Khám phá',
          icon: const Icon(Icons.explore_outlined),
          onPressed: () => context.push<void>('/explore'),
        ),
        if (session.userId == null)
          TextButton(
            onPressed: () => _login(context),
            child: const Text('Đăng nhập'),
          )
        else
          PopupMenuButton<String>(
            tooltip: 'Tài khoản',
            onSelected: (item) {
              switch (item) {
                case 'profile':
                  final id = session.userId;
                  if (id != null) context.push<void>(_profile(id));
                case 'collections':
                  context.push<void>('/collections');
                case 'logout':
                  logout(context);
              }
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'profile', child: Text('Hồ sơ của tôi')),
              PopupMenuItem(value: 'collections', child: Text('Bộ sưu tập')),
              PopupMenuItem(value: 'logout', child: Text('Đăng xuất')),
            ],
          ),
      ],
    ),
  );

  Future<CollectionSummary?> _findCollection(String id) async {
    var request = PageRequest.first(50);
    final cursors = <String>{};
    while (true) {
      final result = await social.myCollections(page: request);
      final page = switch (result) {
        Success(:final value) => value,
        Failure(:final failure) => throw ContentFailure(failure),
      };
      for (final item in page.items) {
        if (item.id == id) return item;
      }
      final next = page.nextCursor;
      if (!page.hasMore || next == null || !cursors.add(next)) return null;
      request = PageRequest.next(next, 50);
    }
  }

  Future<Result<Page<ProfilePost>>> _ownPosts(PageRequest request) async {
    try {
      final page = await gateway.myPosts(after: request.after);
      return Result.success(
        Page(
          items: page.posts.map(
            (post) => ProfilePost(
              id: post.id,
              title: post.dishName,
              likeCount: post.json['likeCount'] as int? ?? 0,
              commentCount: 0,
            ),
          ),
          hasMore:
              page.hasNext &&
              page.cursor != null &&
              page.cursor != request.after,
          nextCursor: page.cursor,
        ),
      );
    } on ContentFailure catch (error) {
      return Result.failed(error.failure);
    }
  }
}

class _WebLayout extends StatefulWidget {
  const _WebLayout({
    required this.path,
    required this.session,
    required this.child,
  });
  final String path;
  final SessionController session;
  final Widget child;

  @override
  State<_WebLayout> createState() => _WebLayoutState();
}

class _WebLayoutState extends State<_WebLayout> {
  @override
  void didUpdateWidget(_WebLayout oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.path != widget.path) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          ScaffoldMessenger.maybeOf(context)?.clearSnackBars();
        }
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final path = widget.path;
    final session = widget.session;
    final child = widget.child;
    return LayoutBuilder(
      builder: (context, constraints) {
        final showMenu = constraints.maxWidth >= _sideMenuMinWidth;
        final wide = constraints.maxWidth >= 1280;
        return Row(
          children: [
            if (showMenu)
              Material(
                color: AppTokens.surface,
                child: SizedBox(
                  width: wide ? 232 : 180,
                  child: ListView(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppTokens.space12,
                      vertical: AppTokens.space16,
                    ),
                    children: [
                      _NavSidebarTile(
                        icon: Icons.home_outlined,
                        activeIcon: Icons.home_rounded,
                        label: 'Bảng tin',
                        selected:
                            path == '/' ||
                            (path.startsWith('/posts/') &&
                                path != '/posts/new'),
                        onTap: () => context.go('/'),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      _NavSidebarTile(
                        icon: Icons.bookmark_border_rounded,
                        activeIcon: Icons.bookmark_rounded,
                        label: 'Bộ sưu tập',
                        selected: path.startsWith('/collections'),
                        onTap: () => context.go('/collections'),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      _NavSidebarTile(
                        icon: Icons.add_circle_outline_rounded,
                        activeIcon: Icons.add_circle_rounded,
                        label: 'Tạo bài',
                        selected: path == '/posts/new',
                        onTap: () => context.go('/posts/new'),
                      ),
                      ListenableBuilder(
                        listenable: session,
                        builder: (context, _) {
                          final id = session.userId;
                          if (id == null) return const SizedBox.shrink();
                          return Padding(
                            padding: const EdgeInsets.only(
                              top: AppTokens.space4,
                            ),
                            child: _NavSidebarTile(
                              icon: Icons.person_outline_rounded,
                              activeIcon: Icons.person_rounded,
                              label: 'Hồ sơ',
                              selected: path.startsWith('/profiles/'),
                              onTap: () => context.go(WebContent._profile(id)),
                            ),
                          );
                        },
                      ),
                    ],
                  ),
                ),
              ),
            if (showMenu)
              const VerticalDivider(width: 1, color: AppTokens.border),
            Expanded(key: const ValueKey('web-content'), child: child),
          ],
        );
      },
    );
  }
}

class _NavSidebarTile extends StatelessWidget {
  const _NavSidebarTile({
    required this.icon,
    required this.activeIcon,
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final IconData icon;
  final IconData activeIcon;
  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      dense: false,
      minVerticalPadding: 10,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
      ),
      selected: selected,
      selectedTileColor: AppTokens.brandSoft,
      selectedColor: AppTokens.brand,
      hoverColor: AppTokens.canvasWarm,
      leading: Icon(
        selected ? activeIcon : icon,
        size: 21,
        color: selected ? AppTokens.brand : AppTokens.muted,
      ),
      title: Text(
        label,
        style: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: 14.5,
          fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
          color: selected ? AppTokens.brand : AppTokens.ink,
        ),
      ),
      onTap: onTap,
    );
  }
}

class _ProfileRoute extends StatelessWidget {
  const _ProfileRoute({
    super.key,
    required this.id,
    required this.repository,
    required this.session,
    required this.gateway,
    required this.onOwnPosts,
    required this.onOpenPost,
    required this.onCreate,
    required this.onEdit,
    required this.onCollections,
    required this.onLogin,
  });
  final String id;
  final ProfileRepository repository;
  final SessionController session;
  final ContentGateway gateway;
  final Future<Result<Page<ProfilePost>>> Function(PageRequest) onOwnPosts;
  final ValueChanged<String> onOpenPost;
  final VoidCallback onCreate, onEdit, onCollections, onLogin;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => _ProfileSessionScope(
      key: ValueKey((id, session.userId)),
      route: this,
      viewerId: session.userId,
      sessionName: session.displayName,
    ),
  );
}

class _ProfileSessionScope extends StatefulWidget {
  const _ProfileSessionScope({
    super.key,
    required this.route,
    required this.viewerId,
    required this.sessionName,
  });
  final _ProfileRoute route;
  final String? viewerId, sessionName;

  @override
  State<_ProfileSessionScope> createState() => _ProfileSessionScopeState();
}

class _ProfileSessionScopeState extends State<_ProfileSessionScope> {
  late final controller = ProfileController(
    widget.route.repository,
    userId: widget.route.id,
    ownPosts: widget.viewerId == widget.route.id
        ? widget.route.onOwnPosts
        : null,
  );

  @override
  Widget build(BuildContext context) => WebProfileScreen(
    controller: controller,
    viewerId: widget.viewerId,
    sessionName: widget.sessionName,
    imageUri: widget.route.gateway.imageUri,
    onOpenPost: widget.route.onOpenPost,
    onCreate: widget.route.onCreate,
    onEdit: widget.route.onEdit,
    onCollections: widget.route.onCollections,
    onLogin: widget.route.onLogin,
  );

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }
}

class _EditRoute extends StatefulWidget {
  const _EditRoute({
    super.key,
    required this.id,
    required this.viewerId,
    required this.gateway,
    this.initialPost,
  });
  final String id;
  final String viewerId;
  final ContentGateway gateway;
  final PostData? initialPost;

  @override
  State<_EditRoute> createState() => _EditRouteState();
}

class _EditRouteState extends State<_EditRoute> {
  late Future<PostData> post = widget.initialPost?.id == widget.id
      ? Future.value(widget.initialPost!)
      : widget.gateway.post(widget.id);

  @override
  Widget build(BuildContext context) => FutureBuilder<PostData>(
    future: post,
    builder: (context, snapshot) {
      if (snapshot.hasError) {
        return _RouteStatus(
          child: TextButton(
            onPressed: () =>
                setState(() => post = widget.gateway.post(widget.id)),
            child: const Text('Chưa tải được bài. Thử lại'),
          ),
        );
      }
      final current = snapshot.data;
      if (current == null) {
        return const _RouteStatus(child: CircularProgressIndicator());
      }
      if (current.author['id'] != widget.viewerId) {
        return const _RouteStatus(child: Text('Bạn không thể sửa bài này.'));
      }
      return EditPostScreen(post: current, gateway: widget.gateway);
    },
  );
}

class _CollectionListRoute extends StatefulWidget {
  const _CollectionListRoute({
    required this.repository,
    required this.open,
    required this.onLogin,
  });
  final SocialRepository repository;
  final Future<void> Function(CollectionSummary) open;
  final VoidCallback onLogin;

  @override
  State<_CollectionListRoute> createState() => _CollectionListRouteState();
}

class _CollectionListRouteState extends State<_CollectionListRoute> {
  late final controller = CollectionListController(widget.repository);

  @override
  Widget build(BuildContext context) => CollectionListScreen(
    controller: controller,
    onAuthRequired: widget.onLogin,
    onOpenCollection: (item) async {
      await widget.open(item);
      if (mounted) await controller.load();
    },
  );

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }
}

class _CollectionRoute extends StatefulWidget {
  const _CollectionRoute({
    super.key,
    required this.load,
    required this.repository,
    required this.onLogin,
    required this.onOpenPost,
  });
  final Future<CollectionSummary?> Function() load;
  final SocialRepository repository;
  final VoidCallback onLogin;
  final ValueChanged<String> onOpenPost;

  @override
  State<_CollectionRoute> createState() => _CollectionRouteState();
}

class _CollectionRouteState extends State<_CollectionRoute> {
  CollectionDetailController? _controller;
  late Future<CollectionSummary?> pending = widget.load();

  @override
  Widget build(BuildContext context) => FutureBuilder<CollectionSummary?>(
    future: pending,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done) {
        return const _RouteStatus(child: CircularProgressIndicator());
      }
      if (snapshot.hasError) {
        return _RouteStatus(
          child: TextButton(
            onPressed: () => setState(() => pending = widget.load()),
            child: const Text('Chưa tải được bộ sưu tập. Thử lại'),
          ),
        );
      }
      final item = snapshot.data;
      if (item == null) {
        return const _RouteStatus(child: Text('Bộ sưu tập không khả dụng.'));
      }
      return CollectionDetailScreen(
        controller: _controller ??= CollectionDetailController(
          repository: widget.repository,
          collection: item,
        ),
        onDeleted: () => Navigator.of(context).pop(),
        onAuthRequired: widget.onLogin,
        onOpenPost: (post) => widget.onOpenPost(post.postId),
      );
    },
  );

  @override
  void dispose() {
    _controller?.dispose();
    super.dispose();
  }
}

class _RouteStatus extends StatelessWidget {
  const _RouteStatus({required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: const BrandHeader(),
    body: Center(child: child),
  );
}
