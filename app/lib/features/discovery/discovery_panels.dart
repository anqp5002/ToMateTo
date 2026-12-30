import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import 'browser_position.dart';
import 'discovery_repository.dart';
import 'places_map.dart';

/// Each request owns its Future. FutureBuilder ignores a replaced request.
class _Results<T> extends StatefulWidget {
  const _Results({
    super.key,
    required this.load,
    required this.content,
    required this.refreshLabel,
  });
  final Future<T> Function() load;
  final Widget Function(T data) content;
  final String refreshLabel;

  @override
  State<_Results<T>> createState() => _ResultsState<T>();
}

class _ResultsState<T> extends State<_Results<T>> {
  late Future<T> request = widget.load();
  void reload() => setState(() {
    request = widget.load();
  });

  @override
  Widget build(BuildContext context) => FutureBuilder<T>(
    future: request,
    builder: (context, snapshot) {
      if (snapshot.connectionState != ConnectionState.done) {
        return const LinearProgressIndicator();
      }
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (snapshot.hasError)
            const Text('Chưa tải được dữ liệu. Vui lòng thử lại.')
          else
            widget.content(snapshot.data as T),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
            onPressed: reload,
            icon: const Icon(Icons.refresh),
            label: Text(snapshot.hasError ? 'Thử lại' : widget.refreshLabel),
          ),
        ],
      );
    },
  );
}

class TrendingPanel extends StatelessWidget {
  const TrendingPanel({
    super.key,
    required this.repository,
    required this.onDish,
  });
  final DiscoveryRepository repository;
  final ValueChanged<String> onDish;
  @override
  Widget build(BuildContext context) => _Results<Trends>(
    load: repository.trends,
    refreshLabel: 'Tải lại',
    content: (data) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Món nổi bật trong 7 ngày',
          style: Theme.of(context).textTheme.titleLarge,
        ),
        const SizedBox(height: 12),
        if (data.waiting)
          const Text('Đang chờ cập nhật xu hướng.')
        else if (data.names.isEmpty)
          const Text('Chưa có xu hướng.')
        else
          for (final (index, name) in data.names.indexed)
            Card(
              child: ListTile(
                leading: CircleAvatar(
                  backgroundColor: AppTokens.successBackground,
                  foregroundColor: AppTokens.success,
                  child: Text('${index + 1}'),
                ),
                title: Text(name),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => onDish(name),
              ),
            ),
      ],
    ),
  );
}

class RandomDishPanel extends StatefulWidget {
  const RandomDishPanel({
    super.key,
    required this.repository,
    required this.onDish,
  });
  final DiscoveryRepository repository;
  final ValueChanged<String> onDish;

  @override
  State<RandomDishPanel> createState() => _RandomDishPanelState();
}

class _RandomDishPanelState extends State<RandomDishPanel> {
  String? _lastDish;
  bool _repeated = false;

  Future<Suggestion?> _pick() async {
    final first = await widget.repository.random();
    var result = first;
    if (first != null && first.name == _lastDish) {
      try {
        result = await widget.repository.random() ?? first;
      } on Exception {
        // A valid first result remains usable if the extra draw fails.
      }
    }
    _repeated = result != null && result.name == _lastDish;
    _lastDish = result?.name;
    return result;
  }

  @override
  Widget build(BuildContext context) => _Results<Suggestion?>(
    load: _pick,
    refreshLabel: 'Chọn món khác',
    content: (item) => item == null
        ? const Text('Chưa có món để gợi ý.')
        : Card(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                children: [
                  const Icon(
                    Icons.ramen_dining_outlined,
                    size: 64,
                    color: AppTokens.brand,
                  ),
                  const SizedBox(height: 16),
                  Text(
                    item.name,
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.headlineMedium,
                  ),
                  const SizedBox(height: 8),
                  Text(item.reason, textAlign: TextAlign.center),
                  if (_repeated) ...[
                    const SizedBox(height: 8),
                    const Text(
                      'Chưa chọn được món khác.',
                      textAlign: TextAlign.center,
                    ),
                  ],
                  const SizedBox(height: 20),
                  FilledButton.icon(
                    onPressed: () => widget.onDish(item.name),
                    icon: const Icon(Icons.search),
                    label: const Text('Xem bài về món này'),
                  ),
                ],
              ),
            ),
          ),
  );
}

