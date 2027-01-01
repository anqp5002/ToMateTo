import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import 'meal_ranking.dart';
import 'taste_controls.dart';
import 'taste_models.dart';
import 'taste_session_controller.dart';

export 'meal_ranking.dart';

class MealStrip extends StatelessWidget {
  const MealStrip({
    super.key,
    required this.options,
    required this.selected,
    required this.onSelect,
    required this.resolveImageUri,
  });
  final List<TasteHit> options;
  final String? selected;
  final ValueChanged<String?> onSelect;
  final Uri Function(String) resolveImageUri;
  @override
  Widget build(BuildContext context) {
    Widget option(TasteHit? hit) {
      final active = hit?.token == selected;
      final name = hit?.post.dishName ?? 'Tất cả';
      return Padding(
        padding: const EdgeInsets.only(right: 12, top: 8, bottom: 12),
        child: DecoratedBox(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(32),
            boxShadow: const [
              BoxShadow(
                color: Color(0x110D1330),
                offset: Offset(0, 5),
                blurRadius: 14,
              ),
            ],
          ),
          child: Material(
            color: active ? AppTokens.selected : AppTokens.surface,
            borderRadius: BorderRadius.circular(32),
            child: Semantics(
              selected: active,
              button: true,
              child: InkWell(
                borderRadius: BorderRadius.circular(32),
                onTap: () => onSelect(hit?.token),
                child: Container(
                  constraints: const BoxConstraints(minHeight: 52),
                  padding: const EdgeInsets.fromLTRB(6, 5, 16, 5),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      ClipOval(
                        child: SizedBox.square(
                          dimension: 38,
                          child: hit == null
                              ? const ColoredBox(
                                  color: AppTokens.surface,
                                  child: Icon(
                                    Icons.local_fire_department_rounded,
                                    color: AppTokens.accent,
                                    size: 25,
                                  ),
                                )
                              : _PostImage(
                                  hit: hit,
                                  resolveImageUri: resolveImageUri,
                                  small: true,
                                ),
                        ),
                      ),
                      const SizedBox(width: 9),
                      ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 150),
                        child: Text(
                          name,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                            color: AppTokens.ink,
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
      );
    }

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: 2),
      child: Row(
        children: [option(null), for (final h in options.take(8)) option(h)],
      ),
    );
  }
}

class _PostImage extends StatelessWidget {
  const _PostImage({
    required this.hit,
    required this.resolveImageUri,
    this.small = false,
  });
  final TasteHit hit;
  final Uri Function(String) resolveImageUri;
  final bool small;
  @override
  Widget build(BuildContext context) {
    final images = hit.post.images;
    final raw = images.isEmpty ? null : images.first['url'];
    final fallback = ColoredBox(
      color: AppTokens.brandSoft,
      child: Center(
        child: Icon(
          hit.post.json['recipe'] is Map
              ? Icons.soup_kitchen_outlined
              : Icons.ramen_dining_outlined,
          color: AppTokens.brand,
          size: small ? 19 : 44,
        ),
      ),
    );
    if (raw is! String || raw.trim().isEmpty) return fallback;
    final url = resolveImageUri(raw).toString();
    return Image.network(
      url,
      fit: BoxFit.cover,
      cacheWidth: small ? 128 : 1000,
      excludeFromSemantics: true,
      errorBuilder: (_, _, _) => fallback,
    );
  }
}

class TodayPick extends StatelessWidget {
  const TodayPick({
    super.key,
    required this.hit,
    required this.session,
    required this.resolveImageUri,
    required this.onOpen,
    this.onOpenRecipe,
    required this.onHide,
    this.alternative,
    this.onChange,
    this.onBack,
    required this.first,
    this.reason,
    this.actions,
    this.featured = true,
  });
  final TasteHit hit;
  final TasteHit? alternative;
  final TasteSessionController session;
  final Uri Function(String) resolveImageUri;
  final VoidCallback onOpen;
  final VoidCallback? onOpenRecipe;
  final VoidCallback onHide;
  final VoidCallback? onChange;
  final VoidCallback? onBack;
  final bool first;
  final bool featured;
  final String? reason;
  final Widget? actions;
  @override
  Widget build(BuildContext context) {
    final post = hit.post;
    final recipe = post.json['recipe'] is Map;
    final place = post.json['restaurant'];
    final who = place is Map ? place['name'] : post.author['displayName'];
    final photo = post.images.isNotEmpty;
    final range = mealRange(hit, session);
    final other = alternative;
    final alt = other == null ? null : mealRange(other, session);
    final label = hit.matchScore == null
        ? 'Đang nổi'
        : hit.evidence == TasteEvidence.supported &&
              hit.missingAxes.isEmpty &&
              hit.matchScore! >= 75
        ? 'Món hợp gu hôm nay'
        : 'Gợi ý cho bữa này';
    final selectedReason = reason ?? hit.shortReasonText();
    final detail = range != null && hit.missingAxes.isNotEmpty
        ? 'Tính cả vị còn thiếu, điểm có thể từ ${range.low.floor()} đến ${range.high.ceil()}/100'
        : first &&
              range != null &&
              alt != null &&
              other != null &&
              alt.low < range.low &&
              other.missingAxes.isNotEmpty &&
              other.matchScore! > hit.matchScore!
        ? '${other.post.dishName} còn thiếu thông tin về độ ${other.missingAxes.map((a) => a.label.toLowerCase()).join(", ")}, nên điểm có thể giảm còn ${alt.low.toStringAsFixed(2).replaceAll(".", ",")}/100'
        : null;
    void why() => showTasteExplanationSheet(
      context,
      hit: hit,
      detail: detail,
      reason: selectedReason,
      hide: onHide,
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (featured)
          Row(
            children: [
              Expanded(
                child: Text(
                  label,
                  style: const TextStyle(
                    fontSize: 19,
                    fontWeight: FontWeight.w600,
                    letterSpacing: -.4,
                  ),
                ),
              ),
              if (onBack != null)
                IconButton(
                  tooltip: 'Về món đầu',
                  icon: const Icon(Icons.undo_rounded),
                  onPressed: onBack,
                ),
              if (onChange != null)
                TextButton.icon(
                  onPressed: onChange,
                  iconAlignment: IconAlignment.end,
                  label: const Text('Đổi món'),
                  icon: const Icon(Icons.chevron_right_rounded, size: 18),
                  style: TextButton.styleFrom(
                    foregroundColor: AppTokens.ink,
                    padding: const EdgeInsets.only(left: 10),
                    minimumSize: const Size(48, 48),
                  ),
                ),
            ],
          ),
        InkWell(
          onTap: onOpen,
          borderRadius: BorderRadius.circular(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (photo) ...[
                ClipRRect(
                  borderRadius: BorderRadius.circular(14),
                  child: AspectRatio(
                    aspectRatio: featured ? 2.05 : 2.25,
                    child: _PostImage(
                      hit: hit,
                      resolveImageUri: resolveImageUri,
                    ),
                  ),
                ),
                const SizedBox(height: 10),
              ],
              Row(
                children: [
                  if (!photo) ...[
                    ClipRRect(
                      borderRadius: BorderRadius.circular(12),
                      child: SizedBox.square(
                        dimension: 62,
                        child: _PostImage(
                          hit: hit,
                          resolveImageUri: resolveImageUri,
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                  ],
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          post.dishName,
                          style: TextStyle(
                            fontSize: featured ? 20 : 18,
                            fontWeight: FontWeight.w600,
                            height: 1.32,
                            letterSpacing: -.35,
                          ),
                        ),
                        if (who is String && who.trim().isNotEmpty) ...[
                          const SizedBox(height: 3),
                          Text(
                            who,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              color: AppTokens.muted,
                              fontSize: 13,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  IconButton(
                    onPressed: why,
                    tooltip: 'Vì sao chọn món này?',
                    icon: const Icon(
                      Icons.more_horiz_rounded,
                      color: AppTokens.ink,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
        if (featured && hit.matchScore != null && hit.matchedAxes.isNotEmpty)
          InkWell(
            onTap: why,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 9),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Padding(
                    padding: EdgeInsets.only(top: 1),
                    child: Icon(
                      Icons.restaurant_rounded,
                      size: 18,
                      color: AppTokens.accent,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      selectedReason,
                      style: const TextStyle(
                        fontSize: 14,
                        height: 1.45,
                        color: AppTokens.ink,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        if (featured)
          Row(
            children: [
              Expanded(
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: recipe ? onOpenRecipe ?? onOpen : onOpen,
                    icon: Icon(
                      recipe
                          ? Icons.menu_book_outlined
                          : Icons.arrow_forward_rounded,
                      size: 18,
                    ),
                    iconAlignment: IconAlignment.end,
                    label: Text(recipe ? 'Xem công thức' : 'Xem món'),
                    style: TextButton.styleFrom(
                      padding: EdgeInsets.zero,
                      minimumSize: const Size(48, 48),
                    ),
                  ),
                ),
              ),
              IconButton(
                onPressed: onHide,
                tooltip: 'Không quan tâm',
                icon: const Icon(
                  Icons.visibility_off_outlined,
                  size: 19,
                  color: AppTokens.muted,
                ),
              ),
            ],
          ),
        ?actions,
      ],
    );
  }
}
