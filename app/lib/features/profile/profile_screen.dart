import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import 'profile_controller.dart';
import 'profile_repository.dart';

final class ProfileScreen extends StatefulWidget {
  const ProfileScreen({
    required this.controller,
    required this.isOwner,
    this.onOpenPost,
    this.onOpenTasteProfile,
    this.onOpenCollections,
    super.key,
  });
  static const routeName = '/profiles/:id';
  final ProfileController controller;
  final bool isOwner;
  final ValueChanged<String>? onOpenPost;
  final VoidCallback? onOpenTasteProfile;
  final VoidCallback? onOpenCollections;

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

final class _ProfileScreenState extends State<ProfileScreen> {
  @override
  void initState() {
    super.initState();
    widget.controller.load();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.controller,
    builder: (context, _) {
      final controller = widget.controller;
      if (controller.loading) {
        return const Scaffold(body: Center(child: CircularProgressIndicator()));
      }
      if (controller.failure != null) {
        if (controller.failure!.kind == FailureKind.serviceUnavailable) {
          return Scaffold(
            appBar: AppBar(title: const Text('Hồ sơ')),
            body: Center(
              child: Padding(
                padding: const EdgeInsets.all(AppTokens.space16),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 480),
                  child: ServiceUnavailableBanner(onRetry: controller.load),
                ),
              ),
            ),
          );
        }
        return Scaffold(
          appBar: AppBar(title: const Text('Hồ sơ')),
          body: Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  controller.failure!.kind == FailureKind.notFound
                      ? 'Nội dung này không còn khả dụng.'
                      : 'Không thể tải hồ sơ.',
                ),
                TextButton(
                  onPressed: controller.load,
                  child: const Text('Thử lại'),
                ),
              ],
            ),
          ),
        );
      }
      final profile = controller.profile;
      if (profile == null) {
        return const Scaffold(body: Center(child: CircularProgressIndicator()));
      }
      return DefaultTabController(
        length: widget.isOwner ? 2 : 1,
        child: Scaffold(
          appBar: AppBar(title: const Text('Hồ sơ')),
          body: NestedScrollView(
            headerSliverBuilder: (context, _) => [
              SliverToBoxAdapter(child: _header(context, profile)),
              SliverPersistentHeader(
                pinned: true,
                delegate: _ProfileTabBarDelegate(
                  TabBar(
                    tabs: [
                      const Tab(text: 'Bài viết'),
                      if (widget.isOwner) const Tab(text: 'Đã lưu'),
                    ],
                  ),
                ),
              ),
            ],
            body: TabBarView(
              children: [
                _posts(controller),
                if (widget.isOwner) _savedTab(context),
              ],
            ),
          ),
        ),
      );
    },
  );

  Widget _savedTab(BuildContext context) {
    final openCollections = widget.onOpenCollections;
    if (openCollections == null) {
      return const Center(child: Text('Bộ sưu tập'));
    }
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(AppTokens.space16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('Bộ sưu tập đã lưu'),
            const SizedBox(height: AppTokens.space12),
            FilledButton.icon(
              onPressed: openCollections,
              icon: const Icon(Icons.bookmarks_outlined),
              label: const Text('Mở bộ sưu tập'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _header(BuildContext context, Profile profile) {
    final name = profile.displayName?.trim();
    final shownName = name == null || name.isEmpty ? 'Chưa đặt tên' : name;
    final avatar = profile.avatarUrl;
    final statItems = <Widget>[
      if (profile.postCount != null)
        _MobileStatCell(count: profile.postCount!, label: 'bài viết'),
      if (profile.followerCount != null)
        _MobileStatCell(count: profile.followerCount!, label: 'người theo dõi'),
      if (profile.followingCount != null)
        _MobileStatCell(count: profile.followingCount!, label: 'đang theo dõi'),
    ];
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 12,
            runSpacing: 12,
            crossAxisAlignment: WrapCrossAlignment.center,
            alignment: WrapAlignment.spaceBetween,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  CircleAvatar(
                    radius: 28,
                    backgroundImage: avatar != null && avatar.isNotEmpty
                        ? NetworkImage(avatar)
                        : null,
                    child: avatar == null || avatar.isEmpty
                        ? Text(shownName.characters.first.toUpperCase())
                        : null,
                  ),
                  const SizedBox(width: 12),
                  Flexible(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          shownName,
                          style: Theme.of(context).textTheme.titleLarge,
                        ),
                        if (profile.bio != null &&
                            (widget.isOwner ||
                                profile.visibleFields.contains('bio')))
                          Text(profile.bio!),
                      ],
                    ),
                  ),
                ],
              ),
              if (widget.isOwner)
                const OutlinedButton(onPressed: null, child: Text('Sửa hồ sơ'))
              else
                FilledButton(
                  onPressed: () => ScaffoldMessenger.of(context)
                      .showSnackBar(const SnackBar(content: Text('Sắp có'))),
                  child: const Text('Theo dõi'),
                ),
            ],
          ),
          if (widget.isOwner && widget.onOpenTasteProfile != null) ...[
            const SizedBox(height: AppTokens.space12),
            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size(0, AppTokens.minTouch),
                  alignment: Alignment.centerLeft,
                ),
                onPressed: widget.onOpenTasteProfile,
                icon: const Icon(Icons.tune_rounded, size: 18),
                label: const Text('Khẩu vị của tôi'),
              ),
            ),
          ],
          if (statItems.isNotEmpty) ...[
            const SizedBox(height: AppTokens.space12),
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppTokens.space8,
                vertical: AppTokens.space12,
              ),
              decoration: BoxDecoration(
                color: AppTokens.surface,
                borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                border: Border.all(color: AppTokens.border),
              ),
              child: Wrap(
                alignment: WrapAlignment.spaceEvenly,
                spacing: AppTokens.space12,
                runSpacing: AppTokens.space8,
                children: statItems,
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _posts(ProfileController controller) {
    if (controller.loadingMore && controller.posts.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    if (controller.postsFailure != null && controller.posts.isEmpty) {
      if (controller.postsFailure!.kind == FailureKind.serviceUnavailable) {
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(AppTokens.space16),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: ServiceUnavailableBanner(
                onRetry: () => controller.loadMore(first: true),
              ),
            ),
          ),
        );
      }
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              controller.postsFailure!.kind == FailureKind.notFound
                  ? 'Nội dung này không còn khả dụng.'
                  : 'Không thể tải bài viết.',
            ),
            TextButton(
              onPressed: () => controller.loadMore(first: true),
              child: const Text('Thử lại'),
            ),
          ],
        ),
      );
    }
    if (controller.posts.isEmpty) {
      return Center(
        child: Text(
          widget.isOwner ? 'Bạn chưa đăng bài nào' : 'Chưa có bài viết',
        ),
      );
    }
    return NotificationListener<ScrollNotification>(
      onNotification: (notification) {
        if (notification.metrics.extentAfter < 250 &&
            widget.controller.postsFailure == null) {
          widget.controller.loadMore();
        }
        return false;
      },
      child: ListView.builder(
        itemCount:
            controller.posts.length +
            (controller.hasMore || controller.postsFailure != null ? 1 : 0),
        itemBuilder: (context, index) {
          if (index == controller.posts.length) {
            if (controller.postsFailure != null) {
              if (controller.postsFailure!.kind ==
                  FailureKind.serviceUnavailable) {
                return Padding(
                  padding: const EdgeInsets.all(AppTokens.space12),
                  child: ServiceUnavailableBanner(onRetry: controller.loadMore),
                );
              }
              return TextButton(
                onPressed: controller.loadMore,
                child: const Text('Thử lại'),
              );
            }
            return const Center(child: CircularProgressIndicator());
          }
          final post = controller.posts[index];
          return Card(
            child: ListTile(
              onTap: widget.onOpenPost == null
                  ? null
                  : () => widget.onOpenPost!(post.id),
              title: Text(post.caption ?? 'Bài viết'),
              subtitle: Text(
                '${post.likeCount} lượt thích · ${post.commentCount} bình luận',
              ),
            ),
          );
        },
      ),
    );
  }
}

final class _ProfileTabBarDelegate extends SliverPersistentHeaderDelegate {
  const _ProfileTabBarDelegate(this.tabBar);

  final TabBar tabBar;

  @override
  double get minExtent => tabBar.preferredSize.height;

  @override
  double get maxExtent => tabBar.preferredSize.height;

  @override
  Widget build(
    BuildContext context,
    double shrinkOffset,
    bool overlapsContent,
  ) {
    return ColoredBox(
      color: Theme.of(context).scaffoldBackgroundColor,
      child: tabBar,
    );
  }

  @override
  bool shouldRebuild(covariant _ProfileTabBarDelegate oldDelegate) =>
      oldDelegate.tabBar != tabBar;
}

class _MobileStatCell extends StatelessWidget {
  const _MobileStatCell({required this.count, required this.label});
  final int count;
  final String label;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: AppTokens.space4),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          '$count',
          style: const TextStyle(
            fontFamily: AppTokens.headingFont,
            fontSize: 20,
            fontWeight: FontWeight.w700,
            color: AppTokens.ink,
          ),
        ),
        const SizedBox(height: 2),
        Text(
          label,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          textAlign: TextAlign.center,
          style: const TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: AppTokens.muted,
          ),
        ),
      ],
    ),
  );
}
