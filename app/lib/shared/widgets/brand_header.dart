import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../features/content/content_tokens.dart';
import 'editorial_motion.dart';

final class BrandHomeAction extends InheritedWidget {
  const BrandHomeAction({
    super.key,
    required this.onPressed,
    this.actions = const [],
    required super.child,
  });

  final VoidCallback? onPressed;
  final List<Widget> actions;

  static BrandHomeAction? scope(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<BrandHomeAction>();

  static VoidCallback? of(BuildContext context) => scope(context)?.onPressed;

  @override
  bool updateShouldNotify(BrandHomeAction oldWidget) =>
      onPressed != oldWidget.onPressed || actions != oldWidget.actions;
}

/// Signals to child pages that the Desktop left sidebar is visible (and already
/// hosts the brand mark and primary navigation).
final class BrandShellScope extends InheritedWidget {
  const BrandShellScope({
    super.key,
    required this.hasSidebar,
    required super.child,
  });

  final bool hasSidebar;

  static bool hasDesktopSidebar(BuildContext context) =>
      context
          .dependOnInheritedWidgetOfExactType<BrandShellScope>()
          ?.hasSidebar ??
      false;

  @override
  bool updateShouldNotify(BrandShellScope oldWidget) =>
      hasSidebar != oldWidget.hasSidebar;
}

final class BrandHeader extends StatelessWidget implements PreferredSizeWidget {
  const BrandHeader({
    super.key,
    this.leading,
    this.actions,
    this.desktopBody,
    this.title,
  });

  final Widget? leading;
  final List<Widget>? actions;

  /// Optional custom topbar content rendered on Desktop when the left sidebar
  /// already shows the ToMateTo brand mark.
  final Widget? desktopBody;
  final String? title;

  static PreferredSizeWidget forScreen(
    BuildContext context, {
    required String title,
    Widget? leading,
    List<Widget>? actions,
  }) => BrandHomeAction.scope(context) == null
      ? AppBar(title: Text(title), leading: leading, actions: actions)
      : BrandHeader(title: title, leading: leading, actions: actions);

  @override
  Size get preferredSize => const Size.fromHeight(ContentTokens.headerHeight);

  @override
  Widget build(BuildContext context) {
    final bool hasSidebar = BrandShellScope.hasDesktopSidebar(context);
    if (hasSidebar && desktopBody != null) {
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
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppTokens.space24,
                ),
                child: desktopBody,
              ),
            ),
          ),
        ),
      );
    }

    final scope = BrandHomeAction.scope(context);
    final goHome = scope?.onPressed;
    final headerActions = [...?actions, ...?scope?.actions];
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
              color: AppTokens.brand,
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
                  child: hasSidebar
                      ? Align(
                          alignment: Alignment.centerLeft,
                          child: Text(
                            title ?? '',
                            overflow: TextOverflow.ellipsis,
                          ),
                        )
                      : goHome == null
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
                if (headerActions.isNotEmpty) ...<Widget>[
                  ...headerActions,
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
