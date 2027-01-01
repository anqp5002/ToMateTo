import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

/// Classic ToMateTo tomato brand mark (merged from c19a895 onto 0c5f496).
final class EditorialBrandMark extends StatelessWidget {
  const EditorialBrandMark({super.key, this.size = 30});

  final double size;

  @override
  Widget build(BuildContext context) {
    return CustomPaint(
      size: Size.square(size),
      painter: const _TomatoPainter(),
    );
  }
}

// A vector mark renders consistently even on devices with no color emoji font.
class _TomatoPainter extends CustomPainter {
  const _TomatoPainter();
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.scale(size.width / 32, size.height / 32);
    final body = Path()
      ..moveTo(16, 8)
      ..cubicTo(8, 4, 1, 10, 1.6, 17)
      ..cubicTo(2, 24, 8, 30, 15.9, 29)
      ..cubicTo(24, 30, 30, 24, 30.4, 17)
      ..cubicTo(31, 10, 24, 4, 16, 8)
      ..close();
    canvas.drawPath(body, Paint()..color = const Color(0xFFF54B24));
    final leaves = Path()
      ..moveTo(15, 8)
      ..quadraticBezierTo(11, 7, 9, 2)
      ..quadraticBezierTo(15, 2, 16, 6)
      ..quadraticBezierTo(18, 1, 23, 1.5)
      ..quadraticBezierTo(22, 5, 18, 7)
      ..quadraticBezierTo(23, 6, 25, 10)
      ..lineTo(18, 9)
      ..lineTo(15.5, 13)
      ..lineTo(14, 9)
      ..lineTo(7.5, 10)
      ..quadraticBezierTo(10, 7, 15, 8)
      ..close();
    canvas.drawPath(leaves, Paint()..color = const Color(0xFF28704C));
    canvas.drawPath(
      Path()
        ..moveTo(6, 17)
        ..quadraticBezierTo(6, 14, 8.5, 13),
      Paint()
        ..color = Colors.white
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2
        ..strokeCap = StrokeCap.round,
    );
    canvas.restore();
  }

  @override
  bool shouldRepaint(_TomatoPainter oldDelegate) => false;
}

/// Restrained staggered fade + 10px upward slide on first mount (ease-out, zero bounce).
/// Bounded duration guarantees deterministic completion in widget tests.
final class EditorialEntrance extends StatefulWidget {
  const EditorialEntrance({super.key, required this.child, this.index = 0});

  final Widget child;
  final int index;

  @override
  State<EditorialEntrance> createState() => _EditorialEntranceState();
}

final class _EditorialEntranceState extends State<EditorialEntrance>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  late final Animation<double> _opacity;
  late final Animation<Offset> _slide;

  @override
  void initState() {
    super.initState();
    final int clamped = widget.index.clamp(0, 5);
    final int delayMs = clamped * 45;
    final int totalMs = delayMs + AppTokens.entranceDuration.inMilliseconds;
    _controller = AnimationController(
      vsync: this,
      duration: Duration(milliseconds: totalMs),
    );
    final double start = delayMs / totalMs;
    final CurvedAnimation curved = CurvedAnimation(
      parent: _controller,
      curve: Interval(start, 1, curve: Curves.easeOutCubic),
    );
    _opacity = curved;
    _slide = Tween<Offset>(
      begin: const Offset(0, 0.03),
      end: Offset.zero,
    ).animate(curved);
    _controller.forward();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return FadeTransition(
      opacity: _opacity,
      child: SlideTransition(position: _slide, child: widget.child),
    );
  }
}

/// Subtle hover container: darkens 1px border & shifts background 3-5% in 170ms.
/// Strictly NO scale transform.
final class EditorialHoverSurface extends StatefulWidget {
  const EditorialHoverSurface({
    super.key,
    required this.builder,
    this.onTap,
    this.borderRadius = AppTokens.panelRadius,
    this.baseColor = AppTokens.surface,
    this.hoverColor = const Color(0xFFFAF5EE),
    this.borderColor = AppTokens.border,
    this.hoverBorderColor = AppTokens.borderStrong,
  });

  final Widget Function(BuildContext context, bool hovered) builder;
  final VoidCallback? onTap;
  final double borderRadius;
  final Color baseColor;
  final Color hoverColor;
  final Color borderColor;
  final Color hoverBorderColor;

  @override
  State<EditorialHoverSurface> createState() => _EditorialHoverSurfaceState();
}

final class _EditorialHoverSurfaceState extends State<EditorialHoverSurface> {
  bool _hovered = false;

