import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../features/content/content_tokens.dart';

final class AppChip extends StatelessWidget {
  const AppChip(this.label, {super.key});

  final String label;

  static const double _chipHeight = 26.0;
  static const double _horizontalPadding = 10.0;

  @override
  Widget build(BuildContext context) {
    return Container(
      constraints: const BoxConstraints(minHeight: _chipHeight),
      padding: const EdgeInsets.symmetric(horizontal: _horizontalPadding),
      decoration: BoxDecoration(
        color: ContentTokens.chipBackground,
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Flexible(
            child: Text(
              label,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                fontSize: AppTokens.chipSize,
                color: AppTokens.ink,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
