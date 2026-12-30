import 'package:flutter/material.dart' hide Page;
import 'package:go_router/go_router.dart';

import '../../core/result/page.dart';
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../core/transport/graphql_transport.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/editorial_motion.dart';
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

String webLoginLocation(String path, {bool forPostAction = false}) => Uri(
  path: '/login',
  queryParameters: {'returnTo': path, if (forPostAction) 'reason': 'post'},
).toString();

const _sideMenuMinWidth = 820.0;

class WebContent {
  WebContent({
    required this.gateway,
    required this.transport,
    required this.session,
    required this.logout,
    this.assistantTransport,
  }) : profiles = ProfileRepository(transport),
       search = DiscoverySearchRepository(transport);

  final ContentGateway gateway;
  final GraphQLTransport transport;
  final GraphQLTransport? assistantTransport;
  final SessionController session;
  final Future<void> Function(BuildContext) logout;
  SocialRepository? _social;
  String? _socialUserId;

  SocialRepository get social {
    final userId = session.userId;
    if (_socialUserId != userId) {
      _socialUserId = userId;
      _social = null;
    }
    return _social ??= SocialRepository(transport);
  }

  final ProfileRepository profiles;
  final DiscoverySearchRepository search;
  final _profileEditor = GlobalKey<WebProfileEditorState>();
  int _ownProfileRevision = 0;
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
    onRestaurantSearch: (query) =>
        context.push<void>(_searchLocation(query, 'RESTAURANT')),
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

  void _login(BuildContext context, {bool forPostAction = false}) {
    final uri = GoRouterState.of(context).uri;
    context.go(webLoginLocation(uri.toString(), forPostAction: forPostAction));
  }

  Widget _actions(BuildContext context, PostData post) => PostActions(
    key: ValueKey((post, social)),
    post: post,
    repo: social,
    login: () => _login(context, forPostAction: true),
    requiresLogin: session.userId == null,
    openAuthor: () => context.push<void>(_profile(post.author['id'] as String)),
    openSaved: (id) => context.push<void>(_collection(id)),
  );

