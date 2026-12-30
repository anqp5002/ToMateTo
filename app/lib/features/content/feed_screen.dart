import 'dart:async';
import 'dart:math' as math;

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
    this.showCreateAction = true,
    this.onOpenSearch,
    this.desktopRightActions,
    this.rightRailBuilder,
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

  /// Optional search callback rendered as a pill search trigger in the Desktop
  /// editorial topbar (when inside Web sidebar shell).
  final VoidCallback? onOpenSearch;

  /// Optional right-side actions (notifications + account avatar) rendered in
  /// the Desktop editorial topbar.
  final List<Widget>? desktopRightActions;

  /// Optional right discovery rail rendered beside the 580px feed column on
  /// wide desktop viewports (>= 920px). Receives loaded posts for real photo matching.
  final Widget Function(BuildContext context, List<PostData> posts)?
  rightRailBuilder;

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

  Future<void> _openPost(PostData post) async {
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
  }

  Widget _buildCard(BuildContext context, int index) {
    final post = controller.posts[index];
    final bool hasActions = widget.actions != null;
    final card = PostCard(
      post: post,
      index: index,
      embedded: hasActions,
      resolveImageUri: widget.gateway.imageUri,
      onOpen: () => _openPost(post),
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
                      horizontal: AppTokens.space12,
                      vertical: AppTokens.space4,
                    ),
                    child: Row(
                      children: <Widget>[
                        Expanded(child: widget.actions!(post)),
                        TextButton.icon(
                          onPressed: () => _openPost(post),
                          style: TextButton.styleFrom(
                            foregroundColor: AppTokens.brand,
                            padding: const EdgeInsets.symmetric(horizontal: 10),
                          ),
                          iconAlignment: IconAlignment.end,
                          icon: const Icon(
                            Icons.arrow_forward_rounded,
                            size: 16,
                          ),
                          label: const Text(
                            'Xem chi tiết',
                            style: TextStyle(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          );
    return EditorialEntrance(index: index, child: item);
  }

  Widget _modeSwitcher() {
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: AppTokens.canvasWarm,
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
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
    );
  }

  Widget _buildDesktopTopbar(BuildContext context) {
    return Row(
      children: <Widget>[
        _modeSwitcher(),
        const SizedBox(width: AppTokens.space16),
        if (widget.onOpenSearch != null)
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 340),
                child: Tooltip(
                  message: 'Tìm kiếm',
                  child: Material(
                    color: AppTokens.canvas,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppTokens.chipRadius),
                      side: const BorderSide(color: AppTokens.border),
                    ),
                    clipBehavior: Clip.antiAlias,
                    child: InkWell(
                      onTap: widget.onOpenSearch,
                      hoverColor: AppTokens.canvasWarm,
                      child: const SizedBox(
                        height: 40,
                        child: Padding(
                          padding: EdgeInsets.symmetric(horizontal: 14),
                          child: Row(
                            children: <Widget>[
                              Icon(
                                Icons.search_rounded,
                                size: 18,
                                color: AppTokens.muted,
                              ),
                              SizedBox(width: AppTokens.space8),
                              Expanded(
                                child: Text(
                                  'Tìm món, quán, bài viết…',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    fontSize: 13.5,
                                    color: AppTokens.muted,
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
              ),
            ),
          )
        else
          const Spacer(),
        if (widget.desktopRightActions != null &&
            widget.desktopRightActions!.isNotEmpty) ...<Widget>[
          const SizedBox(width: AppTokens.space12),
          ...widget.desktopRightActions!,
        ],
      ],
    );
  }

  Widget _buildMobileMasthead(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppTokens.space12,
        AppTokens.space16,
        AppTokens.space12,
        AppTokens.space12,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            children: <Widget>[
              const Expanded(
                child: Text(
                  'Bảng tin',
                  style: TextStyle(
                    fontFamily: AppTokens.headingFont,
                    fontSize: AppTokens.titleMobile,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.4,
                    color: AppTokens.ink,
                  ),
                ),
              ),
              if (widget.showCreateAction)
                PrimaryButton(
                  label: 'Tạo bài',
                  icon: Icons.add_rounded,
                  onPressed: compose,
                ),
            ],
          ),
          const SizedBox(height: AppTokens.space12),
          Align(alignment: Alignment.centerLeft, child: _modeSwitcher()),
          const SizedBox(height: AppTokens.space12),
          const Divider(height: 1, color: AppTokens.border),
        ],
      ),
    );
  }

  Widget _buildFeedScrollView({
    required bool showMobileMasthead,
    double? desktopLeftInset,
    double? desktopRightInset,
  }) {
    final bool hasDesktopInsets =
        desktopLeftInset != null && desktopRightInset != null;
    Widget wrap(Widget child, {EdgeInsetsGeometry? padding}) {
      if (hasDesktopInsets) {
        final Widget inner = padding != null
            ? Padding(padding: padding, child: child)
            : child;
        return Padding(
          padding: EdgeInsets.only(
            left: desktopLeftInset,
            right: desktopRightInset,
          ),
          child: inner,
        );
      }
      return _centeredContent(child, padding: padding);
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
            if (showMobileMasthead)
              SliverToBoxAdapter(child: wrap(_buildMobileMasthead(context)))
            else
              const SliverToBoxAdapter(
                child: SizedBox(height: AppTokens.space24),
              ),
            if (controller.trendingSwitchFailed)
              SliverToBoxAdapter(
                child: wrap(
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
                child: wrap(
                  controller.failure?.kind == FailureKind.serviceUnavailable
                      ? Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppTokens.space12,
                            vertical: AppTokens.space8,
                          ),
                          child: ServiceUnavailableBanner(
                            onRetry: () => controller.loadMore(replace: true),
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
                      ],
                    ),
                  ),
                ),
              ),
            if (controller.posts.isNotEmpty)
              SliverPadding(
                padding: const EdgeInsets.only(bottom: AppTokens.space32),
                sliver: SliverList.builder(
                  itemCount: controller.posts.length,
                  itemBuilder: (context, index) => wrap(
                    _buildCard(context, index),
                    padding: EdgeInsets.fromLTRB(
                      hasDesktopInsets ? 0 : AppTokens.space12,
                      0,
                      hasDesktopInsets ? 0 : AppTokens.space12,
                      index == controller.posts.length - 1
                          ? 0
                          : AppTokens.space24,
                    ),
                  ),
                ),
              ),
            if (controller.busy)
              SliverToBoxAdapter(
                child: wrap(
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
                child: wrap(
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
                      : _FeedErrorBanner(onRetry: () => controller.loadMore()),
                ),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final bool hasDesktopSidebar = BrandShellScope.hasDesktopSidebar(context);
    return ListenableBuilder(
      listenable: controller,
      builder: (context, _) {
        return Scaffold(
          backgroundColor: AppTokens.canvas,
          appBar: BrandHeader(
            actions: widget.headerActions,
            desktopBody: hasDesktopSidebar
                ? _buildDesktopTopbar(context)
                : null,
          ),
          body: controller.posts.isEmpty && controller.busy
              ? SingleChildScrollView(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppTokens.space16,
                    vertical: AppTokens.space24,
                  ),
                  child: _centeredContent(
                    const EditorialFeedSkeleton(count: 2),
                  ),
                )
              : LayoutBuilder(
                  builder: (context, constraints) {
                    final bool showRightRail =
                        hasDesktopSidebar &&
                        widget.rightRailBuilder != null &&
                        constraints.maxWidth >= 900;
                    if (!showRightRail) {
                      return _buildFeedScrollView(
                        showMobileMasthead: !hasDesktopSidebar,
                      );
                    }
                    const double rightRailWidth = 292;
                    const double columnGap = AppTokens.space24;
                    final double maxContent =
                        constraints.maxWidth - (AppTokens.space24 * 2);
                    final double groupWidth = math.min(maxContent, 896);
                    final double feedWidth = math.min(
                      _feedMaxWidth,
                      groupWidth - columnGap - rightRailWidth,
                    );
                    final double totalGroup =
                        feedWidth + columnGap + rightRailWidth;
                    final double leftInset =
                        (constraints.maxWidth - totalGroup) / 2;
                    final double rightInset =
                        constraints.maxWidth - leftInset - feedWidth;

                    return Stack(
                      children: <Widget>[
                        _buildFeedScrollView(
                          showMobileMasthead: false,
                          desktopLeftInset: leftInset,
                          desktopRightInset: rightInset,
                        ),
                        Positioned(
                          top: 0,
                          bottom: 0,
                          left: leftInset + feedWidth + columnGap,
                          width: rightRailWidth,
                          child: ScrollConfiguration(
                            behavior: ScrollConfiguration.of(context)
                                .copyWith(scrollbars: false),
                            child: SingleChildScrollView(
                              padding: const EdgeInsets.symmetric(
                                vertical: AppTokens.space24,
                              ),
                              child: widget.rightRailBuilder!(
                                context,
                                controller.posts,
                              ),
                            ),
                          ),
                        ),
                      ],
                    );
                  },
                ),
        );
      },
    );
  }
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
      borderRadius: BorderRadius.circular(AppTokens.chipRadius),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        hoverColor: AppTokens.surface.withValues(alpha: 0.6),
        child: AnimatedContainer(
          duration: AppTokens.hoverDuration,
          curve: Curves.easeOut,
          height: 34,
          padding: const EdgeInsets.symmetric(horizontal: AppTokens.space16),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppTokens.chipRadius),
            border: selected ? Border.all(color: AppTokens.border) : null,
          ),
          child: Text(
            label,
            style: TextStyle(
              fontFamily: AppTokens.bodyFont,
              fontSize: 14,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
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
