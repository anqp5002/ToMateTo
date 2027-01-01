import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/failure/app_failure.dart';
import '../../core/session/session_store.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/editorial_motion.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../feed/feed_controller.dart';
import '../taste/taste_controls.dart';
import '../taste/meal_trail.dart';
import '../taste/taste_events.dart';
import '../taste/taste_feed_controller.dart';
import '../taste/taste_models.dart';
import '../taste/today_pick.dart';
import '../taste/taste_session_controller.dart';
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
    this.preferTaste = false,
    this.desktopRightActions,
    this.rightRailBuilder,
    this.tasteSession,
    this.tasteTracker,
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
  final TasteSessionController? tasteSession;
  final TasteEventTracker? tasteTracker;

  /// Optional search callback rendered as a pill search trigger in the Desktop
  /// editorial topbar (when inside Web sidebar shell).
  final VoidCallback? onOpenSearch;
  final bool preferTaste;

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
  TasteFeedController? _tasteController;
  bool _tasteTabActive = false;
  String? _mealToken;
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    final ts = widget.tasteSession;
    if (ts != null) {
      _tasteController = TasteFeedController(
        session: ts,
        tracker: widget.tasteTracker ?? TasteEventTracker(session: ts),
      );
      _tasteTabActive = widget.preferTaste && (ts.isLoggedIn || ts.hasIntent);
      if (_tasteTabActive) unawaited(_openInitialFeed(_tasteController!));
    }
  }

  Future<void> _openInitialFeed(TasteFeedController feed) async {
    // An older team router may not yet serve Taste. Only fall back for the
    // automatic first open, never for an explicit tab choice or meal filter.
    final generation = feed.session.generation;
    await feed.refresh();
    if (!mounted ||
        !_tasteTabActive ||
        generation != feed.session.generation ||
        feed.session.hasIntent ||
        feed.session.hasPendingGuestIntent ||
        feed.hits.isNotEmpty ||
        feed.failure?.apiCode != 'GRAPHQL_VALIDATION_FAILED') {
      return;
    }
    setState(() => _tasteTabActive = false);
  }

  @override
  void didUpdateWidget(ContentHome oldWidget) {
    super.didUpdateWidget(oldWidget);
    final revision = widget.refreshRevision;
    if (revision == null || revision == oldWidget.refreshRevision) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || revision != widget.refreshRevision) return;
      if (_tasteTabActive) {
        unawaited(_tasteController?.refresh());
      } else {
        unawaited(controller.refresh());
      }
      if (_scroll.hasClients) _scroll.jumpTo(0);
    });
  }

  @override
  void dispose() {
    _scroll.dispose();
    _tasteController?.dispose();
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
      MaterialPageRoute(
        builder: (_) => ComposeScreen(
          gateway: widget.gateway,
          onOpenPost: widget.openPost != null
              ? (id) => widget.openPost!(id)
              : null,
        ),
      ),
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
                tasteSession: widget.tasteSession,
                tasteTracker: widget.tasteTracker,
              ),
            ),
          );
    if (mounted && changed == true) {
      if (_tasteTabActive) {
        await _tasteController?.refresh();
      } else {
        await controller.refresh();
      }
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

  Widget _buildTasteCard(
    BuildContext context,
    int index,
    TasteHit hit, {
    List<TasteHit>? options,
  }) {
    final post = hit.post;
    final tasteCtrl = _tasteController!;
    Future<void> hide() async {
      final current = ScaffoldMessenger.of(context);
      await tasteCtrl.hideHit(hit);
      if (!mounted || !current.mounted) return;
      current
        ..hideCurrentSnackBar()
        ..showSnackBar(
          SnackBar(
            content: Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space4,
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                Text('Đã ẩn “${post.dishName}”'),
                TextButton(
                  style: TextButton.styleFrom(
                    foregroundColor: AppTokens.imageWarmStart,
                    padding: const EdgeInsets.symmetric(horizontal: 8),
                  ),
                  onPressed: () {
                    current.hideCurrentSnackBar();
                    unawaited(tasteCtrl.undoHide(hit));
                  },
                  child: const Text('Hoàn tác'),
                ),
              ],
            ),
          ),
        );
    }

    final pos = options?.indexWhere((h) => h.token == hit.token) ?? -1;
    final next = options != null && pos >= 0 && pos + 1 < options.length
        ? options[pos + 1]
        : null;
    return TasteImpressionGate(
      key: ValueKey(hit.token),
      tracker: tasteCtrl.tracker,
      token: hit.token,
      postId: post.id,
      child: TodayPick(
        hit: hit,
        featured: pos >= 0,
        first: pos == 0,
        alternative: next,
        session: tasteCtrl.session,
        resolveImageUri: widget.gateway.imageUri,
        reason: tasteCtrl.reasonFor(hit.token),
        actions: widget.actions?.call(post),
        onOpen: () => unawaited(_openPost(post)),
        onOpenRecipe: () {
          tasteCtrl.session.trail.open(post, MealGoal.cook);
          unawaited(_openPost(post));
        },
        onHide: hide,
        onChange: next == null
            ? null
            : () => setState(() => _mealToken = next.token),
        onBack: pos > 0 ? () => setState(() => _mealToken = null) : null,
      ),
    );
  }

  Widget _modeSwitcher() {
    final hasTaste = _tasteController != null;
    final switcher = Padding(
      padding: EdgeInsets.zero,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          _FeedModeTab(
            label: 'Mới nhất',
            selected: !_tasteTabActive && controller.mode == 'LATEST',
            onTap: () {
              if (_tasteTabActive) setState(() => _tasteTabActive = false);
              controller.setMode('LATEST');
            },
          ),
          const SizedBox(width: 2),
          _FeedModeTab(
            label: 'Đang nổi',
            selected: !_tasteTabActive && controller.mode == 'TRENDING',
            onTap: () {
              if (_tasteTabActive) setState(() => _tasteTabActive = false);
              controller.setMode('TRENDING');
            },
          ),
          if (hasTaste) ...<Widget>[
            const SizedBox(width: 2),
            _FeedModeTab(
              label: 'Hợp khẩu vị',
              selected: _tasteTabActive,
              onTap: () {
                if (!_tasteTabActive) {
                  setState(() => _tasteTabActive = true);
                  unawaited(_tasteController?.refresh());
                }
              },
            ),
          ],
        ],
      ),
    );
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: switcher,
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
      padding: const EdgeInsets.fromLTRB(20, 8, 20, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              if (widget.onOpenSearch != null)
                Expanded(
                  child: Material(
                    color: AppTokens.canvasWarm,
                    borderRadius: BorderRadius.circular(12),
                    child: InkWell(
                      onTap: widget.onOpenSearch,
                      borderRadius: BorderRadius.circular(12),
                      child: const Padding(
                        padding: EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 15,
                        ),
                        child: Row(
                          children: [
                            Icon(
                              Icons.search_rounded,
                              size: 22,
                              color: AppTokens.muted,
                            ),
                            SizedBox(width: 10),
                            Expanded(
                              child: Text(
                                'Tìm món ăn, quán ngon',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  color: AppTokens.muted,
                                  fontSize: 14,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                )
              else
                const Expanded(
                  child: Text(
                    'Bảng tin',
                    style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
                  ),
                ),
              if (widget.showCreateAction) ...[
                const SizedBox(width: 10),
                if (widget.onOpenSearch == null &&
                    MediaQuery.sizeOf(context).width >= 430)
                  FilledButton.icon(
                    onPressed: compose,
                    icon: const Icon(Icons.add_rounded, color: Colors.white),
                    label: const Text('Tạo bài'),
                  )
                else
                  IconButton.filled(
                    tooltip: 'Tạo bài',
                    style: IconButton.styleFrom(
                      backgroundColor: AppTokens.ink,
                      foregroundColor: Colors.white,
                      minimumSize: const Size.square(48),
                    ),
                    onPressed: compose,
                    icon: const Icon(Icons.add_rounded, color: Colors.white),
                  ),
              ],
            ],
          ),
          const SizedBox(height: 6),
          _modeSwitcher(),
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

    final tasteCtrl = _tasteTabActive ? _tasteController : null;
    if (tasteCtrl != null) {
      final ts = tasteCtrl.session;
      final options = mealOptions(
        tasteCtrl.hits,
        tasteCtrl.strategy,
        ts,
      ).toList();
      final preferred = options.indexWhere(
        (h) => h.token == tasteCtrl.preferredToken,
      );
      if (preferred > 0) options.insert(0, options.removeAt(preferred));
      final featured =
          options.where((h) => h.token == _mealToken).firstOrNull ??
          options.firstOrNull;
      final display = [
        ?featured,
        for (final h in tasteCtrl.hits)
          if (h.post.id != featured?.post.id) h,
      ];
      return RefreshIndicator(
        color: AppTokens.brand,
        onRefresh: tasteCtrl.refresh,
        child: NotificationListener<ScrollNotification>(
          onNotification: (notice) {
            if (notice.metrics.extentAfter < 300 && !tasteCtrl.failed) {
              unawaited(tasteCtrl.loadMore());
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
                  child: SizedBox(height: AppTokens.space16),
                ),
              SliverToBoxAdapter(
                child: wrap(
                  Padding(
                    padding: EdgeInsets.fromLTRB(
                      hasDesktopInsets ? 0 : 20,
                      0,
                      hasDesktopInsets ? 0 : 20,
                      AppTokens.space12,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                ts.hasIntent ? 'Vị bạn chọn' : 'Bữa này ăn gì?',
                                style: const TextStyle(
                                  fontSize: 18,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                            TextButton.icon(
                              onPressed: () =>
                                  showTasteIntentSheet(context, session: ts),
                              icon: const Icon(Icons.tune_rounded, size: 18),
                              label: Text(ts.hasIntent ? 'Đổi vị' : 'Chọn vị'),
                            ),
                          ],
                        ),
                        if (ts.hasIntent)
                          TasteIntentBar(session: ts, compact: true),
                        if (options.length > 1)
                          MealStrip(
                            options: options,
                            selected: _mealToken == featured?.token
                                ? _mealToken
                                : null,
                            resolveImageUri: widget.gateway.imageUri,
                            onSelect: (id) => setState(() => _mealToken = id),
                          ),
                        if (ts.hasPendingGuestIntent) ...<Widget>[
                          const SizedBox(height: AppTokens.space8),
                          Container(
                            padding: const EdgeInsets.all(AppTokens.space12),
                            decoration: BoxDecoration(
                              color: AppTokens.surface,
                              borderRadius: BorderRadius.circular(
                                AppTokens.controlRadius,
                              ),
                              border: Border.all(color: AppTokens.border),
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: <Widget>[
                                const Text(
                                  'Giữ vị đã chọn trước khi đăng nhập?',
                                  style: TextStyle(fontSize: 13.5),
                                ),
                                const SizedBox(height: AppTokens.space8),
                                Wrap(
                                  spacing: AppTokens.space8,
                                  runSpacing: AppTokens.space8,
                                  alignment: WrapAlignment.end,
                                  children: <Widget>[
                                    TextButton(
                                      onPressed: ts.dismissPendingGuestIntent,
                                      child: const Text('Bỏ qua'),
                                    ),
                                    FilledButton(
                                      onPressed: ts.acceptPendingGuestIntent,
                                      child: const Text('Áp dụng'),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ],
                        if (!tasteCtrl.busy &&
                            !tasteCtrl.failed &&
                            tasteCtrl.strategy == TasteStrategy.trending &&
                            tasteCtrl.hits.isNotEmpty) ...<Widget>[
                          const SizedBox(height: AppTokens.space8),
                          const Text(
                            'Món đang nổi',
                            style: TextStyle(
                              fontSize: 19,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
              ),
              if (tasteCtrl.failed && tasteCtrl.hits.isEmpty)
                SliverToBoxAdapter(
                  child: wrap(
                    tasteCtrl.failure?.kind == FailureKind.serviceUnavailable
                        ? Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppTokens.space12,
                              vertical: AppTokens.space8,
                            ),
                            child: ServiceUnavailableBanner(
                              onRetry: tasteCtrl.refresh,
                            ),
                          )
                        : _FeedErrorBanner(
                            message:
                                tasteCtrl.failure?.apiCode ==
                                    'GRAPHQL_VALIDATION_FAILED'
                                ? 'Máy chủ chưa hỗ trợ gợi ý theo khẩu vị'
                                : 'Chưa tải được món hợp vị',
                            onRetry: tasteCtrl.refresh,
                          ),
                  ),
                ),
              if (!tasteCtrl.busy &&
                  !tasteCtrl.failed &&
                  tasteCtrl.hits.isEmpty)
                SliverFillRemaining(
                  hasScrollBody: false,
                  child: Center(
                    child: Padding(
                      padding: const EdgeInsets.all(AppTokens.space24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: <Widget>[
                          const Icon(
                            Icons.filter_alt_off_outlined,
                            size: 36,
                            color: AppTokens.muted,
                          ),
                          const SizedBox(height: AppTokens.space8),
                          Text(
                            ts.hasHardConstraint
                                ? 'Chưa tìm thấy món nào đáp ứng giới hạn bạn chọn'
                                : 'Chưa tìm thấy món hợp vị',
                            textAlign: TextAlign.center,
                            style: const TextStyle(
                              fontWeight: FontWeight.w600,
                              color: AppTokens.ink,
                            ),
                          ),
                          if (ts.hasIntent) ...<Widget>[
                            const SizedBox(height: AppTokens.space12),
                            OutlinedButton(
                              onPressed: () =>
                                  showTasteIntentSheet(context, session: ts),
                              child: const Text('Chỉnh lại vị'),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              if (tasteCtrl.hits.isNotEmpty)
                SliverPadding(
                  padding: const EdgeInsets.only(bottom: AppTokens.space32),
                  sliver: SliverList.builder(
                    itemCount: display.length,
                    itemBuilder: (context, index) => wrap(
                      _buildTasteCard(
                        context,
                        index,
                        display[index],
                        options: index == 0 ? options : null,
                      ),
                      padding: EdgeInsets.fromLTRB(
                        hasDesktopInsets ? 0 : 20,
                        0,
                        hasDesktopInsets ? 0 : 20,
                        index == display.length - 1 ? 0 : AppTokens.space24,
                      ),
                    ),
                  ),
                ),
              if (tasteCtrl.busy)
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
            ],
          ),
        ),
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
                      hasDesktopInsets ? 0 : 20,
                      0,
                      hasDesktopInsets ? 0 : 20,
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
    final Listenable listenable = _tasteController != null
        ? Listenable.merge(<Listenable>[controller, _tasteController!])
        : controller;
    return ListenableBuilder(
      listenable: listenable,
      builder: (context, _) {
        return Scaffold(
          backgroundColor: AppTokens.canvas,
          appBar: BrandHeader(
            actions: widget.headerActions,
            desktopBody: hasDesktopSidebar
                ? _buildDesktopTopbar(context)
                : null,
          ),
          body: !_tasteTabActive && controller.posts.isEmpty && controller.busy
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
    return Semantics(
      selected: selected,
      button: true,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Container(
          constraints: const BoxConstraints(minHeight: 48),
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(
            border: Border(
              bottom: BorderSide(
                width: 2.5,
                color: selected ? AppTokens.accent : Colors.transparent,
              ),
            ),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 14,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
              color: selected ? AppTokens.ink : AppTokens.muted,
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
