import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../core/result/result.dart';
import '../core/transport/graphql_transport.dart';
import '../repositories/content_repository.dart';
import 'auth/session_controller.dart';
import 'content/feed_screen.dart';
import 'content/compose_screen.dart';
import 'content/post_detail_screen.dart';
import 'discovery/search_repository.dart';
import 'discovery/search_screen.dart';
import 'discovery/explore.dart';
import 'notifications/notification_screen.dart';
import 'profile/profile_controller.dart';
import 'profile/profile_repository.dart';
import 'profile/profile_screen.dart';
import 'social/collection_detail_screen.dart';
import 'social/collection_list_screen.dart';
import 'social/like_button.dart';
import 'social/save_button.dart';
import 'social/social_models.dart';
import 'social/social_repository.dart';
import 'taste/taste_editor_screen.dart';
import 'taste/taste_events.dart';
import 'taste/taste_session_controller.dart';

class AppHome extends StatelessWidget {
  const AppHome({
    super.key,
    required this.transport,
    required this.gateway,
    required this.session,
    required this.logout,
    this.assistantTransport,
    this.tasteSession,
    this.tasteTracker,
  });
  final GraphQLTransport transport;
  final GraphQLTransport? assistantTransport;
  final GraphQLContentRepository gateway;
  final SessionController session;
  final VoidCallback logout;
  final TasteSessionController? tasteSession;
  final TasteEventTracker? tasteTracker;

  @override
  Widget build(BuildContext context) {
    final uid = session.userId;
    final repo = SocialRepository(transport);
    final nav = Navigator.of(context);
    void login() => context.go('/login');
    Future<void> page(Widget child) async {
      await nav.push(MaterialPageRoute<void>(builder: (_) => child));
    }

    late final Widget Function(PostData) actions;
    Future<bool?> openPost(String id) {
      return nav.push<bool>(
        MaterialPageRoute<bool>(
          builder: (_) => PostDetailScreen(
            id: id,
            gateway: gateway,
            viewerId: uid,
            actions: actions,
            tasteSession: tasteSession,
            tasteTracker: tasteTracker,
          ),
        ),
      );
    }

    Future<void> openTasteEditor() async {
      final ts = tasteSession;
      if (ts == null || uid == null) return;
      await nav.push<void>(
        MaterialPageRoute<void>(builder: (_) => TasteEditorScreen(session: ts)),
      );
    }

    Future<void> profile(String id) async {
      final controller = ProfileController(
        ProfileRepository(transport),
        userId: id,
      );
      await page(
        ProfileScreen(
          controller: controller,
          isOwner: uid == id,
          onOpenPost: (postId) => openPost(postId),
          onOpenTasteProfile: uid == id && tasteSession != null
              ? openTasteEditor
              : null,
        ),
      );
      controller.dispose();
    }

    Future<void> collection(CollectionSummary item) async {
      final controller = CollectionDetailController(
        repository: repo,
        collection: item,
      );
      await page(
        CollectionDetailScreen(
          controller: controller,
          onDeleted: () => nav.pop(),
          onAuthRequired: login,
          onOpenPost: (p) => openPost(p.postId),
        ),
      );
      controller.dispose();
    }

    Future<void> collections() async {
      final controller = CollectionListController(repo);
      await page(
        CollectionListScreen(
          controller: controller,
          onAuthRequired: login,
          onOpenCollection: (item) async {
            await collection(item);
            if (context.mounted) await controller.load();
          },
        ),
      );
      controller.dispose();
    }

    actions = (post) => PostActions(
      key: ObjectKey(post),
      post: post,
      repo: repo,
      login: login,
      requiresLogin: uid == null,
      openAuthor: () => profile(post.author['id'] as String),
      openSaved: (id) async {
        final r = await repo.findCollection(id);
        if (!context.mounted) return;
        if (r is Success<CollectionSummary?> && r.value != null) {
          await collection(r.value!);
        } else {
          await collections();
        }
      },
    );
    return ContentHome(
      key: ValueKey(uid),
      gateway: gateway,
      session: session,
      viewerId: uid,
      openPost: openPost,
      actions: actions,
      tasteSession: tasteSession,
      tasteTracker: tasteTracker,
      headerActions: [
        IconButton(
          tooltip: 'Tìm kiếm',
          icon: const Icon(Icons.search),
          onPressed: () => page(
            DiscoverySearchScreen(
              repository: DiscoverySearchRepository(transport),
              onOpenPost: (id) => openPost(id),
              tasteSession: tasteSession,
              tasteTracker: tasteTracker,
            ),
          ),
        ),
        IconButton(
          tooltip: 'Khám phá',
          icon: const Icon(Icons.explore_outlined),
          onPressed: () => page(
            Explore(
              transport: transport,
              assistantTransport: assistantTransport,
              loggedIn: uid != null,
              login: login,
              tasteSession: tasteSession,
              tasteTracker: tasteTracker,
              onDraft: (draft) => nav.push(
                MaterialPageRoute<Object?>(
                  builder: (_) => ComposeScreen(gateway: gateway, draft: draft),
                ),
              ),
              onOpenPost: (id) => openPost(id),
            ),
          ),
        ),
        if (uid != null)
          IconButton(
            tooltip: 'Thông báo',
            icon: const Icon(Icons.notifications_outlined),
            onPressed: () => page(
              NotificationScreen(
                api: transport,
                onOpen: (target, id) async {
                  if (target == NotificationTarget.post) {
                    await openPost(id);
                  } else {
                    await profile(id);
                  }
                  return true;
                },
              ),
            ),
          ),
        if (uid == null)
          TextButton(onPressed: login, child: const Text('Đăng nhập'))
        else ...[
          PopupMenuButton<String>(
            tooltip: 'Tài khoản',
            icon: const Icon(Icons.account_circle_outlined),
            onSelected: (choice) {
              if (choice == 'collections') {
                collections();
              } else if (choice == 'profile') {
                profile(uid);
              } else {
                logout();
              }
            },
            itemBuilder: (_) => [
              PopupMenuItem(
                value: 'profile',
                child: Text('Hồ sơ · ${session.displayName ?? ''}'),
              ),
              const PopupMenuItem(
                value: 'collections',
                child: Text('Bộ sưu tập'),
              ),
              const PopupMenuItem(value: 'logout', child: Text('Đăng xuất')),
            ],
          ),
        ],
      ],
    );
  }
}

