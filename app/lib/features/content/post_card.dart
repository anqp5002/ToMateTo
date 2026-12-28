import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../core/transport/transport_response.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/editorial_motion.dart';
import 'content_tokens.dart';
import 'photo_collage.dart';

final class PostCard extends StatefulWidget {
  const PostCard({
    super.key,
    required this.post,
    required this.onOpen,
    this.imageUrls = const <String>[],
    this.resolveImageUri,
    this.index = 0,
    this.embedded = false,
  });

  final PostData post;
  final List<String> imageUrls;
  final Uri Function(String)? resolveImageUri;
  final VoidCallback onOpen;
  final int index;
  final bool embedded;

  @override
  State<PostCard> createState() => _PostCardState();
}

final class _PostCardState extends State<PostCard> {
  bool _hovered = false;

  static const double _avatarSize = 38;
  static const double _captionLineHeight = 1.55;

  List<String> _nonEmptyStrings(Object? raw) {
    if (raw is! List<Object?>) {
      return const <String>[];
    }
    return <String>[
      for (final Object? item in raw)
        if (item is String && item.trim().isNotEmpty) item.trim(),
    ];
  }

  List<String> _resolvedUrls() {
    if (widget.imageUrls.isNotEmpty) {
      return widget.imageUrls;
    }
    final List<String> urls = <String>[];
    for (final JsonMap image in widget.post.images) {
      final Object? rawUrl = image['url'];
      if (rawUrl is String && rawUrl.isNotEmpty) {
        urls.add(_resolveUri(rawUrl));
      }
    }
    return urls;
  }

  String _resolveUri(String raw) => widget.resolveImageUri != null
      ? widget.resolveImageUri!(raw).toString()
      : raw;

  String _formatPriceRange(String? raw) {
    final String value = raw?.trim() ?? '';
    return switch (value) {
      'UNDER_50K' => 'Dưới 50.000đ',
      'FROM_50K_TO_100K' => '50.000–100.000đ',
      'FROM_100K_TO_200K' => '100.000–200.000đ',
      'ABOVE_200K' => 'Trên 200.000đ',
      _ => value,
    };
  }

  String _formatCreatedAt(Object? rawCreatedAt) {
    if (rawCreatedAt is! String || rawCreatedAt.trim().isEmpty) {
      return '';
    }
    final DateTime? parsed = DateTime.tryParse(rawCreatedAt.trim())?.toLocal();
    if (parsed == null) {
      return '';
    }
    final Duration diff = DateTime.now().difference(parsed);
    if (diff.inMinutes < 1) {
      return 'Vừa xong';
    }
    if (diff.inMinutes < 60) {
      return '${diff.inMinutes} phút trước';
    }
    if (diff.inHours < 24) {
      return '${diff.inHours} giờ trước';
    }
    if (diff.inDays < 7) {
      return '${diff.inDays} ngày trước';
    }
    return '${parsed.day}/${parsed.month}/${parsed.year}';
  }

