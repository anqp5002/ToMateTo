import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import 'taste_models.dart';

/// Keep the ordinal scale together. Null delegates to the saved profile in
/// meal mode and removes the axis in profile mode. Zero is an explicit choice.
class TasteScale extends StatelessWidget {
  const TasteScale({
    super.key,
    required this.axis,
    required this.value,
    required this.onChanged,
    this.allowSkip = true,
    this.enabled = true,
  });
  final TasteAxis axis;
  final int? value;
  final ValueChanged<int?> onChanged;
  final bool allowSkip;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    const skipLabel = 'Bỏ qua';
    final scale = MediaQuery.textScalerOf(context);
    Widget option(int? level) {
      final selected = value == level;
      final label = level == null ? skipLabel : '$level';
      final description = level == null ? skipLabel : tasteLevelLabel(level);
      return Semantics(
        selected: selected,
        inMutuallyExclusiveGroup: true,
        child: TextButton(
          onPressed: enabled ? () => onChanged(level) : null,
          style: TextButton.styleFrom(
            backgroundColor: selected
                ? (level == null ? AppTokens.brandSoft : AppTokens.selected)
                : Colors.transparent,
            foregroundColor: selected && level == null
                ? AppTokens.brand
                : AppTokens.ink,
            minimumSize: const Size(48, 48),
            padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
            ),
          ),
          child: Text(
            label,
            semanticsLabel: '${axis.label}, $description',
            textAlign: TextAlign.center,
            style: TextStyle(
              fontSize: 14,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
            ),
          ),
        ),
      );
    }

    return LayoutBuilder(
      builder: (context, box) {
        final skipWidth = scale.scale(14) * 4.4 + 12;
        final inline = box.maxWidth >= 240 + skipWidth + 8;
        final digits = Material(
          color: AppTokens.canvasWarm,
          borderRadius: BorderRadius.circular(12),
          child: Row(
            children: [for (var i = 0; i < 5; i++) Expanded(child: option(i))],
          ),
        );
        if (!allowSkip && box.maxWidth >= 240) return digits;
        if (allowSkip && inline) {
          return Row(
            children: [
              Expanded(child: digits),
              const SizedBox(width: 8),
              SizedBox(width: skipWidth, child: option(null)),
            ],
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            if (box.maxWidth < 240)
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: SizedBox(width: 240, child: digits),
              )
            else
              digits,
            if (allowSkip) ...[const SizedBox(height: 4), option(null)],
          ],
        );
      },
    );
  }
}
