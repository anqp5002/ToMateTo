import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/failure/app_failure.dart';
import '../../core/session/session_store.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/editorial_motion.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../feed/feed_controller.dart';
import 'compose_screen.dart';
import 'post_card.dart';
import 'post_detail_screen.dart';

class ContentHome extends StatefulWidget {
  const ContentHome({
    super.key,
    required this.gateway,
    this.session,
    this.viewerId,
    this.actions,
    this.headerActions,
    this.openPost,
    this.openComposer,
    this.refreshRevision,
  });

  final ContentGateway gateway;
  final SessionStore? session;
  final String? viewerId;
  final Widget Function(PostData)? actions;
  final List<Widget>? headerActions;
  final Future<bool?> Function(String id)? openPost;
  final Future<Object?> Function()? openComposer;
  final int? refreshRevision;

  @override
  State<ContentHome> createState() => _ContentHomeState();
}

class _ContentHomeState extends State<ContentHome> {
  late final FeedController controller = FeedController(widget.gateway)
    ..refresh();
  final _scroll = ScrollController();

  @override
  void didUpdateWidget(ContentHome oldWidget) {
    super.didUpdateWidget(oldWidget);
    final revision = widget.refreshRevision;
    if (revision == null || revision == oldWidget.refreshRevision) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || revision != widget.refreshRevision) return;
      unawaited(controller.refresh());
      if (_scroll.hasClients) _scroll.jumpTo(0);
    });
  }

  @override
  void dispose() {
    _scroll.dispose();
    controller.dispose();
    super.dispose();
  }

  Future<void> compose() async {
    final openComposer = widget.openComposer;
    if (openComposer != null) {
      final result = await openComposer();
      if ((result is PostData || result == true) && mounted) {
        await controller.refresh();
      }
      return;
    }
    final session = widget.session;
    if (session != null) {
      final token = await session.readToken();
      if (!mounted) return;
      if (token == null || token.isEmpty) {
        await context.push<void>('/login');
        return;
      }
    }
    final result = await Navigator.of(context).push<Object?>(
      MaterialPageRoute(builder: (_) => ComposeScreen(gateway: widget.gateway)),
    );
    if ((result is PostData || result == true) && mounted) {
      await controller.refresh();
    }
  }

  static const double _feedMaxWidth = 580;

  Widget _centeredContent(Widget child, {EdgeInsetsGeometry? padding}) {
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: _feedMaxWidth),
        child: padding != null
            ? Padding(padding: padding, child: child)
            : child,
      ),
    );
  }

  Widget _buildCard(BuildContext context, int index) {
    final post = controller.posts[index];
    final bool hasActions = widget.actions != null;
    final card = PostCard(
      post: post,
      index: index,
      embedded: hasActions,
      resolveImageUri: widget.gateway.imageUri,
      onOpen: () async {
        final openPost = widget.openPost;
        final changed = openPost != null
            ? await openPost(post.id)
            : await Navigator.of(context).push<bool>(
                MaterialPageRoute<bool>(
                  builder: (_) => PostDetailScreen(
                    id: post.id,
                    gateway: widget.gateway,
                    viewerId: widget.viewerId,
                    actions: widget.actions,
                  ),
                ),
              );
        if (mounted && (changed == true || widget.actions != null)) {
          await controller.refresh();
        }
      },
    );
    final Widget item = !hasActions
        ? card
        : DecoratedBox(
            decoration: BoxDecoration(
              color: AppTokens.surface,
              borderRadius: BorderRadius.circular(AppTokens.panelRadius),
              border: Border.all(color: AppTokens.border),
            ),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(AppTokens.panelRadius - 1),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  card,
                  const Divider(height: 1, color: AppTokens.border),
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppTokens.space8,
                      vertical: AppTokens.space4,
                    ),
                    child: widget.actions!(post),
                  ),
                ],
              ),
            ),
          );
    return EditorialEntrance(index: index, child: item);
  }

  Widget _buildMasthead(BuildContext context) {
    final bool wide = MediaQuery.sizeOf(context).width >= 600;
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppTokens.space12,
        AppTokens.space24,
        AppTokens.space12,
        AppTokens.space16,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      'Bảng tin',
                      style: TextStyle(
                        fontFamily: AppTokens.headingFont,
                        fontSize: wide
                            ? AppTokens.titleWeb
                            : AppTokens.titleMobile,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.5,
                        height: 1.15,
                        color: AppTokens.ink,
                      ),
                    ),
                    const SizedBox(height: 2),
                    const Text(
                      'Món ngon và công thức mới từ cộng đồng',
                      style: TextStyle(
                        fontSize: AppTokens.label,
                        color: AppTokens.muted,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: AppTokens.space12),
              PrimaryButton(
                label: 'Tạo bài',
                icon: Icons.edit_outlined,
                onPressed: compose,
              ),
            ],
          ),
          const SizedBox(height: AppTokens.space16),
          Row(
            children: <Widget>[
              Container(
                padding: const EdgeInsets.all(3),
                decoration: BoxDecoration(
                  color: AppTokens.canvasWarm,
                  borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                  border: Border.all(color: AppTokens.border),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    _FeedModeTab(
                      label: 'Mới nhất',
                      selected: controller.mode == 'LATEST',
                      onTap: () => controller.setMode('LATEST'),
                    ),
                    const SizedBox(width: 2),
                    _FeedModeTab(
                      label: 'Đang nổi',
                      selected: controller.mode == 'TRENDING',
                      onTap: () => controller.setMode('TRENDING'),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: AppTokens.space16),
          const Divider(height: 1, color: AppTokens.border),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: AppTokens.canvas,
    appBar: BrandHeader(actions: widget.headerActions),
    body: ListenableBuilder(
      listenable: controller,
      builder: (context, _) {
        if (controller.posts.isEmpty && controller.busy) {
          return SingleChildScrollView(
            padding: const EdgeInsets.symmetric(
              horizontal: AppTokens.space12,
              vertical: AppTokens.space24,
            ),
            child: _centeredContent(const EditorialFeedSkeleton(count: 2)),
          );
        }
        return RefreshIndicator(
          color: AppTokens.brand,
          onRefresh: controller.refresh,
          child: NotificationListener<ScrollNotification>(
            onNotification: (notice) {
              if (notice.metrics.extentAfter < 300 && !controller.failed) {
                unawaited(controller.loadMore());
              }
              return false;
            },
            child: CustomScrollView(
              controller: _scroll,
              physics: const AlwaysScrollableScrollPhysics(),
              slivers: [
                SliverToBoxAdapter(
                  child: _centeredContent(_buildMasthead(context)),
                ),
                if (controller.trendingSwitchFailed)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      _FeedErrorBanner(
                        message: controller.posts.isEmpty
                            ? 'Chưa tải được bài viết đang nổi.'
                            : 'Chưa tải được bài viết đang nổi. Bạn đang xem bài viết mới nhất.',
                        onRetry: () => controller.setMode('TRENDING'),
                      ),
                    ),
                  )
                else if (controller.posts.isEmpty && controller.failed)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      controller.failure?.kind == FailureKind.serviceUnavailable
                          ? Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppTokens.space12,
                                vertical: AppTokens.space8,
                              ),
                              child: ServiceUnavailableBanner(
                                onRetry: () =>
                                    controller.loadMore(replace: true),
                              ),
                            )
                          : _FeedErrorBanner(
                              onRetry: () => controller.loadMore(replace: true),
                            ),
                    ),
                  ),
                if (!controller.busy &&
                    !controller.failed &&
                    controller.posts.isEmpty)
                  SliverFillRemaining(
                    hasScrollBody: false,
                    child: Center(
                      child: Padding(
                        padding: const EdgeInsets.all(AppTokens.space24),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: <Widget>[
                            Container(
                              width: 52,
                              height: 52,
                              decoration: BoxDecoration(
                                color: AppTokens.canvasWarm,
                                borderRadius: BorderRadius.circular(
                                  AppTokens.controlRadius,
                                ),
                              ),
                              child: const Icon(
                                Icons.restaurant_menu_outlined,
                                color: AppTokens.muted,
                                size: 26,
                              ),
                            ),
                            const SizedBox(height: AppTokens.space12),
                            const Text(
                              'Chưa có bài viết.',
                              style: TextStyle(
                                fontSize: AppTokens.body,
                                fontWeight: FontWeight.w600,
                                color: AppTokens.ink,
                              ),
                            ),
                            const SizedBox(height: AppTokens.space4),
                            const Text(
                              'Chia sẻ món ngon hoặc công thức đầu tiên của bạn.',
                              style: TextStyle(
                                fontSize: AppTokens.label,
                                color: AppTokens.muted,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                if (controller.posts.isNotEmpty)
                  SliverPadding(
                    padding: const EdgeInsets.only(bottom: AppTokens.space24),
                    sliver: SliverList.builder(
                      itemCount: controller.posts.length,
                      itemBuilder: (context, index) => _centeredContent(
                        _buildCard(context, index),
                        padding: EdgeInsets.fromLTRB(
                          AppTokens.space12,
                          0,
                          AppTokens.space12,
                          index == controller.posts.length - 1
                              ? 0
                              : AppTokens.space16,
                        ),
                      ),
                    ),
                  ),
                if (controller.busy)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      const Padding(
                        padding: EdgeInsets.all(AppTokens.space16),
                        child: Center(
                          child: SizedBox(
                            width: 24,
                            height: 24,
                            child: CircularProgressIndicator(strokeWidth: 2.5),
                          ),
                        ),
                      ),
                    ),
                  ),
                if (controller.posts.isNotEmpty &&
                    controller.failed &&
                    !controller.trendingSwitchFailed)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      controller.failure?.kind == FailureKind.serviceUnavailable
                          ? Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppTokens.space12,
                                vertical: AppTokens.space8,
                              ),
                              child: ServiceUnavailableBanner(
                                onRetry: () => controller.loadMore(),
                              ),
                            )
                          : _FeedErrorBanner(
                              onRetry: () => controller.loadMore(),
                            ),
                    ),
                  ),
              ],
            ),
          ),
        );
      },
    ),
  );
}

