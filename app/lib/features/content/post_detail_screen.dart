import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/app_panel.dart';
import '../../shared/widgets/brand_header.dart';
import 'image_carousel.dart';

const priceLabels = <String, String>{
  'UNDER_50K': 'Dưới 50.000đ',
  'FROM_50K_TO_100K': '50.000–100.000đ',
  'FROM_100K_TO_200K': '100.000–200.000đ',
  'ABOVE_200K': 'Trên 200.000đ',
};

class PostDetailScreen extends StatefulWidget {
  const PostDetailScreen({super.key, required this.id, required this.gateway});

  final String id;
  final ContentGateway gateway;

  @override
  State<PostDetailScreen> createState() => _PostDetailScreenState();
}

class _PostDetailScreenState extends State<PostDetailScreen> {
  late Future<PostData> pending = widget.gateway.post(widget.id);
  bool? _recipeExpanded;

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
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.space16),
              child: TextButton(
                onPressed: () => setState(() {
                  _recipeExpanded = null;
                  pending = widget.gateway.post(widget.id);
                }),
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
            ],
          ),
        );
      },
    ),
  );
}
