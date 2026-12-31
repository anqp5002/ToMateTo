import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import 'browser_position.dart';
import 'discovery_repository.dart';

/// Local, north-up projection for the 5 km area. No map tiles, external
/// service or inferred GPS coordinates. With no center, fit the known pins.
class PlacesMap extends StatelessWidget {
  const PlacesMap({
    super.key,
    required this.places,
    required this.onSearch,
    this.onOpenPost,
    this.center,
    this.centerLabel,
  });
  final List<Place> places;
  final Position? center;
  final String? centerLabel;
  final ValueChanged<String> onSearch;
  final ValueChanged<int>? onOpenPost;

  Widget _marker(BuildContext context, List<int> indices) {
    final first = places[indices.first];
    final single = indices.length == 1;
    return IconButton(
      tooltip: single
          ? '${first.name} (${first.distance} m)'
          : 'Chọn trong ${indices.length} quán gần nhau',
      style: IconButton.styleFrom(fixedSize: const Size.square(48)),
      icon: CircleAvatar(
        radius: 15,
        backgroundColor: AppTokens.brand,
        foregroundColor: Colors.white,
        child: Text(
          single ? '${indices.first + 1}' : '×${indices.length}',
          style: const TextStyle(fontSize: 12),
        ),
      ),
      onPressed: () async {
        if (single) {
          if (onOpenPost != null) {
            final choice = await showDialog<String>(
              context: context,
              builder: (dialog) => SimpleDialog(
                title: Text(first.name),
                children: [
                  ListTile(
                    leading: const Icon(Icons.restaurant_menu_outlined),
                    title: const Text('Xem món'),
                    subtitle: Text('${first.distance} m'),
                    onTap: () => Navigator.pop(dialog, 'post'),
                  ),
                  ListTile(
                    leading: const Icon(Icons.search_rounded),
                    title: const Text('Tìm quán'),
                    onTap: () => Navigator.pop(dialog, 'search'),
                  ),
                ],
              ),
            );
            if (!context.mounted || choice == null) return;
            if (choice == 'post') {
              onOpenPost!(indices.first);
            } else {
              onSearch(first.name);
            }
            return;
          }
          onSearch(first.name);
          return;
        }
        final selectedIndex = await showDialog<int>(
          context: context,
          builder: (dialog) => SimpleDialog(
            title: const Text('Chọn quán'),
            children: [
              for (final i in indices)
                ListTile(
                  title: Text('${i + 1}. ${places[i].name}'),
                  subtitle: Text('${places[i].distance} m'),
                  trailing: onOpenPost != null
                      ? TextButton(
                          onPressed: () => Navigator.pop(dialog, -(i + 1)),
                          child: const Text('Xem món'),
                        )
                      : null,
                  onTap: () => Navigator.pop(dialog, i),
                ),
            ],
          ),
        );
        if (!context.mounted || selectedIndex == null) return;
        if (selectedIndex < 0 && onOpenPost != null) {
          onOpenPost!((-selectedIndex) - 1);
        } else {
          onSearch(places[selectedIndex].name);
        }
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final pins = places.indexed.where((p) => p.$2.location != null).toList();
    if (pins.isEmpty) return const SizedBox.shrink();
    final origin = center ?? pins.first.$2.location!;
    Offset project(Position point) {
      final dx = (point.longitude - origin.longitude + 540) % 360 - 180;
      return Offset(
            dx * math.cos(origin.latitude * math.pi / 180),
            origin.latitude - point.latitude,
          ) *
          111195.0;
    }

    final points = [for (final p in pins) project(p.$2.location!)];
    final bounds = points.fold<Rect>(
      Rect.fromCircle(center: Offset.zero, radius: 150),
      (rect, p) => rect.expandToInclude(Rect.fromPoints(p, p)),
    );
    return Card(
      color: AppTokens.successBackground,
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(10),
            child: Row(
              children: [
                const Icon(Icons.north, size: 18, color: AppTokens.success),
                const Text(' Bắc'),
                const SizedBox(width: 16),
                Expanded(
                  child: Text(
                    center == null
                        ? 'Vị trí tương đối của các quán'
                        : (centerLabel ?? 'Chấm xanh là vị trí của bạn'),
                    textAlign: TextAlign.end,
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: LayoutBuilder(
              builder: (context, box) {
                final scale = math.min(
                  (box.maxWidth - 52) / bounds.width,
                  (box.maxHeight - 52) / bounds.height,
                );
                if (scale <= 0) return const SizedBox.shrink();
                final offset =
                    Offset(box.maxWidth / 2, box.maxHeight / 2) -
                    bounds.center * scale;
                // Group pins whose touch targets would overlap, including
                // adjacent grid cells. Keep the original nearest-first order.
                final groups = <Offset, List<int>>{};
                for (final (i, point) in points.indexed) {
                  final center = offset + point * scale;
                  final anchor = groups.keys.firstWhere(
                    (p) =>
                        (p.dx - center.dx).abs() < 48 &&
                        (p.dy - center.dy).abs() < 48,
                    orElse: () => center,
                  );
                  (groups[anchor] ??= []).add(pins[i].$1);
                }
                return Stack(
                  children: [
                    Positioned.fill(
                      child: CustomPaint(painter: _Grid(scale, offset)),
                    ),
                    if (center != null)
                      Positioned(
                        left: offset.dx - 7,
                        top: offset.dy - 7,
                        child: const CircleAvatar(
                          radius: 7,
                          backgroundColor: AppTokens.focus,
                        ),
                      ),
                    for (final entry in groups.entries)
                      Positioned(
                        left: entry.key.dx - 24,
                        top: entry.key.dy - 24,
                        child: _marker(context, entry.value),
                      ),
                  ],
                );
              },
            ),
          ),
          const Padding(
            padding: EdgeInsets.all(8),
            child: Text(
              'Mỗi ô lưới rộng 1 km. Chọn số để tìm bài về quán.',
              textAlign: TextAlign.center,
            ),
          ),
        ],
      ),
    );
  }
}

class _Grid extends CustomPainter {
  _Grid(this.scale, this.origin);
  final double scale;
  final Offset origin;
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = AppTokens.success.withValues(alpha: 0.15);
    final step = scale * 1000;
    if (step < 4) return;
    for (double x = origin.dx % step; x < size.width; x += step) {
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), paint);
    }
    for (double y = origin.dy % step; y < size.height; y += step) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), paint);
    }
  }

  @override
  bool shouldRepaint(_Grid oldDelegate) =>
      scale != oldDelegate.scale || origin != oldDelegate.origin;
}