class _FeedModeTab extends StatelessWidget {
  const _FeedModeTab({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: selected ? AppTokens.surface : Colors.transparent,
      borderRadius: BorderRadius.circular(AppTokens.innerRadius - 1),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        hoverColor: AppTokens.surface.withValues(alpha: 0.6),
        child: AnimatedContainer(
          duration: AppTokens.hoverDuration,
          curve: Curves.easeOut,
          constraints: const BoxConstraints(minHeight: 38),
          padding: const EdgeInsets.symmetric(horizontal: AppTokens.space16),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppTokens.innerRadius - 1),
            border: selected ? Border.all(color: AppTokens.border) : null,
          ),
          child: Text(
            label,
            style: TextStyle(
              fontFamily: AppTokens.bodyFont,
              fontSize: 14,
              fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
              color: selected ? AppTokens.brand : AppTokens.muted,
            ),
          ),
        ),
      ),
    );
  }
}

class _FeedErrorBanner extends StatelessWidget {
  const _FeedErrorBanner({
    required this.onRetry,
    this.message = 'Chưa tải được bài viết.',
  });
  final String message;

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(
      horizontal: AppTokens.space12,
      vertical: AppTokens.space8,
    ),
    child: Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(
        horizontal: AppTokens.space12,
        vertical: AppTokens.space8,
      ),
      decoration: BoxDecoration(
        color: AppTokens.errorBackground,
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        border: Border.all(color: AppTokens.error.withValues(alpha: 0.25)),
      ),
      child: Center(
        child: TextButton(
          onPressed: onRetry,
          style: TextButton.styleFrom(foregroundColor: AppTokens.error),
          child: Text('$message Thử lại'),
        ),
      ),
    ),
  );
}
