import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../core/transport/transport_response.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_chip.dart';
import 'content_tokens.dart';
import 'photo_collage.dart';

final class PostCard extends StatefulWidget {
  const PostCard({
    super.key,
    required this.post,
    required this.onOpen,
    this.imageUrls = const <String>[],
    this.resolveImageUri,
    this.actions,
    this.index = 0,
  });

  final PostData post;
  final List<String> imageUrls;
  final Uri Function(String)? resolveImageUri;
  final Widget? actions;
  final VoidCallback onOpen;
  final int index;

  @override
  State<PostCard> createState() => _PostCardState();
}

final class _PostCardState extends State<PostCard> {
  bool _hovered = false;

  static const double _avatarSize = 40;
  static const double _captionLineHeight = 1.5;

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
    final String metaLine = timeLabel;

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
        : (isHomemade ? 'Có công thức' : '');

    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hovered = true),
      onExit: (_) => setState(() => _hovered = false),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 160),
        curve: Curves.easeOut,
        decoration: BoxDecoration(
          color: _hovered ? ContentTokens.white : AppTokens.surface,
          borderRadius: BorderRadius.circular(AppTokens.controlRadius),
          border: Border.all(
            color: _hovered
                ? AppTokens.brand.withValues(alpha: 0.45)
                : AppTokens.border,
          ),
          boxShadow: <BoxShadow>[
            BoxShadow(
              color: AppTokens.ink.withValues(alpha: _hovered ? 0.14 : 0.06),
              blurRadius: _hovered ? 16 : 8,
              offset: Offset(0, _hovered ? 4 : 2),
            ),
          ],
        ),
        child: Material(
          color: Colors.transparent,
          borderRadius: BorderRadius.circular(AppTokens.controlRadius),
          clipBehavior: Clip.antiAlias,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              InkWell(
                onTap: widget.onOpen,
                hoverColor: AppTokens.brand.withValues(alpha: 0.03),
                splashColor: AppTokens.brand.withValues(alpha: 0.08),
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
                                    fontSize: AppTokens.body,
                                    fontWeight: FontWeight.w700,
                                    color: AppTokens.ink,
                                  ),
                                ),
                                if (metaLine.isNotEmpty) ...<Widget>[
                                  const SizedBox(height: AppTokens.space4),
                                  Text(
                                    metaLine,
                                    maxLines: 1,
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
                              fontSize: AppTokens.section,
                              fontWeight: FontWeight.w700,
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
                                  const AppChip('Tự nấu · Có công thức')
                                else if (place.isNotEmpty)
                                  AppChip(place),
                                if (priceLabel.isNotEmpty) AppChip(priceLabel),
                              ],
                            ),
                          ],
                          if (caption.isNotEmpty) ...<Widget>[
                            const SizedBox(height: AppTokens.space8),
                            Text(
                              caption,
                              maxLines: 4,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontSize: AppTokens.body,
                                height: _captionLineHeight,
                                color: AppTokens.ink,
                              ),
                            ),
                          ],
                          if (isHomemade) ...<Widget>[
                            const SizedBox(height: AppTokens.space8),
                            Container(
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
                    if (urls.isNotEmpty) ...[
                      const SizedBox(height: AppTokens.space12),
                      PhotoCollage(urls: urls, onTap: widget.onOpen),
                    ] else
                      const SizedBox(height: AppTokens.space12),
                    if (footerSummary.isNotEmpty) ...<Widget>[
                      const Divider(
                        height: 1,
                        thickness: 1,
                        color: AppTokens.border,
                      ),
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppTokens.space16,
                          vertical: AppTokens.space12,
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
                                  color: AppTokens.muted,
                                ),
                              ),
                            ),
                            AnimatedOpacity(
                              duration: const Duration(milliseconds: 160),
                              opacity: _hovered ? 1 : 0,
                              child: const Icon(
                                Icons.arrow_forward_rounded,
                                size: 18,
                                color: AppTokens.brand,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              if (widget.actions case final actions?) ...[
                const Divider(height: 1, color: AppTokens.border),
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppTokens.space12,
                  ),
                  child: actions,
                ),
              ],
            ],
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
          fontSize: AppTokens.body,
          fontWeight: FontWeight.w700,
          color: AppTokens.brand,
        ),
      ),
    );
  }
}
