import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../features/content/content_tokens.dart';
import 'editorial_motion.dart';

final class BrandHomeAction extends InheritedWidget {
  const BrandHomeAction({
    super.key,
    required this.onPressed,
    required super.child,
  });

  final VoidCallback? onPressed;

  static VoidCallback? of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<BrandHomeAction>()?.onPressed;

  @override
  bool updateShouldNotify(BrandHomeAction oldWidget) =>
      onPressed != oldWidget.onPressed;
}

final class BrandHeader extends StatelessWidget implements PreferredSizeWidget {
  const BrandHeader({super.key, this.leading, this.actions});

  final Widget? leading;
  final List<Widget>? actions;

  @override
  Size get preferredSize => const Size.fromHeight(ContentTokens.headerHeight);

  @override
  Widget build(BuildContext context) {
    final goHome = BrandHomeAction.of(context);
    const Widget wordmark = Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        EditorialBrandMark(size: 30),
        SizedBox(width: AppTokens.space8),
        Flexible(
          child: Text(
            'ToMateTo',
            overflow: TextOverflow.ellipsis,
            style: TextStyle(
              fontFamily: AppTokens.headingFont,
              fontSize: AppTokens.brandSize,
              fontWeight: FontWeight.w700,
              letterSpacing: -0.4,
              color: AppTokens.ink,
            ),
          ),
        ),
      ],
    );
    final bool canPop = Navigator.canPop(context);
    final Widget? leadingWidget =
        leading ??
        (canPop
            ? IconButton(
                onPressed: () => Navigator.maybePop(context),
                icon: const Icon(
                  Icons.arrow_back_rounded,
                  color: AppTokens.ink,
                ),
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
                Expanded(
                  child: goHome == null
                      ? wordmark
                      : Align(
                          alignment: Alignment.centerLeft,
                          child: Tooltip(
                            message: 'Tải lại bảng tin',
                            child: TextButton(
                              style: TextButton.styleFrom(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: AppTokens.space4,
                                ),
                                minimumSize: const Size(0, AppTokens.minTouch),
                              ),
                              onPressed: goHome,
                              child: wordmark,
                            ),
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
