import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/editorial_motion.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../taste/taste_events.dart';
import '../taste/meal_trail.dart';
import '../taste/taste_recipe_panel.dart';
import '../taste/taste_session_controller.dart';
import 'edit_post_screen.dart';
import 'image_carousel.dart';

const priceLabels = <String, String>{
  'UNDER_50K': 'Dưới 50.000đ',
  'FROM_50K_TO_100K': '50.000–100.000đ',
  'FROM_100K_TO_200K': '100.000–200.000đ',
  'ABOVE_200K': 'Trên 200.000đ',
};

class PostDetailScreen extends StatefulWidget {
  const PostDetailScreen({
    super.key,
    required this.id,
    required this.gateway,
    this.viewerId,
    this.actions,
    this.openEditor,
    this.tasteSession,
    this.tasteTracker,
  });

  final String id;
  final ContentGateway gateway;
  final String? viewerId;
  final Widget Function(PostData)? actions;
  final Future<PostData?> Function(PostData post)? openEditor;
  final TasteSessionController? tasteSession;
  final TasteEventTracker? tasteTracker;

  @override
  State<PostDetailScreen> createState() => _PostDetailScreenState();
}

class _PostDetailScreenState extends State<PostDetailScreen> {
  late Future<PostData> pending = widget.gateway.post(widget.id);
  bool? _recipeExpanded;
  int? _highlightedStepIndex;
  bool _busy = false;

  Future<void> _editPost(PostData post) async {
    final openEditor = widget.openEditor;
    final updated = openEditor != null
        ? await openEditor(post)
        : await Navigator.of(context).push<PostData>(
            MaterialPageRoute(
              builder: (_) =>
                  EditPostScreen(post: post, gateway: widget.gateway),
            ),
          );
    if (updated != null && mounted) {
      setState(() {
        _recipeExpanded = null;
        pending = widget.gateway.post(widget.id);
      });
    }
  }

