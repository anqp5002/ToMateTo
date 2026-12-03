import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/session/session_store.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/app_panel.dart';
import '../../shared/widgets/brand_header.dart';
import '../feed/feed_controller.dart';
import 'compose_screen.dart';
import 'post_card.dart';
import 'post_detail_screen.dart';

class ContentHome extends StatefulWidget {
  const ContentHome({super.key, required this.gateway, this.session});

  final ContentGateway gateway;
  final SessionStore? session;

  @override
  State<ContentHome> createState() => _ContentHomeState();
}

class _ContentHomeState extends State<ContentHome> {
  late final FeedController controller = FeedController(widget.gateway)
    ..refresh();

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  Future<void> compose() async {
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
      resolveImageUri: widget.gateway.imageUri,
      onOpen: () => Navigator.of(context).push(
        MaterialPageRoute<void>(
          builder: (_) =>
              PostDetailScreen(id: post.id, gateway: widget.gateway),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: AppTokens.canvas,
    appBar: const BrandHeader(),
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
              physics: const AlwaysScrollableScrollPhysics(),
              slivers: [
                SliverToBoxAdapter(
                  child: _centeredContent(
                    AppPanel(
                      title: 'Bảng tin',
                      children: [
                        Wrap(
                          spacing: AppTokens.space8,
                          runSpacing: AppTokens.space8,
                          crossAxisAlignment: WrapCrossAlignment.center,
                          children: [
                            const AppChip('Mới nhất'),
                            PrimaryButton(label: 'Tạo bài', onPressed: compose),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
                if (controller.posts.isEmpty && controller.failed)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      _FeedErrorBanner(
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
                if (controller.posts.isNotEmpty && controller.failed)
                  SliverToBoxAdapter(
                    child: _centeredContent(
                      _FeedErrorBanner(onRetry: () => controller.loadMore()),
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

class _FeedErrorBanner extends StatelessWidget {
  const _FeedErrorBanner({required this.onRetry});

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
          child: const Text('Chưa tải được bài viết. Thử lại'),
        ),
      ),
    ),
  );
}
