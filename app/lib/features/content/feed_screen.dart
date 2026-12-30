import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/failure/app_failure.dart';
import '../../core/session/session_store.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../feed/feed_controller.dart';
import 'compose_screen.dart';
import 'content_tokens.dart';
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
    this.showCreateAction = true,
  });

  final ContentGateway gateway;
  final SessionStore? session;
  final String? viewerId;
  final Widget Function(PostData)? actions;
  final List<Widget>? headerActions;
  final Future<bool?> Function(String id)? openPost;
  final Future<Object?> Function()? openComposer;
  final int? refreshRevision;
  final bool showCreateAction;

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
    return PostCard(
      post: post,
      index: index,
      actions: widget.actions?.call(post),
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
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: AppTokens.canvas,
    appBar: BrandHeader(actions: widget.headerActions),
    body: ListenableBuilder(
      listenable: controller,
      builder: (context, _) {
        if (controller.posts.isEmpty && controller.busy) {
          return const Center(child: CircularProgressIndicator());
        }
        return RefreshIndicator(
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
                  child: _centeredContent(
                    Padding(
                      padding: const EdgeInsets.all(AppTokens.space12),
                      child: Wrap(
                        spacing: AppTokens.space8,
                        runSpacing: AppTokens.space8,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            'Bảng tin',
                            style: Theme.of(context).textTheme.titleLarge,
                          ),
                          _FeedModeChip(
                            label: 'Mới nhất',
                            selected: controller.mode == 'LATEST',
                            onTap: () => controller.setMode('LATEST'),
                          ),
                          _FeedModeChip(
                            label: 'Đang nổi',
                            selected: controller.mode == 'TRENDING',
                            onTap: () => controller.setMode('TRENDING'),
                          ),
                          if (widget.showCreateAction)
                            PrimaryButton(label: 'Tạo bài', onPressed: compose),
                        ],
                      ),
                    ),
                  ),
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
                  const SliverFillRemaining(
                    hasScrollBody: false,
                    child: Center(
                      child: Text(
                        'Chưa có bài viết.',
                        style: TextStyle(
                          fontSize: AppTokens.body,
                          color: AppTokens.muted,
                        ),
                      ),
                    ),
                  ),
                if (controller.posts.isNotEmpty)
                  SliverPadding(
                    padding: const EdgeInsets.only(bottom: AppTokens.space16),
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
                              : AppTokens.space12,
                        ),
                      ),
                    ),
                  ),
                if (controller.busy)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      const Padding(
                        padding: EdgeInsets.all(AppTokens.space16),
                        child: Center(child: CircularProgressIndicator()),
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

class _FeedModeChip extends StatelessWidget {
  const _FeedModeChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: selected ? AppTokens.brand : ContentTokens.chipBackground,
    borderRadius: BorderRadius.circular(AppTokens.chipRadius),
    clipBehavior: Clip.antiAlias,
    child: InkWell(
      onTap: onTap,
      child: Container(
        constraints: const BoxConstraints(minHeight: 32),
        padding: const EdgeInsets.symmetric(horizontal: AppTokens.space12),
        alignment: Alignment.center,
        child: Text(
          label,
          style: TextStyle(
            fontSize: AppTokens.chipSize,
            fontWeight: FontWeight.w600,
            color: selected ? AppTokens.surface : AppTokens.ink,
          ),
        ),
      ),
    ),
  );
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
        border: Border.all(color: AppTokens.border),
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
