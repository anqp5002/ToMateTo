import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

final class AppChip extends StatelessWidget {
  const AppChip(this.label, {super.key, this.icon, this.accent = false});

  final String label;
  final IconData? icon;
  final bool accent;

  static const double _chipHeight = 28.0;
  static const double _horizontalPadding = 10.0;

  @override
  Widget build(BuildContext context) {
    return Container(
      constraints: const BoxConstraints(minHeight: _chipHeight),
      padding: const EdgeInsets.symmetric(
        horizontal: _horizontalPadding,
        vertical: 4,
      ),
      decoration: BoxDecoration(
        color: accent ? AppTokens.brandSoft : AppTokens.canvasWarm,
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
        border: Border.all(
          color: accent
              ? AppTokens.brand.withValues(alpha: 0.22)
              : AppTokens.border,
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          if (icon != null) ...<Widget>[
            Icon(
              icon,
              size: 14,
              color: accent ? AppTokens.brand : AppTokens.muted,
            ),
            const SizedBox(width: 5),
          ],
          Flexible(
            child: Text(
              label,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontFamily: AppTokens.bodyFont,
                fontSize: AppTokens.chipSize,
                fontWeight: accent ? FontWeight.w600 : FontWeight.w500,
                color: accent ? AppTokens.brand : AppTokens.ink,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
