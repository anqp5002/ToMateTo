import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../features/content/content_tokens.dart';

final class BrandHeader extends StatelessWidget implements PreferredSizeWidget {
  const BrandHeader({super.key, this.leading, this.actions});

  final Widget? leading;
  final List<Widget>? actions;

  @override
  Size get preferredSize => const Size.fromHeight(ContentTokens.headerHeight);

  @override
  Widget build(BuildContext context) {
    final bool canPop = Navigator.canPop(context);
    final Widget? leadingWidget =
        leading ??
        (canPop
            ? IconButton(
                onPressed: () => Navigator.maybePop(context),
                icon: const Icon(Icons.arrow_back, color: AppTokens.ink),
                tooltip: 'Quay lại',
              )
            : null);

    return Material(
      color: AppTokens.surface,
      child: DecoratedBox(
        decoration: const BoxDecoration(
          color: AppTokens.surface,
          border: Border(bottom: BorderSide(color: AppTokens.border)),
        ),
        child: SafeArea(
          bottom: false,
          child: SizedBox(
            height: ContentTokens.headerHeight,
            child: Row(
              children: <Widget>[
                if (leadingWidget != null)
                  Padding(
                    padding: const EdgeInsets.only(left: AppTokens.space4),
                    child: leadingWidget,
                  )
                else
                  const SizedBox(width: AppTokens.space16),
                const Expanded(
                  child: Text(
                    '🍅 ToMateTo',
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: AppTokens.brandSize,
                      fontWeight: FontWeight.w800,
                      color: AppTokens.brand,
                    ),
                  ),
                ),
                if (actions != null && actions!.isNotEmpty) ...<Widget>[
                  ...actions!,
                  const SizedBox(width: AppTokens.space8),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
