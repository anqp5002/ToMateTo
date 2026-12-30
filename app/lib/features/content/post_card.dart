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

  static const double _avatarSize = 40;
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
    final String metaLine = <String>[if (timeLabel.isNotEmpty) timeLabel]
        .join(' · ');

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
    final String imageCountLabel = urls.isNotEmpty ? '${urls.length} ảnh' : '';
    final String footerSummary = urls.isEmpty && isHomemade
        ? 'Có công thức'
        : '';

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
                // 1. Author header row
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppTokens.space16,
                    14,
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
                                fontSize: 15,
                                fontWeight: FontWeight.w700,
                                color: AppTokens.ink,
                              ),
                            ),
                            if (place.isEmpty && isHomemade) ...<Widget>[
                              const SizedBox(height: 2),
                              Row(
                                children: <Widget>[
                                  if (timeLabel.isNotEmpty) ...<Widget>[
                                    Text(
                                      timeLabel,
                                      style: const TextStyle(
                                        fontFamily: AppTokens.bodyFont,
                                        fontSize: AppTokens.label,
                                        color: AppTokens.muted,
                                      ),
                                    ),
                                    const Text(
                                      ' · ',
                                      style: TextStyle(
                                        fontFamily: AppTokens.bodyFont,
                                        fontSize: AppTokens.label,
                                        color: AppTokens.muted,
                                      ),
                                    ),
                                  ],
                                  const Flexible(
                                    child: Text(
                                      'Tự nấu tại nhà',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        fontFamily: AppTokens.bodyFont,
                                        fontSize: AppTokens.label,
                                        color: AppTokens.muted,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ] else if (metaLine.isNotEmpty) ...<Widget>[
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
                      const Icon(
                        Icons.more_horiz_rounded,
                        size: 20,
                        color: AppTokens.muted,
                      ),
                    ],
                  ),
                ),

                // 2. Hero full-bleed photo immediately below author header
                //    with dark warm pill overlays for price & photo count.
                if (urls.isNotEmpty)
                  Stack(
                    children: <Widget>[
                      PhotoCollage(
                        urls: urls,
                        onTap: widget.onOpen,
                        fallbackIndex: widget.index,
                      ),
                      if (imageCountLabel.isNotEmpty)
                        Positioned(
                          top: AppTokens.space12,
                          right: AppTokens.space12,
                          child: _PhotoOverlayPill(label: imageCountLabel),
                        ),
                      if (priceLabel.isNotEmpty)
                        Positioned(
                          bottom: AppTokens.space12,
                          left: AppTokens.space12,
                          child: _PhotoOverlayPill(label: priceLabel),
                        ),
                    ],
                  ),

                // 3. Editorial heading, prose caption & place/recipe chip below photo
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppTokens.space16,
                    14,
                    AppTokens.space16,
                    14,
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      Text(
                        post.dishName,
                        style: const TextStyle(
                          fontFamily: AppTokens.headingFont,
                          fontSize: 23,
                          fontWeight: FontWeight.w700,
                          letterSpacing: -0.35,
                          height: 1.24,
                          color: AppTokens.ink,
                        ),
                      ),
                      if (caption.isNotEmpty) ...<Widget>[
                        const SizedBox(height: 6),
                        Text(
                          caption,
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontFamily: AppTokens.bodyFont,
                            fontSize: 15,
                            height: _captionLineHeight,
                            color: Color(0xFF4A4139),
                          ),
                        ),
                      ],
                      if (isHomemade ||
                          place.isNotEmpty ||
                          (urls.isEmpty && priceLabel.isNotEmpty)) ...<Widget>[
                        const SizedBox(height: 10),
                        Wrap(
                          spacing: AppTokens.space8,
                          runSpacing: AppTokens.space8,
                          children: <Widget>[
                            if (isHomemade)
                              const _HomemadePill(
                                label: 'Tự nấu · Có công thức',
                              )
                            else if (place.isNotEmpty)
                              AppChip(place, icon: Icons.location_on_outlined),
                            if (urls.isEmpty && priceLabel.isNotEmpty)
                              AppChip(
                                priceLabel,
                                icon: Icons.payments_outlined,
                              ),
                          ],
                        ),
                      ],
                      if (isHomemade) ...<Widget>[
                        const SizedBox(height: 10),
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
                      if (footerSummary.isNotEmpty) ...<Widget>[
                        const SizedBox(height: AppTokens.space8),
                        Row(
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
                              size: 16,
                              color: _hovered
                                  ? AppTokens.brand
                                  : AppTokens.muted,
                            ),
                          ],
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

final class _PhotoOverlayPill extends StatelessWidget {
  const _PhotoOverlayPill({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: AppTokens.ink.withValues(alpha: 0.78),
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 5),
        child: Text(
          label,
          style: const TextStyle(
            fontFamily: AppTokens.bodyFont,
            fontSize: 12.5,
            fontWeight: FontWeight.w600,
            color: AppTokens.surface,
          ),
        ),
      ),
    );
  }
}

final class _HomemadePill extends StatelessWidget {
  const _HomemadePill({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: AppTokens.successBackground,
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
        border: Border.all(color: AppTokens.success.withValues(alpha: 0.25)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          const Icon(
            Icons.menu_book_outlined,
            size: 14,
            color: AppTokens.success,
          ),
          const SizedBox(width: 5),
          Text(
            label,
            style: const TextStyle(
              fontFamily: AppTokens.bodyFont,
              fontSize: AppTokens.chipSize,
              fontWeight: FontWeight.w600,
              color: AppTokens.success,
            ),
          ),
        ],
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
    final Widget inner = avatarUri.isEmpty
        ? _InitialCircle(initial: initial, size: size)
        : ClipOval(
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
    return Container(
      padding: const EdgeInsets.all(1.5),
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        border: Border.all(color: AppTokens.brandSoft, width: 1.5),
      ),
      child: inner,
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