typedef PlacesMapBuilder = Widget Function(
  BuildContext context,
  List<Place> places,
);

class NearbyPanel extends StatefulWidget {
  const NearbyPanel({
    super.key,
    required this.repository,
    required this.onSearch,
    this.locate = requestPosition,
    this.mapBuilder,
  });
  final DiscoveryRepository repository;
  final Future<Position?> Function() locate;
  final ValueChanged<String> onSearch;
  final PlacesMapBuilder? mapBuilder;
  @override
  State<NearbyPanel> createState() => _NearbyPanelState();
}

// Product label for the current server default. The API returns the
// fallback flag, not a city name. Keep it in sync if the default moves.
const _defaultCity = 'Hà Nội';

class _NearbyPanelState extends State<NearbyPanel> {
  Position? _center;
  bool _locating = false;
  String? _locationNotice;
  int _generation = 0;

  Future<void> _locate() async {
    if (_locating) return;
    setState(() {
      _locating = true;
      _locationNotice = null;
    });
    Position? position;
    var timedOut = false;
    try {
      position = await widget.locate().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      timedOut = true;
    } on Exception {
      position = null;
    }
    if (!mounted) return;
    if (position != null &&
        !(position.latitude.abs() <= 90 && position.longitude.abs() <= 180)) {
      position = null;
    }
    setState(() {
      _center = position;
      _locationNotice = position != null
          ? null
          : timedOut
          ? 'Quá thời gian định vị. Đang dùng vị trí mặc định tại $_defaultCity.'
          : 'Không lấy được vị trí. Đang dùng vị trí mặc định tại $_defaultCity.';
      _locating = false;
      _generation++;
    });
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Wrap(
        spacing: 12,
        runSpacing: 8,
        children: [
          FilledButton.icon(
            onPressed: _locating ? null : _locate,
            icon: const Icon(Icons.my_location),
            label: Text(_locating ? 'Đang định vị…' : 'Dùng vị trí của tôi'),
          ),
          if (_center != null)
            TextButton(
              onPressed: _locating
                  ? null
                  : () => setState(() {
                      _center = null;
                      _generation++;
                    }),
              child: const Text('Dùng vị trí mặc định'),
            ),
        ],
      ),
      const SizedBox(height: 12),
      if (_locationNotice case final notice?) Text(notice),
      if (_locating)
        const LinearProgressIndicator()
      else
        _Results<Nearby>(
          key: ValueKey(_generation),
          load: () => widget.repository.nearby(_center),
          refreshLabel: 'Tải lại',
          content: (data) {
            final pins = data.places.where((p) => p.location != null).toList();
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  data.defaultLocation
                      ? 'Trong 5 km quanh vị trí mặc định tại $_defaultCity'
                      : 'Trong 5 km quanh vị trí của bạn',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                if (pins.isNotEmpty)
                  SizedBox(
                    height: 300,
                    child:
                        widget.mapBuilder?.call(context, pins) ??
                        PlacesMap(
                          places: data.places,
                          center: data.defaultLocation ? null : _center,
                          onSearch: widget.onSearch,
                        ),
                  ),
                if (data.places.length == 50)
                  const Text('Đang hiển thị 50 quán gần nhất trong 5 km.'),
                if (data.places.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 20),
                    child: Text('Không có quán trong bán kính 5 km.'),
                  ),
                for (final (i, p) in data.places.indexed)
                  Card(
                    child: ListTile(
                      leading: CircleAvatar(child: Text('${i + 1}')),
                      title: Text(p.name),
                      subtitle: Text('${p.distance} m'),
                      trailing: const Icon(Icons.search),
                      onTap: () => widget.onSearch(p.name),
                    ),
                  ),
              ],
            );
          },
        ),
    ],
  );
}
