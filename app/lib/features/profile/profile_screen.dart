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
    super.key,
  });
  static const routeName = '/profiles/:id';
  final ProfileController controller;
  final bool isOwner;
  final ValueChanged<String>? onOpenPost;
  final VoidCallback? onOpenTasteProfile;

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

final class _ProfileScreenState extends State<ProfileScreen> {
  final ScrollController _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    _scroll.addListener(_onScroll);
    widget.controller.load();
  }

  void _onScroll() {
    if (_scroll.position.extentAfter < 250 &&
        widget.controller.postsFailure == null) {
      widget.controller.loadMore();
    }
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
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
          body: Column(
            children: [
              _header(context, profile),
              TabBar(
                tabs: [
                  const Tab(text: 'Bài viết'),
                  if (widget.isOwner) const Tab(text: 'Đã lưu'),
                ],
              ),
              Expanded(
                child: TabBarView(
                  children: [
                    _posts(controller),
                    if (widget.isOwner) const Center(child: Text('Bộ sưu tập')),
                  ],
                ),
              ),
            ],
          ),
        ),
      );
    },
  );

  Widget _header(BuildContext context, Profile profile) {
    final name = profile.displayName?.trim();
    final shownName = name == null || name.isEmpty ? 'Chưa đặt tên' : name;
    final avatar = profile.avatarUrl;
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 32,
                backgroundImage: avatar != null && avatar.isNotEmpty
                    ? NetworkImage(avatar)
                    : null,
                child: avatar == null || avatar.isEmpty
                    ? Text(shownName.characters.first.toUpperCase())
                    : null,
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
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
            child: IntrinsicHeight(
              child: Row(
                children: [
                  if (profile.postCount != null)
                    Expanded(
                      child: _MobileStatCell(
                        count: profile.postCount!,
                        label: 'bài viết',
                      ),
                    ),
                  if (profile.postCount != null &&
                      profile.followerCount != null)
                    const VerticalDivider(width: 1, color: AppTokens.border),
                  if (profile.followerCount != null)
                    Expanded(
                      child: _MobileStatCell(
                        count: profile.followerCount!,
                        label: 'người theo dõi',
                      ),
                    ),
                  if (profile.followerCount != null &&
                      profile.followingCount != null)
                    const VerticalDivider(width: 1, color: AppTokens.border),
                  if (profile.followingCount != null)
                    Expanded(
                      child: _MobileStatCell(
                        count: profile.followingCount!,
                        label: 'đang theo dõi',
                      ),
                    ),
                ],
              ),
            ),
          ),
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
    return ListView.builder(
      controller: _scroll,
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
    );
  }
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
