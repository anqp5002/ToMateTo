import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../features/content/content_tokens.dart';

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

final class BrandHeader extends StatelessWidget implements PreferredSizeWidget {
  const BrandHeader({super.key, this.leading, this.actions});

  final Widget? leading;
  final List<Widget>? actions;

  static PreferredSizeWidget forScreen(
    BuildContext context, {
    required String title,
    Widget? leading,
    List<Widget>? actions,
  }) {
    if (BrandHomeAction.scope(context) != null) {
      return BrandHeader(leading: leading, actions: actions);
    }
    return AppBar(title: Text(title), leading: leading, actions: actions);
  }

  @override
  Size get preferredSize => const Size.fromHeight(ContentTokens.headerHeight);

  @override
  Widget build(BuildContext context) {
    final scope = BrandHomeAction.scope(context);
    final goHome = scope?.onPressed;
    final headerActions = [...?actions, ...?scope?.actions];
    const wordmark = Text(
      'ToMateTo',
      overflow: TextOverflow.ellipsis,
      style: TextStyle(
        fontSize: AppTokens.brandSize,
        fontWeight: FontWeight.w800,
        color: AppTokens.brand,
      ),
    );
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
                Expanded(
                  child: goHome == null
                      ? const _BrandMark(label: wordmark)
                      : Align(
                          alignment: Alignment.centerLeft,
                          child: Tooltip(
                            message: 'Tải lại bảng tin',
                            child: TextButton(
                              style: TextButton.styleFrom(
                                padding: EdgeInsets.zero,
                                minimumSize: const Size(0, AppTokens.minTouch),
                              ),
                              onPressed: goHome,
                              child: const _BrandMark(label: wordmark),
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

class _BrandMark extends StatelessWidget {
  const _BrandMark({required this.label});

  final Widget label;

  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      const CustomPaint(size: Size.square(25), painter: _TomatoMark()),
      const SizedBox(width: AppTokens.space4),
      Flexible(child: label),
    ],
  );
}

class _TomatoMark extends CustomPainter {
  const _TomatoMark();

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 32, size.height / 32);
    canvas.drawOval(
      const Rect.fromLTWH(2, 8, 28, 22),
      Paint()..color = AppTokens.brand,
    );
    canvas.drawOval(
      const Rect.fromLTWH(6, 12, 8, 9),
      Paint()..color = const Color(0xFFCE5340),
    );
    final leaf = Path()
      ..moveTo(16, 11)
      ..quadraticBezierTo(11, 10, 7, 5)
      ..quadraticBezierTo(12, 4, 15, 7)
      ..lineTo(15, 2)
      ..lineTo(17, 2)
      ..lineTo(17, 7)
      ..quadraticBezierTo(20, 4, 25, 5)
      ..quadraticBezierTo(21, 10, 16, 11)
      ..close();
    canvas.drawPath(leaf, Paint()..color = const Color(0xFF42683C));
  }

  @override
  bool shouldRepaint(covariant _TomatoMark oldDelegate) => false;
}