  @override
  Widget build(BuildContext context) {
    final bool interactive = widget.onTap != null;
    final Widget surface = AnimatedContainer(
      duration: AppTokens.hoverDuration,
      curve: Curves.easeOut,
      decoration: BoxDecoration(
        color: _hovered && interactive ? widget.hoverColor : widget.baseColor,
        borderRadius: BorderRadius.circular(widget.borderRadius),
        border: Border.all(
          color: _hovered && interactive
              ? widget.hoverBorderColor
              : widget.borderColor,
        ),
      ),
      child: Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(widget.borderRadius),
        clipBehavior: Clip.antiAlias,
        child: interactive
            ? InkWell(
                onTap: widget.onTap,
                hoverColor: Colors.transparent,
                splashColor: AppTokens.ink.withValues(alpha: 0.05),
                child: widget.builder(context, _hovered),
              )
            : widget.builder(context, false),
      ),
    );
    if (!interactive) return surface;
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hovered = true),
      onExit: (_) => setState(() => _hovered = false),
      child: surface,
    );
  }
}

/// Sliding trailing arrow cue (shifts 4px right on hover, 170ms ease-out).
final class SlidingArrowCue extends StatelessWidget {
  const SlidingArrowCue({
    super.key,
    required this.hovered,
    this.icon = Icons.arrow_forward_rounded,
    this.color,
    this.size = 18,
  });

  final bool hovered;
  final IconData icon;
  final Color? color;
  final double size;

  @override
  Widget build(BuildContext context) {
    return AnimatedPadding(
      duration: AppTokens.hoverDuration,
      curve: Curves.easeOut,
      padding: EdgeInsets.only(left: hovered ? 4 : 0, right: hovered ? 0 : 4),
      child: Icon(
        icon,
        size: size,
        color: color ?? (hovered ? AppTokens.brand : AppTokens.muted),
      ),
    );
  }
}

/// Calm layout-matched skeleton block (no infinite ticker so widget tests settle cleanly).
final class EditorialSkeletonBox extends StatelessWidget {
  const EditorialSkeletonBox({
    super.key,
    this.width = double.infinity,
    required this.height,
    this.radius = AppTokens.innerRadius,
  });

  final double width;
  final double height;
  final double radius;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        color: AppTokens.canvasWarm,
        borderRadius: BorderRadius.circular(radius),
      ),
    );
  }
}

/// Layout-matched skeleton cards for feed initial loading.
final class EditorialFeedSkeleton extends StatelessWidget {
  const EditorialFeedSkeleton({super.key, this.count = 2});

  final int count;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Đang tải bảng tin',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          for (int i = 0; i < count; i++) ...<Widget>[
            Container(
              padding: const EdgeInsets.all(AppTokens.space16),
              decoration: BoxDecoration(
                color: AppTokens.surface,
                borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                border: Border.all(color: AppTokens.border),
              ),
              child: const Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      EditorialSkeletonBox(width: 40, height: 40, radius: 99),
                      SizedBox(width: AppTokens.space12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: <Widget>[
                            EditorialSkeletonBox(width: 140, height: 14),
                            SizedBox(height: 6),
                            EditorialSkeletonBox(width: 100, height: 12),
                          ],
                        ),
                      ),
                    ],
                  ),
                  SizedBox(height: AppTokens.space12),
                  EditorialSkeletonBox(width: 210, height: 22),
                  SizedBox(height: AppTokens.space8),
                  EditorialSkeletonBox(height: 14),
                  SizedBox(height: 6),
                  EditorialSkeletonBox(width: 280, height: 14),
                  SizedBox(height: AppTokens.space12),
                  EditorialSkeletonBox(
                    height: 220,
                    radius: AppTokens.innerRadius,
                  ),
                ],
              ),
            ),
            if (i < count - 1) const SizedBox(height: AppTokens.space16),
          ],
        ],
      ),
    );
  }
}

/// Layout-matched skeleton for Post Detail loading (DOC 6.3-A MH-07).
final class EditorialDetailSkeleton extends StatelessWidget {
  const EditorialDetailSkeleton({super.key});

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Đang tải chi tiết bài viết',
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1040),
          child: Padding(
            padding: const EdgeInsets.all(AppTokens.space24),
            child: LayoutBuilder(
              builder: (context, box) {
                final bool wide = box.maxWidth >= 820;
                const Widget media = EditorialSkeletonBox(
                  height: 320,
                  radius: AppTokens.panelRadius,
                );
                const Widget details = Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    EditorialSkeletonBox(width: 130, height: 24, radius: 99),
                    SizedBox(height: AppTokens.space12),
                    EditorialSkeletonBox(width: 260, height: 30),
                    SizedBox(height: AppTokens.space12),
                    EditorialSkeletonBox(width: 180, height: 16),
                    SizedBox(height: AppTokens.space16),
                    EditorialSkeletonBox(height: 15),
                    SizedBox(height: 8),
                    EditorialSkeletonBox(height: 15),
                    SizedBox(height: 8),
                    EditorialSkeletonBox(width: 220, height: 15),
                  ],
                );
                if (!wide) {
                  return const Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      media,
                      SizedBox(height: AppTokens.space24),
                      details,
                    ],
                  );
                }
                return const Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Expanded(flex: 11, child: media),
                    SizedBox(width: AppTokens.space32),
                    Expanded(flex: 9, child: details),
                  ],
                );
              },
            ),
          ),
        ),
      ),
    );
  }
}