  RouteBase get routes => ShellRoute(
    builder: (context, state, child) => ListenableBuilder(
      listenable: session,
      builder: (context, _) => BrandHomeAction(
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
        actions: _headerActions(context, state.uri),
        child: _WebLayout(path: state.uri.path, session: session, child: child),
      ),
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
                key: ValueKey((
                  id,
                  session.userId == id ? _ownProfileRevision : 0,
                )),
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
              final media = gateway;
              return WebProfileEditor(
                key: _profileEditor,
                load: () async {
                  final result = await profiles.ownProfile();
                  return result is Success<Profile> ? result.value : null;
                },
                saveProfile: profiles.updateProfile,
                saveVisibility: profiles.updateVisibility,
                onSaved: () => _ownProfileRevision++,
                loadAvatar: media is GraphQLContentRepository
                    ? media.readAvatar
                    : null,
                uploadAvatar: media is GraphQLContentRepository
                    ? (bytes, name) async {
                        final uploaded = await media.uploadAvatar(bytes, name);
                        return uploaded['uploadId'] as String;
                      }
                    : null,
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
              autofocus: state.uri.queryParameters['q']?.isNotEmpty != true,
              imageUri: gateway.imageUri,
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

  Widget _accountPopup(BuildContext context, {bool avatarStyle = false}) {
    final String initial = (session.displayName?.trim().isNotEmpty == true)
        ? session.displayName!.trim().characters.first.toUpperCase()
        : 'U';
    return PopupMenuButton<String>(
      tooltip: 'Tài khoản',
      onSelected: (item) {
        switch (item) {
          case 'profile':
            final id = session.userId;
            if (id != null) context.push<void>(_profile(id));
          case 'edit':
            context.push<void>('/me/edit');
          case 'logout':
            logout(context);
        }
      },
      itemBuilder: (_) => const [
        PopupMenuItem(value: 'profile', child: Text('Hồ sơ của tôi')),
        PopupMenuItem(value: 'edit', child: Text('Chỉnh sửa hồ sơ')),
        PopupMenuItem(value: 'logout', child: Text('Đăng xuất')),
      ],
      child: avatarStyle
          ? Padding(
              padding: const EdgeInsets.all(4),
              child: CircleAvatar(
                radius: 18,
                backgroundColor: AppTokens.brandSoft,
                child: Text(
                  initial,
                  style: const TextStyle(
                    fontFamily: AppTokens.headingFont,
                    fontSize: 15,
                    fontWeight: FontWeight.w700,
                    color: AppTokens.brand,
                  ),
                ),
              ),
            )
          : null,
    );
  }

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
      onOpenSearch: () => context.push<void>('/search'),
      actions: (post) => _actions(context, post),
      showCreateAction: false,
      desktopRightActions: _accountActions(
        context,
        GoRouterState.of(context).uri,
      ),
      rightRailBuilder: (context, posts) => _FeedDiscoveryRail(
        posts: posts,
        resolveImageUri: gateway.imageUri,
        onOpenRandom: () => context.push<void>('/random'),
        onOpenPost: (id) => context.push<void>(_post(id)),
      ),
    ),
  );

  List<Widget> _headerActions(BuildContext context, Uri uri) => [
    Builder(
      builder: (context) => BrandShellScope.hasDesktopSidebar(context)
          ? const SizedBox.shrink()
          : IconButton(
              tooltip: 'Tìm kiếm',
              icon: const Icon(Icons.search_rounded),
              onPressed: () => context.push<void>('/search'),
            ),
    ),
    ..._accountActions(context, uri),
  ];

  List<Widget> _accountActions(BuildContext context, Uri uri) => [
    if (session.userId != null)
      NotificationDropdown(
        key: ValueKey(session.userId),
        api: transport,
        onViewAll: () => context.push<void>('/notifications'),
      ),
    if (session.userId == null)
      TextButton(
        onPressed: () => context.go(webLoginLocation(uri.toString())),
        child: const Text('Đăng nhập'),
      )
    else
      _accountPopup(context, avatarStyle: true),
  ];

  Future<CollectionSummary?> _findCollection(String id) async {
    return switch (await social.findCollection(id)) {
      Success(:final value) => value,
      Failure(:final failure) => throw ContentFailure(failure),
    };
  }

  Future<Result<Page<ProfilePost>>> _ownPosts(PageRequest request) async {
    try {
      final page = await gateway.myPosts(after: request.after);
      return Result.success(
        Page(
          items: page.posts.map((post) {
            final String? firstImage = post.images.isNotEmpty
                ? post.images.first['url'] as String?
                : null;
            return ProfilePost(
              id: post.id,
              title: post.dishName,
              caption: post.caption,
              imageUrl: firstImage,
              restaurantName:
                  (post.json['restaurant'] as Map<String, Object?>?)?['name']
                      as String?,
              likeCount: post.json['likeCount'] as int? ?? 0,
              commentCount: 0,
            );
          }),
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

/// Editorial Right Discovery Rail matching Option A mockup:
/// 1) Warm gradient "Hôm nay ăn gì?" quick spin card
/// 2) "Đang được yêu thích" popular dishes card with real food thumbnails
class _FeedDiscoveryRail extends StatelessWidget {
  const _FeedDiscoveryRail({
    required this.posts,
    required this.resolveImageUri,
    required this.onOpenRandom,
    required this.onOpenPost,
  });

  final List<PostData> posts;
  final Uri Function(String) resolveImageUri;
  final VoidCallback onOpenRandom;
  final ValueChanged<String> onOpenPost;

  @override
  Widget build(BuildContext context) {
    final List<PostData> popular = <PostData>[...posts]
      ..sort((a, b) {
        final int la = a.json['likeCount'] as int? ?? 0;
        final int lb = b.json['likeCount'] as int? ?? 0;
        return lb.compareTo(la);
      });
    final List<PostData> topThree = popular.take(3).toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        // 1. Warm Gradient Quick Spin Card (DOC 6.3-B imageWarm gradient)
        Container(
          padding: const EdgeInsets.all(AppTokens.space16),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppTokens.panelRadius),
            gradient: const LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: <Color>[AppTokens.imageWarmStart, AppTokens.imageWarmEnd],
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(
                'Gợi ý nhanh',
                style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w600,
                  color: AppTokens.surface.withValues(alpha: 0.9),
                ),
              ),
              const SizedBox(height: 4),
              const Text(
                'Hôm nay ăn gì?',
                style: TextStyle(
                  fontFamily: AppTokens.headingFont,
                  fontSize: 22,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -0.3,
                  color: AppTokens.surface,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                'Quay ngẫu nhiên 1 món ngon từ cộng đồng Hà Nội.',
                style: TextStyle(
                  fontSize: 13.5,
                  height: 1.45,
                  color: AppTokens.surface.withValues(alpha: 0.92),
                ),
              ),
              const SizedBox(height: AppTokens.space16),
              SizedBox(
                width: double.infinity,
                height: 44,
                child: FilledButton(
                  onPressed: onOpenRandom,
                  style: FilledButton.styleFrom(
                    backgroundColor: AppTokens.surface,
                    foregroundColor: AppTokens.brand,
                    elevation: 0,
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(
                        AppTokens.controlRadius,
                      ),
                    ),
                  ),
                  child: const Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: <Widget>[
                      Icon(Icons.casino_outlined, size: 18),
                      SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          'Quay món ngay',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
        if (topThree.isNotEmpty) ...<Widget>[
          const SizedBox(height: AppTokens.space16),
          // 2. Popular Dishes Card with real food thumbnails
          Material(
            color: AppTokens.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AppTokens.panelRadius),
              side: const BorderSide(color: AppTokens.border),
            ),
            clipBehavior: Clip.antiAlias,
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.space16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  const Row(
                    children: <Widget>[
                      Icon(
                        Icons.local_fire_department_outlined,
                        size: 19,
                        color: AppTokens.brand,
                      ),
                      SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          'Đang được yêu thích',
                          style: TextStyle(
                            fontFamily: AppTokens.headingFont,
                            fontSize: 17.5,
                            fontWeight: FontWeight.w700,
                            color: AppTokens.ink,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: AppTokens.space12),
                  for (final (i, post) in topThree.indexed) ...<Widget>[
                    if (i > 0)
                      const Divider(height: 12, color: AppTokens.border),
                    _TrendingDishRow(
                      post: post,
                      resolveImageUri: resolveImageUri,
                      onTap: () => onOpenPost(post.id),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _TrendingDishRow extends StatelessWidget {
  const _TrendingDishRow({
    required this.post,
    required this.resolveImageUri,
    required this.onTap,
  });

  final PostData post;
  final Uri Function(String) resolveImageUri;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final Object? rawRest = post.json['restaurant'];
    final String place = rawRest is Map<String, Object?>
        ? (rawRest['name'] as String?)?.trim() ?? ''
        : '';
    final int likes = post.json['likeCount'] as int? ?? 0;
    final String sub = <String>[
      if (place.isNotEmpty) place else 'Tự nấu',
      '$likes lượt thích',
    ].join(' · ');
    final String? rawImg = post.images.isNotEmpty
        ? post.images.first['url'] as String?
        : null;
    final String imgUrl = (rawImg != null && rawImg.isNotEmpty)
        ? resolveImageUri(rawImg).toString()
        : '';

    return InkWell(
      borderRadius: BorderRadius.circular(AppTokens.innerRadius),
      hoverColor: AppTokens.canvasWarm,
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 2),
        child: Row(
          children: <Widget>[
            ClipRRect(
              borderRadius: BorderRadius.circular(AppTokens.innerRadius),
              child: SizedBox(
                width: 46,
                height: 46,
                child: imgUrl.isEmpty
                    ? const ColoredBox(
                        color: AppTokens.canvasWarm,
                        child: Icon(
                          Icons.ramen_dining_outlined,
                          size: 20,
                          color: AppTokens.brand,
                        ),
                      )
                    : Image.network(
                        imgUrl,
                        fit: BoxFit.cover,
                        errorBuilder: (_, _, _) => const ColoredBox(
                          color: AppTokens.canvasWarm,
                          child: Icon(
                            Icons.ramen_dining_outlined,
                            size: 20,
                            color: AppTokens.brand,
                          ),
                        ),
                      ),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    post.dishName,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      color: AppTokens.ink,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    sub,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 12.5,
                      color: AppTokens.muted,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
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
    final goHome = BrandHomeAction.of(context);
    return LayoutBuilder(
      builder: (context, constraints) {
        final showMenu = constraints.maxWidth >= _sideMenuMinWidth;
        final wide = constraints.maxWidth >= 1200;
        final bool isExplore =
            path == '/explore' ||
            path == '/trending' ||
            path == '/nearby' ||
            path == '/random' ||
            path == '/assistant' ||
            path == '/notifications';
        if (!showMenu) {
          final id = session.userId;
          final selected = path.startsWith('/profiles/') || path == '/me/edit'
              ? 4
              : path.startsWith('/collections')
              ? 3
              : path == '/posts/new'
              ? 2
              : isExplore
              ? 1
              : 0;
          final routes = [
            '/',
            '/explore',
            '/posts/new',
            '/collections',
            id == null ? '/me/edit' : WebContent._profile(id),
          ];
          return Column(
            children: [
              Expanded(child: child),
              NavigationBar(
                height: 64,
                selectedIndex: selected,
                labelBehavior:
                    NavigationDestinationLabelBehavior.onlyShowSelected,
                onDestinationSelected: (index) => context.go(routes[index]),
                destinations: const [
                  NavigationDestination(
                    icon: Icon(Icons.home_outlined),
                    label: 'Bảng tin',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.explore_outlined),
                    label: 'Khám phá',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.add_circle_outline),
                    label: 'Tạo bài',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.bookmark_border),
                    label: 'Bộ sưu tập',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.person_outline),
                    label: 'Hồ sơ',
                  ),
                ],
              ),
            ],
          );
        }
        final bool isFeed =
            path == '/' || (path.startsWith('/posts/') && path != '/posts/new');

        return BrandShellScope(
          hasSidebar: showMenu,
          child: Row(
            children: [
              if (showMenu)
                Material(
                  color: AppTokens.surface,
                  child: SizedBox(
                    width: wide ? 226 : 200,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        // Brand mark pinned at top of Desktop sidebar
                        Padding(
                          padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: Tooltip(
                              message: goHome != null ? 'Tải lại bảng tin' : '',
                              child: InkWell(
                                borderRadius: BorderRadius.circular(
                                  AppTokens.controlRadius,
                                ),
                                onTap: goHome,
                                child: const Padding(
                                  padding: EdgeInsets.symmetric(
                                    horizontal: 4,
                                    vertical: 6,
                                  ),
                                  child: Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: <Widget>[
                                      EditorialBrandMark(size: 30),
                                      SizedBox(width: 9),
                                      Flexible(
                                        child: Text(
                                          'ToMateTo',
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontFamily: AppTokens.headingFont,
                                            fontSize: 22,
                                            fontWeight: FontWeight.w700,
                                            letterSpacing: -0.4,
                                            color: AppTokens.brand,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                          ),
                        ),
                        Expanded(
                          child: ScrollConfiguration(
                            behavior: ScrollConfiguration.of(context)
                                .copyWith(scrollbars: false),
                            child: ListView(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppTokens.space12,
                                vertical: AppTokens.space4,
                              ),
                              children: [
                                _EditorialSideItem(
                                  icon: Icons.home_outlined,
                                  activeIcon: Icons.home_rounded,
                                  label: 'Bảng tin',
                                  selected: isFeed,
                                  onTap: () => context.go('/'),
                                ),
                                const SizedBox(height: 4),
                                _EditorialSideItem(
                                  icon: Icons.explore_outlined,
                                  activeIcon: Icons.explore_rounded,
                                  label: 'Khám phá',
                                  tooltip: 'Khám phá',
                                  selected: isExplore,
                                  onTap: () => context.push<void>('/explore'),
                                ),
                                const SizedBox(height: 4),
                                _EditorialSideItem(
                                  icon: Icons.search_rounded,
                                  activeIcon: Icons.search_rounded,
                                  label: 'Tìm kiếm',
                                  tooltip: path == '/' ? null : 'Tìm kiếm',
                                  selected: path == '/search',
                                  onTap: () => context.push<void>('/search'),
                                ),
                                const SizedBox(height: 4),
                                _EditorialSideItem(
                                  icon: Icons.bookmark_border_rounded,
                                  activeIcon: Icons.bookmark_rounded,
                                  label: 'Bộ sưu tập',
                                  selected: path.startsWith('/collections'),
                                  onTap: () => context.go('/collections'),
                                ),
                                const SizedBox(height: AppTokens.space16),
                                SizedBox(
                                  height: 44,
                                  child: FilledButton(
                                    onPressed: () => context.go('/posts/new'),
                                    style: FilledButton.styleFrom(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 12,
                                      ),
                                    ),
                                    child: const Row(
                                      mainAxisAlignment:
                                          MainAxisAlignment.center,
                                      children: <Widget>[
                                        Icon(Icons.add_rounded, size: 19),
                                        SizedBox(width: 6),
                                        Flexible(
                                          child: Text(
                                            'Tạo bài mới',
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              if (showMenu)
                const VerticalDivider(width: 1, color: AppTokens.border),
              Expanded(key: const ValueKey('web-content'), child: child),
            ],
          ),
        );
      },
    );
  }
}

/// Custom sidebar navigation button (deliberately not a `ListTile` so desktop
/// navigation preserves strict layout/widget contracts while matching Option A).
class _EditorialSideItem extends StatelessWidget {
  const _EditorialSideItem({
    required this.icon,
    required this.activeIcon,
    required this.label,
    required this.selected,
    required this.onTap,
    this.tooltip,
  });

  final IconData icon;
  final IconData activeIcon;
  final String label;
  final bool selected;
  final VoidCallback onTap;
  final String? tooltip;

  @override
  Widget build(BuildContext context) {
    final Widget item = Material(
      color: selected ? AppTokens.brandSoft : Colors.transparent,
      borderRadius: BorderRadius.circular(AppTokens.controlRadius),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        hoverColor: selected ? AppTokens.brandSoft : AppTokens.canvasWarm,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: AppTokens.minTouch),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            child: Row(
              children: <Widget>[
                Icon(
                  selected ? activeIcon : icon,
                  size: 20,
                  color: selected ? AppTokens.brand : AppTokens.muted,
                ),
                const SizedBox(width: 11),
                Expanded(
                  child: Text(
                    label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTokens.bodyFont,
                      fontSize: 14.5,
                      fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
                      color: selected ? AppTokens.brand : AppTokens.ink,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    if (tooltip == null) return item;
    return Tooltip(message: tooltip!, child: item);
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
  Widget build(BuildContext context) {
    final media = widget.route.gateway;
    return WebProfileScreen(
      controller: controller,
      viewerId: widget.viewerId,
      sessionName: widget.sessionName,
      imageUri: widget.route.gateway.imageUri,
      loadOwnAvatar: media is GraphQLContentRepository
          ? media.readAvatar
          : null,
      onOpenPost: widget.route.onOpenPost,
      onCreate: widget.route.onCreate,
      onEdit: widget.route.onEdit,
      onCollections: widget.route.onCollections,
      onLogin: widget.route.onLogin,
    );
  }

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