  @override
  Widget build(BuildContext context) {
    final PostData post = widget.post;
    final Object? rawRestaurant = post.json['restaurant'];
    final JsonMap? restaurant = rawRestaurant is JsonMap ? rawRestaurant : null;
    final String restaurantName =
        (restaurant?['name'] as String?)?.trim() ?? '';
    final String place = restaurantName.isNotEmpty
        ? restaurantName
        : post.address.trim();

    final String rawAuthor =
        (post.author['displayName'] as String?)?.trim() ?? '';
    final String authorName = rawAuthor.isNotEmpty ? rawAuthor : 'Người dùng';
    final String authorInitial = authorName.characters.first.toUpperCase();
    final String rawAvatarUrl =
        (post.author['avatarUrl'] as String?)?.trim() ?? '';
    final String avatarUri = rawAvatarUrl.isNotEmpty
        ? _resolveUri(rawAvatarUrl)
        : '';

    final String timeLabel = _formatCreatedAt(post.json['createdAt']);
    final String metaLine = <String>[
      if (timeLabel.isNotEmpty) timeLabel,
      if (place.isNotEmpty) place,
    ].join(' · ');

    final Object? rawRecipe = post.json['recipe'];
    final JsonMap? recipe = rawRecipe is JsonMap ? rawRecipe : null;
    final List<String> ingredients = _nonEmptyStrings(recipe?['ingredients']);
    final List<String> instructions = _nonEmptyStrings(recipe?['instructions']);
    final bool hasRecipe = ingredients.isNotEmpty || instructions.isNotEmpty;
    final bool isHomemade = restaurant == null && hasRecipe;
    final String recipeSummary = <String>[
      if (ingredients.isNotEmpty) '${ingredients.length} nguyên liệu',
      if (instructions.isNotEmpty) '${instructions.length} bước',
    ].join(' · ');
    final String recipePreview = ingredients.isNotEmpty
        ? ingredients.take(3).join(', ')
        : (instructions.isNotEmpty ? instructions.first : '');

    final String priceLabel = _formatPriceRange(post.priceRange);
    final String caption = post.caption.trim();
    final List<String> urls = _resolvedUrls();
    final String footerSummary = urls.isNotEmpty
        ? '${urls.length} ảnh'
        : (isHomemade ? 'Có công thức' : (place.isNotEmpty ? place : ''));

    final double radius = widget.embedded ? 0 : AppTokens.panelRadius;

    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hovered = true),
      onExit: (_) => setState(() => _hovered = false),
      child: AnimatedContainer(
        duration: AppTokens.hoverDuration,
        curve: Curves.easeOut,
        decoration: widget.embedded
            ? BoxDecoration(
                color: _hovered ? const Color(0xFFFAF6F0) : AppTokens.surface,
              )
            : BoxDecoration(
                color: _hovered ? const Color(0xFFFAF6F0) : AppTokens.surface,
                borderRadius: BorderRadius.circular(radius),
                border: Border.all(
                  color: _hovered ? AppTokens.borderStrong : AppTokens.border,
                ),
              ),
        child: Material(
          color: Colors.transparent,
          borderRadius: BorderRadius.circular(radius),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: widget.onOpen,
            hoverColor: Colors.transparent,
            splashColor: AppTokens.ink.withValues(alpha: 0.05),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppTokens.space16,
                    AppTokens.space16,
                    AppTokens.space16,
                    AppTokens.space12,
                  ),
                  child: Row(
                    children: <Widget>[
                      _AuthorAvatar(
                        avatarUri: avatarUri,
                        initial: authorInitial,
                        size: _avatarSize,
                      ),
                      const SizedBox(width: AppTokens.space12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: <Widget>[
                            Text(
                              authorName,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontFamily: AppTokens.bodyFont,
                                fontSize: 14.5,
                                fontWeight: FontWeight.w600,
                                color: AppTokens.ink,
                              ),
                            ),
                            if (metaLine.isNotEmpty) ...<Widget>[
                              const SizedBox(height: 2),
                              Text(
                                metaLine,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                  fontFamily: AppTokens.bodyFont,
                                  fontSize: AppTokens.label,
                                  color: AppTokens.muted,
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppTokens.space16,
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      Text(
                        post.dishName,
                        style: const TextStyle(
                          fontFamily: AppTokens.headingFont,
                          fontSize: 22,
                          fontWeight: FontWeight.w700,
                          letterSpacing: -0.3,
                          height: 1.25,
                          color: AppTokens.ink,
                        ),
                      ),
                      if (isHomemade ||
                          place.isNotEmpty ||
                          priceLabel.isNotEmpty) ...<Widget>[
                        const SizedBox(height: AppTokens.space8),
                        Wrap(
                          spacing: AppTokens.space8,
                          runSpacing: AppTokens.space8,
                          children: <Widget>[
                            if (isHomemade)
                              const AppChip(
                                'Tự nấu · Có công thức',
                                icon: Icons.menu_book_outlined,
                              )
                            else if (place.isNotEmpty)
                              AppChip(place, icon: Icons.storefront_outlined),
                            if (priceLabel.isNotEmpty)
                              AppChip(
                                priceLabel,
                                icon: Icons.payments_outlined,
                              ),
                          ],
                        ),
                      ],
                      if (caption.isNotEmpty) ...<Widget>[
                        const SizedBox(height: AppTokens.space12),
                        Text(
                          caption,
                          maxLines: 4,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontFamily: AppTokens.bodyFont,
                            fontSize: AppTokens.body,
                            height: _captionLineHeight,
                            color: AppTokens.ink,
                          ),
                        ),
                      ],
                      if (isHomemade) ...<Widget>[
                        const SizedBox(height: AppTokens.space12),
                        Container(
                          padding: const EdgeInsets.all(AppTokens.space12),
                          decoration: BoxDecoration(
                            color: AppTokens.canvas,
                            borderRadius: BorderRadius.circular(
                              AppTokens.innerRadius,
                            ),
                            border: Border.all(color: AppTokens.border),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisSize: MainAxisSize.min,
                            children: <Widget>[
                              Text(
                                recipeSummary,
                                style: const TextStyle(
                                  fontSize: AppTokens.label,
                                  fontWeight: FontWeight.w600,
                                  color: AppTokens.ink,
                                ),
                              ),
                              if (recipePreview.isNotEmpty) ...<Widget>[
                                const SizedBox(height: AppTokens.space4),
                                Text(
                                  recipePreview,
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    fontSize: AppTokens.label,
                                    color: AppTokens.muted,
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
                const SizedBox(height: AppTokens.space12),
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppTokens.space16,
                  ),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(AppTokens.innerRadius),
                    child: PhotoCollage(
                      urls: urls,
                      onTap: widget.onOpen,
                      fallbackIndex: widget.index,
                    ),
                  ),
                ),
                if (footerSummary.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(
                      AppTokens.space16,
                      AppTokens.space12,
                      AppTokens.space16,
                      AppTokens.space12,
                    ),
                    child: Row(
                      children: <Widget>[
                        Expanded(
                          child: Text(
                            footerSummary,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: AppTokens.label,
                              fontWeight: FontWeight.w500,
                              color: AppTokens.muted,
                            ),
                          ),
                        ),
                        SlidingArrowCue(
                          hovered: _hovered,
                          size: 17,
                          color: _hovered ? AppTokens.brand : AppTokens.muted,
                        ),
                      ],
                    ),
                  )
                else
                  const SizedBox(height: AppTokens.space16),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

final class _AuthorAvatar extends StatelessWidget {
  const _AuthorAvatar({
    required this.avatarUri,
    required this.initial,
    required this.size,
  });

  final String avatarUri;
  final String initial;
  final double size;

  @override
  Widget build(BuildContext context) {
    if (avatarUri.isEmpty) {
      return _InitialCircle(initial: initial, size: size);
    }
    return ClipOval(
      child: Image.network(
        avatarUri,
        width: size,
        height: size,
        fit: BoxFit.cover,
        errorBuilder:
            (BuildContext context, Object error, StackTrace? stackTrace) {
              return _InitialCircle(initial: initial, size: size);
            },
      ),
    );
  }
}

final class _InitialCircle extends StatelessWidget {
  const _InitialCircle({required this.initial, required this.size});

  final String initial;
  final double size;

  @override
  Widget build(BuildContext context) {
    return CircleAvatar(
      radius: size / 2,
      backgroundColor: ContentTokens.chipBackground,
      child: Text(
        initial,
        style: const TextStyle(
          fontFamily: AppTokens.headingFont,
          fontSize: 16,
          fontWeight: FontWeight.w700,
          color: AppTokens.brand,
        ),
      ),
    );
  }
}