class PostActions extends StatefulWidget {
  const PostActions({
    super.key,
    required this.post,
    required this.repo,
    required this.login,
    required this.openSaved,
    required this.openAuthor,
    this.requiresLogin = false,
  });
  final PostData post;
  final SocialRepository repo;
  final VoidCallback login, openAuthor;
  final ValueChanged<String> openSaved;
  final bool requiresLogin;
  @override
  State<PostActions> createState() => _PostActionsState();
}

class _PostActionsState extends State<PostActions> {
  late final like = LikeController(
    repository: widget.repo,
    postId: widget.post.id,
    initialLiked: widget.post.json['isLikedByViewer'] == true,
    initialLikeCount: widget.post.json['likeCount'] as int,
  );
  late final save = SaveController(
    repository: widget.repo,
    postId: widget.post.id,
    initialSaved: widget.post.json['isSavedByViewer'] == true,
  );
  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 4,
    runSpacing: 4,
    crossAxisAlignment: WrapCrossAlignment.center,
    children: [
      LikeButton(
        controller: like,
        onAuthRequired: widget.login,
        requiresLogin: widget.requiresLogin,
      ),
      SaveButton(
        controller: save,
        onAuthRequired: widget.login,
        onViewCollection: widget.openSaved,
        requiresLogin: widget.requiresLogin,
      ),
      if (widget.post.author['id'] is String)
        TextButton.icon(
          onPressed: widget.openAuthor,
          icon: const Icon(Icons.person_outline_rounded, size: 18),
          label: const Text('Xem tác giả'),
        ),
    ],
  );
  @override
  void dispose() {
    like.dispose();
    save.dispose();
    super.dispose();
  }
}
