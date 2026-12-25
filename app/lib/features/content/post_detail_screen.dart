import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/app_panel.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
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
  });

  final String id;
  final ContentGateway gateway;
  final String? viewerId;
  final Widget Function(PostData)? actions;
  final Future<PostData?> Function(PostData post)? openEditor;

  @override
  State<PostDetailScreen> createState() => _PostDetailScreenState();
}

class _PostDetailScreenState extends State<PostDetailScreen> {
  late Future<PostData> pending = widget.gateway.post(widget.id);
  bool? _recipeExpanded;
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
              padding: const EdgeInsets.all(AppTokens.space16),
              child: TextButton(
                onPressed: retryLoad,
                style: TextButton.styleFrom(foregroundColor: AppTokens.error),
                child: const Text('Bài viết không khả dụng. Thử lại'),
              ),
            ),
          );
        }
        final post = snapshot.data;
        if (post == null) {
          return const Center(child: CircularProgressIndicator());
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
        final locationLabel = restaurantName.isNotEmpty
            ? restaurantName
            : post.address.trim();
        final isOwner =
            widget.viewerId != null && widget.viewerId == post.author['id'];

        return SingleChildScrollView(
          padding: const EdgeInsets.only(bottom: AppTokens.space24),
          child: AppPanel(
            title: 'Chi tiết bài',
            children: [
              ImageCarousel(urls: imageUrls, height: 220),
              const SizedBox(height: AppTokens.space16),
              Text(
                post.dishName,
                style: const TextStyle(
                  fontSize: AppTokens.section,
                  fontWeight: FontWeight.w700,
                  color: AppTokens.ink,
                ),
              ),
              const SizedBox(height: AppTokens.space8),
              Text.rich(
                TextSpan(
                  children: [
                    TextSpan(
                      text: authorName,
                      style: const TextStyle(
                        fontSize: AppTokens.body,
                        fontWeight: FontWeight.w700,
                        color: AppTokens.ink,
                      ),
                    ),
                    if (locationLabel.isNotEmpty)
                      TextSpan(
                        text: ' · $locationLabel',
                        style: const TextStyle(
                          fontSize: AppTokens.body,
                          color: AppTokens.muted,
                        ),
                      ),
                  ],
                ),
              ),
              if (post.caption.trim().isNotEmpty) ...[
                const SizedBox(height: AppTokens.space12),
                Text(
                  post.caption.trim(),
                  style: const TextStyle(
                    fontSize: AppTokens.body,
                    height: 1.5,
                    color: AppTokens.ink,
                  ),
                ),
              ],
              if (restaurant == null || post.priceRange != null) ...[
                const SizedBox(height: AppTokens.space12),
                Wrap(
                  spacing: AppTokens.space8,
                  runSpacing: AppTokens.space8,
                  children: [
                    if (restaurant == null) const AppChip('Tự nấu tại nhà'),
                    if (post.priceRange != null)
                      AppChip(priceLabels[post.priceRange] ?? post.priceRange!),
                  ],
                ),
              ],
              if (restaurant != null &&
                  (restaurantName.isNotEmpty ||
                      restaurantAddress.isNotEmpty)) ...[
                const SizedBox(height: AppTokens.space12),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(AppTokens.space12),
                  decoration: BoxDecoration(
                    color: AppTokens.canvas,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                    border: Border.all(color: AppTokens.border),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (restaurantName.isNotEmpty)
                        Text(
                          'Quán: $restaurantName',
                          style: const TextStyle(
                            fontSize: AppTokens.body,
                            fontWeight: FontWeight.w600,
                            color: AppTokens.ink,
                          ),
                        ),
                      if (restaurantAddress.isNotEmpty) ...[
                        if (restaurantName.isNotEmpty)
                          const SizedBox(height: AppTokens.space4),
                        Text(
                          'Địa chỉ quán: $restaurantAddress',
                          style: const TextStyle(
                            fontSize: AppTokens.chipSize,
                            color: AppTokens.muted,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
              if (post.json['latitude'] != null &&
                  post.json['longitude'] != null) ...[
                const SizedBox(height: AppTokens.space8),
                Text(
                  'Vị trí: ${post.json['latitude']}, ${post.json['longitude']}',
                  style: const TextStyle(
                    fontSize: AppTokens.chipSize,
                    color: AppTokens.muted,
                  ),
                ),
              ],
              if (ingredients.isNotEmpty || instructions.isNotEmpty) ...[
                const SizedBox(height: AppTokens.space16),
                Container(
                  width: double.infinity,
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                    border: Border.all(color: AppTokens.border),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      InkWell(
                        borderRadius: BorderRadius.circular(
                          AppTokens.controlRadius,
                        ),
                        onTap: () =>
                            setState(() => _recipeExpanded = !isRecipeExpanded),
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(
                            minHeight: AppTokens.minTouch,
                          ),
                          child: Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppTokens.space12,
                              vertical: AppTokens.space8,
                            ),
                            child: Row(
                              children: [
                                Text(
                                  isRecipeExpanded ? '▼' : '▶',
                                  style: const TextStyle(
                                    fontSize: AppTokens.chipSize,
                                    color: AppTokens.ink,
                                  ),
                                ),
                                const SizedBox(width: AppTokens.space8),
                                const Text(
                                  'Công thức',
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
                      if (isRecipeExpanded)
                        Padding(
                          padding: const EdgeInsets.fromLTRB(
                            AppTokens.space12,
                            0,
                            AppTokens.space12,
                            AppTokens.space12,
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              for (final line in ingredients)
                                Padding(
                                  padding: const EdgeInsets.only(
                                    top: AppTokens.space4,
                                  ),
                                  child: Text(
                                    '• $line',
                                    style: const TextStyle(
                                      fontSize: AppTokens.body,
                                      height: 1.5,
                                      color: AppTokens.ink,
                                    ),
                                  ),
                                ),
                              for (final line in instructions)
                                Padding(
                                  padding: const EdgeInsets.only(
                                    top: AppTokens.space4,
                                  ),
                                  child: Text(
                                    line,
                                    style: const TextStyle(
                                      fontSize: AppTokens.body,
                                      height: 1.5,
                                      color: AppTokens.ink,
                                    ),
                                  ),
                                ),
                            ],
                          ),
                        ),
                    ],
                  ),
                ),
              ],
              if (widget.actions != null) widget.actions!(post),
              if (isOwner) ...[
                const SizedBox(height: AppTokens.space16),
                Wrap(
                  spacing: AppTokens.space8,
                  runSpacing: AppTokens.space8,
                  children: [
                    SecondaryButton(
                      label: 'Sửa bài',
                      onPressed: _busy ? null : () => _editPost(post),
                    ),
                    SecondaryButton(
                      label: 'Xóa bài',
                      onPressed: _busy ? null : () => _deletePost(post),
                    ),
                  ],
                ),
              ],
            ],
          ),
        );
      },
    ),
  );
}
