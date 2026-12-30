import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

final class AppPanel extends StatelessWidget {
  const AppPanel({
    super.key,
    required this.title,
    required this.children,
    this.headerAction,
  });

  final String? title;
  final List<Widget> children;
  final Widget? headerAction;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.all(AppTokens.space12),
      padding: const EdgeInsets.all(AppTokens.space16),
      decoration: BoxDecoration(
        color: AppTokens.surface,
        borderRadius: BorderRadius.circular(AppTokens.panelRadius),
        border: Border.all(color: AppTokens.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          if (title != null) ...[
            Row(
              children: <Widget>[
                Expanded(
                  child: Text(
                    title!,
                    style: const TextStyle(
                      fontSize: AppTokens.titleMobile,
                      fontWeight: FontWeight.w700,
                      color: AppTokens.ink,
                    ),
                  ),
                ),
                if (headerAction != null) ...<Widget>[
                  const SizedBox(width: AppTokens.space8),
                  headerAction!,
                ],
              ],
            ),
            const SizedBox(height: AppTokens.space16),
          ],
          ...children,
        ],
      ),
    );
  }
}