  Future<void> _deletePost(PostData post) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Xác nhận xóa'),
        content: const Text(
          'Bài viết sẽ bị xóa vĩnh viễn và không thể khôi phục.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Hủy'),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).pop(true),
            style: TextButton.styleFrom(foregroundColor: AppTokens.error),
            child: const Text('Xóa'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || _busy) return;
    setState(() => _busy = true);
    try {
      await widget.gateway.delete(post.id);
      if (mounted) Navigator.of(context).pop(true);
    } on ContentFailure catch (error) {
      if (mounted) {
        final message = error.failure.kind == FailureKind.serviceUnavailable
            ? ServiceUnavailableBanner.defaultMessage
            : 'Không thể xóa bài viết. Vui lòng thử lại.';
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(message)));
      }
    } on Exception {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Không thể xóa bài viết. Vui lòng thử lại.'),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  List<String> _nonEmptyStrings(Object? raw) {
    if (raw is! List<Object?>) {
      return const <String>[];
    }
    return <String>[
      for (final Object? item in raw)
        if (item is String && item.trim().isNotEmpty) item.trim(),
    ];
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: AppTokens.canvas,
    appBar: const BrandHeader(),
    body: FutureBuilder<PostData>(
      future: pending,
      builder: (context, snapshot) {
        if (snapshot.hasError) {
          final Object? error = snapshot.error;
          final bool isServiceUnavailable =
              error is ContentFailure &&
              error.failure.kind == FailureKind.serviceUnavailable;
          void retryLoad() => setState(() {
            _recipeExpanded = null;
            pending = widget.gateway.post(widget.id);
          });
          if (isServiceUnavailable) {
            return Center(
              child: Padding(
                padding: const EdgeInsets.all(AppTokens.space16),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 480),
                  child: ServiceUnavailableBanner(onRetry: retryLoad),
                ),
              ),
            );
          }
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.space24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  const Icon(
                    Icons.article_outlined,
                    size: 40,
                    color: AppTokens.muted,
                  ),
                  const SizedBox(height: AppTokens.space12),
                  TextButton(
                    onPressed: retryLoad,
                    style: TextButton.styleFrom(
                      foregroundColor: AppTokens.error,
                    ),
                    child: const Text('Bài viết không khả dụng. Thử lại'),
                  ),
                ],
              ),
            ),
          );
        }
        final post = snapshot.data;
        if (post == null) {
          return const SingleChildScrollView(child: EditorialDetailSkeleton());
        }
        final recipe = post.json['recipe'] as Map<String, Object?>?;
        final ingredients = _nonEmptyStrings(recipe?['ingredients']);
        final instructions = _nonEmptyStrings(recipe?['instructions']);
        final restaurant = post.json['restaurant'] as Map<String, Object?>?;
        final isRecipeExpanded = _recipeExpanded ?? (restaurant == null);
        final imageUrls = <String>[
          for (final image in post.images)
            if (image['url'] case final String url when url.isNotEmpty)
              widget.gateway.imageUri(url).toString(),
        ];
        final authorName =
            post.author['displayName'] as String? ?? 'Người dùng';
        final restaurantName = (restaurant?['name'] as String?)?.trim() ?? '';
        final restaurantAddress =
            (restaurant?['address'] as String?)?.trim() ?? '';
        final isOwner =
            widget.viewerId != null && widget.viewerId == post.author['id'];

        return LayoutBuilder(
          builder: (context, constraints) {
            final bool wide =
                constraints.maxWidth >= 820 && imageUrls.isNotEmpty;
            final Widget mediaColumn = ImageCarousel(
              urls: imageUrls,
              height: wide ? 380 : 260,
              borderRadius: AppTokens.panelRadius,
            );

            final Widget infoColumn = Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                if (restaurant == null || post.priceRange != null) ...<Widget>[
                  Wrap(
                    spacing: AppTokens.space8,
                    runSpacing: AppTokens.space8,
                    children: <Widget>[
                      if (restaurant == null)
                        const AppChip(
                          'Tự nấu tại nhà',
                          icon: Icons.menu_book_outlined,
                        ),
                      if (post.priceRange != null)
                        AppChip(
                          priceLabels[post.priceRange] ?? post.priceRange!,
                          icon: Icons.payments_outlined,
                        ),
                    ],
                  ),
                  const SizedBox(height: AppTokens.space12),
                ],
                Text(
                  post.dishName,
                  style: TextStyle(
                    fontFamily: AppTokens.headingFont,
                    fontSize: wide ? AppTokens.titleWeb : AppTokens.titleMobile,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.5,
                    height: 1.18,
                    color: AppTokens.ink,
                  ),
                ),
                const SizedBox(height: AppTokens.space12),
                Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(
                        text: authorName,
                        style: const TextStyle(
                          fontSize: AppTokens.body,
                          fontWeight: FontWeight.w600,
                          color: AppTokens.ink,
                        ),
                      ),
                    ],
                  ),
                ),
                if (post.caption.trim().isNotEmpty) ...<Widget>[
                  const SizedBox(height: AppTokens.space16),
                  ConstrainedBox(
                    constraints: const BoxConstraints(
                      maxWidth: AppTokens.proseMaxWidth,
                    ),
                    child: Text(
                      post.caption.trim(),
                      style: const TextStyle(
                        fontSize: AppTokens.body,
                        height: 1.65,
                        color: AppTokens.ink,
                      ),
                    ),
                  ),
                ],
                if (restaurant != null &&
                    (restaurantName.isNotEmpty ||
                        restaurantAddress.isNotEmpty)) ...<Widget>[
                  const SizedBox(height: AppTokens.space16),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(AppTokens.space16),
                    decoration: BoxDecoration(
                      color: AppTokens.surface,
                      borderRadius: BorderRadius.circular(
                        AppTokens.controlRadius,
                      ),
                      border: Border.all(color: AppTokens.border),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        if (restaurantName.isNotEmpty)
                          Row(
                            children: <Widget>[
                              const Icon(
                                Icons.storefront_outlined,
                                size: 18,
                                color: AppTokens.brand,
                              ),
                              const SizedBox(width: AppTokens.space8),
                              Expanded(
                                child: Text(
                                  'Quán: $restaurantName',
                                  style: const TextStyle(
                                    fontSize: AppTokens.body,
                                    fontWeight: FontWeight.w600,
                                    color: AppTokens.ink,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        if (restaurantAddress.isNotEmpty) ...<Widget>[
                          if (restaurantName.isNotEmpty)
                            const SizedBox(height: AppTokens.space8),
                          Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: <Widget>[
                              const Icon(
                                Icons.location_on_outlined,
                                size: 18,
                                color: AppTokens.muted,
                              ),
                              const SizedBox(width: AppTokens.space8),
                              Expanded(
                                child: Text(
                                  'Địa chỉ quán: $restaurantAddress',
                                  style: const TextStyle(
                                    fontSize: AppTokens.chipSize,
                                    color: AppTokens.muted,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
                if (post.json['latitude'] != null &&
                    post.json['longitude'] != null) ...<Widget>[
                  const SizedBox(height: AppTokens.space8),
                  Text(
                    'Vị trí: ${post.json['latitude']}, ${post.json['longitude']}',
                    style: const TextStyle(
                      fontSize: 12.5,
                      color: AppTokens.muted,
                    ),
                  ),
                ],
                if (ingredients.isNotEmpty ||
                    instructions.isNotEmpty) ...<Widget>[
                  const SizedBox(height: AppTokens.space16),
                  Container(
                    width: double.infinity,
                    decoration: BoxDecoration(
                      color: AppTokens.surface,
                      borderRadius: BorderRadius.circular(
                        AppTokens.controlRadius,
                      ),
                      border: Border.all(color: AppTokens.border),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        InkWell(
                          borderRadius: BorderRadius.circular(
                            AppTokens.controlRadius,
                          ),
                          onTap: () {
                            if (!isRecipeExpanded) {
                              widget.tasteSession?.trail.open(
                                post,
                                MealGoal.cook,
                              );
                            }
                            setState(() => _recipeExpanded = !isRecipeExpanded);
                          },
                          child: ConstrainedBox(
                            constraints: const BoxConstraints(
                              minHeight: AppTokens.minTouch,
                            ),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppTokens.space16,
                                vertical: AppTokens.space12,
                              ),
                              child: Row(
                                children: <Widget>[
                                  const Icon(
                                    Icons.menu_book_outlined,
                                    size: 18,
                                    color: AppTokens.brand,
                                  ),
                                  const SizedBox(width: AppTokens.space8),
                                  const Expanded(
                                    child: Text(
                                      'Công thức',
                                      style: TextStyle(
                                        fontFamily: AppTokens.headingFont,
                                        fontSize: 18,
                                        fontWeight: FontWeight.w700,
                                        color: AppTokens.ink,
                                      ),
                                    ),
                                  ),
                                  Icon(
                                    isRecipeExpanded
                                        ? Icons.keyboard_arrow_up_rounded
                                        : Icons.keyboard_arrow_down_rounded,
                                    size: 22,
                                    color: AppTokens.muted,
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                        if (isRecipeExpanded) ...<Widget>[
                          const Divider(height: 1, color: AppTokens.border),
                          Padding(
                            padding: const EdgeInsets.all(AppTokens.space16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: <Widget>[
                                if (ingredients.isNotEmpty) ...<Widget>[
                                  const Text(
                                    'Nguyên liệu',
                                    style: TextStyle(
                                      fontSize: AppTokens.label,
                                      fontWeight: FontWeight.w600,
                                      color: AppTokens.muted,
                                    ),
                                  ),
                                  const SizedBox(height: AppTokens.space4),
                                  for (final line in ingredients)
                                    Padding(
                                      padding: const EdgeInsets.only(top: 6),
                                      child: Text(
                                        '• $line',
                                        style: const TextStyle(
                                          fontSize: AppTokens.body,
                                          height: 1.55,
                                          color: AppTokens.ink,
                                        ),
                                      ),
                                    ),
                                ],
                                if (ingredients.isNotEmpty &&
                                    instructions.isNotEmpty)
                                  const Padding(
                                    padding: EdgeInsets.symmetric(
                                      vertical: AppTokens.space12,
                                    ),
                                    child: Divider(
                                      height: 1,
                                      color: AppTokens.border,
                                    ),
                                  ),
                                if (instructions.isNotEmpty) ...<Widget>[
                                  const Text(
                                    'Cách làm',
                                    style: TextStyle(
                                      fontSize: AppTokens.label,
                                      fontWeight: FontWeight.w600,
                                      color: AppTokens.muted,
                                    ),
                                  ),
                                  const SizedBox(height: AppTokens.space4),
                                  for (
                                    int stepIdx = 0;
                                    stepIdx < instructions.length;
                                    stepIdx++
                                  )
                                    Container(
                                      margin: const EdgeInsets.only(top: 8),
                                      padding: _highlightedStepIndex == stepIdx
                                          ? const EdgeInsets.all(
                                              AppTokens.space8,
                                            )
                                          : EdgeInsets.zero,
                                      decoration:
                                          _highlightedStepIndex == stepIdx
                                          ? BoxDecoration(
                                              color: AppTokens.brandSoft,
                                              borderRadius:
                                                  BorderRadius.circular(
                                                    AppTokens.innerRadius,
                                                  ),
                                              border: Border.all(
                                                color: AppTokens.brand
                                                    .withValues(alpha: 0.4),
                                              ),
                                            )
                                          : null,
                                      child: Row(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: <Widget>[
                                          Container(
                                            width: 22,
                                            height: 22,
                                            margin: const EdgeInsets.only(
                                              top: 2,
                                              right: AppTokens.space8,
                                            ),
                                            decoration: BoxDecoration(
                                              color:
                                                  _highlightedStepIndex ==
                                                      stepIdx
                                                  ? AppTokens.brand
                                                  : AppTokens.brandSoft,
                                              borderRadius:
                                                  BorderRadius.circular(99),
                                            ),
                                            alignment: Alignment.center,
                                            child: Text(
                                              '${stepIdx + 1}',
                                              style: TextStyle(
                                                fontSize: 12,
                                                fontWeight: FontWeight.w700,
                                                color:
                                                    _highlightedStepIndex ==
                                                        stepIdx
                                                    ? AppTokens.surface
                                                    : AppTokens.brand,
                                              ),
                                            ),
                                          ),
                                          Expanded(
                                            child: Text(
                                              instructions[stepIdx],
                                              style: const TextStyle(
                                                fontSize: AppTokens.body,
                                                height: 1.55,
                                                color: AppTokens.ink,
                                              ),
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                ],
                              ],
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
                if (widget.tasteSession case final ts?)
                  TasteRecipePanel(
                    postId: post.id,
                    hasRecipe:
                        ingredients.isNotEmpty || instructions.isNotEmpty,
                    instructions: instructions,
                    session: ts,
                    tracker:
                        widget.tasteTracker ?? TasteEventTracker(session: ts),
                    onHighlightStep: (stepIndex) => setState(() {
                      _recipeExpanded = true;
                      _highlightedStepIndex = stepIndex;
                    }),
                    onReloadPost: () => setState(() {
                      _highlightedStepIndex = null;
                      pending = widget.gateway.post(widget.id);
                    }),
                  ),
                if (widget.actions != null) ...<Widget>[
                  const SizedBox(height: AppTokens.space16),
                  const Divider(height: 1, color: AppTokens.border),
                  const SizedBox(height: AppTokens.space8),
                  widget.actions!(post),
                ],
                if (isOwner) ...<Widget>[
                  const SizedBox(height: AppTokens.space16),
                  Wrap(
                    spacing: AppTokens.space8,
                    runSpacing: AppTokens.space8,
                    children: <Widget>[
                      SecondaryButton(
                        label: 'Sửa bài',
                        icon: Icons.edit_outlined,
                        onPressed: _busy ? null : () => _editPost(post),
                      ),
                      SecondaryButton(
                        label: 'Xóa bài',
                        icon: Icons.delete_outline_rounded,
                        onPressed: _busy ? null : () => _deletePost(post),
                      ),
                    ],
                  ),
                ],
              ],
            );

            return SingleChildScrollView(
              padding: EdgeInsets.symmetric(
                horizontal: wide ? AppTokens.space24 : AppTokens.space16,
                vertical: wide ? AppTokens.space24 : AppTokens.space16,
              ),
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 1040),
                  child: EditorialEntrance(
                    child: wide
                        ? Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: <Widget>[
                              Expanded(flex: 11, child: mediaColumn),
                              const SizedBox(width: AppTokens.space32),
                              Expanded(flex: 9, child: infoColumn),
                            ],
                          )
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: <Widget>[
                              if (imageUrls.isNotEmpty) ...[
                                mediaColumn,
                                const SizedBox(height: AppTokens.space16),
                              ],
                              infoColumn,
                            ],
                          ),
                  ),
                ),
              ),
            );
          },
        );
      },
    ),
  );
}
