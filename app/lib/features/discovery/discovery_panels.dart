import '../taste/meal_trail.dart';

import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/editorial_motion.dart';
import '../taste/taste_controls.dart';
import '../taste/taste_events.dart';
import '../taste/taste_models.dart';
import '../taste/taste_session_controller.dart';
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
    this.centerRefresh = false,
  });
  final Future<T> Function() load;
  final Widget Function(T data) content;
  final String refreshLabel;
  final bool centerRefresh;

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
        return const Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            LinearProgressIndicator(),
            SizedBox(height: AppTokens.space16),
            EditorialSkeletonBox(height: 64, radius: AppTokens.controlRadius),
            SizedBox(height: AppTokens.space8),
            EditorialSkeletonBox(height: 64, radius: AppTokens.controlRadius),
          ],
        );
      }
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (snapshot.hasError)
            Container(
              padding: const EdgeInsets.all(AppTokens.space16),
              decoration: BoxDecoration(
                color: AppTokens.errorBackground,
                borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                border: Border.all(
                  color: AppTokens.error.withValues(alpha: 0.25),
                ),
              ),
              child: const Text(
                'Chưa tải được dữ liệu. Vui lòng thử lại.',
                style: TextStyle(color: AppTokens.error),
              ),
            )
          else
            widget.content(snapshot.data as T),
          const SizedBox(height: AppTokens.space16),
          Align(
            alignment: widget.centerRefresh
                ? Alignment.center
                : Alignment.centerLeft,
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
              onPressed: reload,
              icon: const Icon(Icons.refresh_rounded, size: 18),
              label: Text(snapshot.hasError ? 'Thử lại' : widget.refreshLabel),
            ),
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
          style: Theme.of(context).textTheme.headlineMedium,
        ),
        const SizedBox(height: AppTokens.space4),
        const Text(
          'Chọn một món để xem các bài viết liên quan.',
          style: TextStyle(fontSize: 14, color: AppTokens.muted),
        ),
        const SizedBox(height: AppTokens.space16),
        if (data.waiting)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(AppTokens.space16),
            decoration: BoxDecoration(
              color: AppTokens.surface,
              borderRadius: BorderRadius.circular(AppTokens.panelRadius),
              border: Border.all(color: AppTokens.border),
            ),
            child: const Text('Đang chờ cập nhật xu hướng.'),
          )
        else if (data.names.isEmpty)
          const Text('Chưa có xu hướng.')
        else
          Material(
            color: AppTokens.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AppTokens.panelRadius),
              side: const BorderSide(color: AppTokens.border),
            ),
            clipBehavior: Clip.antiAlias,
            child: Column(
              children: <Widget>[
                for (final (index, name) in data.names.indexed) ...<Widget>[
                  if (index > 0)
                    const Divider(height: 1, color: AppTokens.border),
                  ListTile(
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: AppTokens.space16,
                      vertical: AppTokens.space8,
                    ),
                    leading: Container(
                      width: 34,
                      height: 34,
                      decoration: BoxDecoration(
                        color: index < 3
                            ? AppTokens.brandSoft
                            : AppTokens.canvasWarm,
                        borderRadius: BorderRadius.circular(
                          AppTokens.innerRadius,
                        ),
                      ),
                      alignment: Alignment.center,
                      child: Text(
                        '${index + 1}',
                        style: TextStyle(
                          fontFamily: AppTokens.headingFont,
                          fontSize: 16,
                          fontWeight: FontWeight.w700,
                          color: index < 3 ? AppTokens.brand : AppTokens.muted,
                        ),
                      ),
                    ),
                    title: Text(
                      name,
                      style: const TextStyle(
                        fontWeight: FontWeight.w600,
                        color: AppTokens.ink,
                      ),
                    ),
                    trailing: const Icon(
                      Icons.chevron_right_rounded,
                      color: AppTokens.muted,
                    ),
                    onTap: () => onDish(name),
                  ),
                ],
              ],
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
    centerRefresh: true,
    content: (item) => item == null
        ? const Text('Chưa có món để gợi ý.')
        : Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 520),
              child: Container(
                decoration: BoxDecoration(
                  color: AppTokens.surface,
                  borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                  border: Border.all(color: AppTokens.border),
                ),
                clipBehavior: Clip.antiAlias,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    Container(
                      height: 140,
                      decoration: const BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                          colors: <Color>[
                            AppTokens.imageGoldStart,
                            AppTokens.imageGoldEnd,
                          ],
                        ),
                      ),
                      alignment: Alignment.center,
                      child: Container(
                        width: 64,
                        height: 64,
                        decoration: BoxDecoration(
                          color: AppTokens.surface.withValues(alpha: 0.92),
                          borderRadius: BorderRadius.circular(
                            AppTokens.panelRadius,
                          ),
                        ),
                        child: const Icon(
                          Icons.ramen_dining_outlined,
                          size: 34,
                          color: AppTokens.brand,
                        ),
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.all(AppTokens.space24),
                      child: Column(
                        children: <Widget>[
                          const AppChip('Gợi ý cho hôm nay', accent: true),
                          const SizedBox(height: AppTokens.space12),
                          Text(
                            item.name,
                            textAlign: TextAlign.center,
                            style: Theme.of(context).textTheme.headlineMedium,
                          ),
                          const SizedBox(height: AppTokens.space8),
                          Text(
                            item.reason,
                            textAlign: TextAlign.center,
                            style: const TextStyle(color: AppTokens.muted),
                          ),
                          const SizedBox(height: AppTokens.space24),
                          if (_repeated)
                            const Padding(
                              padding: EdgeInsets.only(
                                bottom: AppTokens.space12,
                              ),
                              child: Text('Chưa chọn được món khác.'),
                            ),
                          FilledButton.icon(
                            onPressed: () => widget.onDish(item.name),
                            icon: const Icon(Icons.search_rounded, size: 18),
                            label: const Text('Xem bài về món này'),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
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
    this.onOpenPost,
    this.tasteSession,
    this.tasteTracker,
  });
  final DiscoveryRepository repository;
  final Future<Position?> Function() locate;
  final ValueChanged<String> onSearch;
  final ValueChanged<String>? onOpenPost;
  final PlacesMapBuilder? mapBuilder;
  final TasteSessionController? tasteSession;
  final TasteEventTracker? tasteTracker;
  @override
  State<NearbyPanel> createState() => _NearbyPanelState();
}

// Product label for the current server default. The API returns the
// fallback flag, not a city name. Keep it in sync if the default moves.
const _defaultCity = 'Hà Nội';

class _NearbyPanelState extends State<NearbyPanel> with WidgetsBindingObserver {
  Position? _center;
  TasteAreaPreset? _manualArea;
  bool _tasteMode = false;
  bool _locating = false;
  int _locateToken = 0;
  String? _locationNotice;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    final ts = widget.tasteSession;
    if (ts != null) {
      _tasteMode = ts.hasIntent;
      _manualArea = ts.selectedArea;
      if (_manualArea != null) {
        _center = (
          latitude: _manualArea!.latitude,
          longitude: _manualArea!.longitude,
        );
      }
      ts.addListener(_onTasteSessionChanged);
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.tasteSession?.removeListener(_onTasteSessionChanged);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.inactive ||
        state == AppLifecycleState.hidden ||
        state == AppLifecycleState.paused) {
      if (_locating) {
        _locateToken++;
        if (mounted) {
          setState(() => _locating = false);
        }
      }
    }
  }

  void _onTasteSessionChanged() {
    if (!mounted) return;
    setState(() => _generation++);
  }

  void _selectArea(TasteAreaPreset? area) {
    widget.tasteSession?.setSelectedArea(area);
    _locateToken++;
    setState(() {
      _locating = false;
      _manualArea = area;
      _center = area == null
          ? null
          : (latitude: area.latitude, longitude: area.longitude);
      _locationNotice = null;
      _generation++;
    });
  }

  Future<TastePage> _loadTasteNearby() async {
    final ts = widget.tasteSession!;
    final res = await ts.gateway.browse(
      surface: TasteSurface.nearby,
      sessionId: ts.sessionId,
      intent: ts.intent,
      latitude: _center?.latitude,
      longitude: _center?.longitude,
      radiusMeters: 5000,
    );
    return switch (res) {
      Success<TastePage>(:final value) => value,
      Failure<TastePage>() => throw Exception('taste-nearby-failed'),
    };
  }

  Future<void> _locate() async {
    if (_locating) return;
    final token = ++_locateToken;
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
    if (!mounted || token != _locateToken) return;
    if (position != null &&
        !(position.latitude.abs() <= 90 && position.longitude.abs() <= 180)) {
      position = null;
    }
    setState(() {
      _center = position;
      if (position != null) {
        _manualArea = null;
        widget.tasteSession?.setSelectedArea(null);
      }
      _locationNotice = position != null
          ? null
          : timedOut
          ? 'Quá thời gian định vị. Bạn có thể chọn khu vực thủ công bên dưới hoặc dùng vị trí mặc định tại $_defaultCity.'
          : 'Không lấy được vị trí. Bạn có thể chọn khu vực thủ công bên dưới hoặc dùng vị trí mặc định tại $_defaultCity.';
      _locating = false;
      _generation++;
    });
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Wrap(
        spacing: AppTokens.space12,
        runSpacing: AppTokens.space8,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          FilledButton.icon(
            onPressed: _locating ? null : _locate,
            icon: const Icon(Icons.my_location_rounded, size: 18),
            label: Text(_locating ? 'Đang định vị…' : 'Dùng vị trí của tôi'),
          ),
          if (_center != null)
            OutlinedButton(
              onPressed: _locating ? null : () => _selectArea(null),
              child: const Text('Dùng vị trí mặc định'),
            ),
        ],
      ),
      const SizedBox(height: AppTokens.space8),
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: <Widget>[
            const Text(
              'Chọn khu vực:',
              style: TextStyle(
                fontSize: AppTokens.label,
                color: AppTokens.muted,
              ),
            ),
            const SizedBox(width: AppTokens.space8),
            for (final preset in TasteAreaPreset.defaults) ...<Widget>[
              ChoiceChip(
                label: Text(preset.label),
                selected: _manualArea?.id == preset.id,
                onSelected: (selected) => _selectArea(selected ? preset : null),
              ),
              const SizedBox(width: AppTokens.space8),
            ],
          ],
        ),
      ),
      if (widget.tasteSession case final ts?) ...<Widget>[
        const SizedBox(height: AppTokens.space8),
        Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Align(
              alignment: Alignment.centerLeft,
              child: FilterChip(
                label: const Text('Hợp khẩu vị'),
                selected: _tasteMode,
                onSelected: (val) => setState(() {
                  _tasteMode = val;
                  _generation++;
                }),
              ),
            ),
            const SizedBox(height: AppTokens.space8),
            TasteIntentBar(session: ts, compact: true),
          ],
        ),
      ],
      const SizedBox(height: AppTokens.space12),
      if (_locationNotice case final notice?)
        Container(
          margin: const EdgeInsets.only(bottom: AppTokens.space12),
          padding: const EdgeInsets.all(AppTokens.space12),
          decoration: BoxDecoration(
            color: AppTokens.canvasWarm,
            borderRadius: BorderRadius.circular(AppTokens.controlRadius),
            border: Border.all(color: AppTokens.border),
          ),
          child: Text(
            notice,
            style: const TextStyle(fontSize: 14, color: AppTokens.ink),
          ),
        ),
      if (_locating)
        const LinearProgressIndicator()
      else if (_tasteMode && widget.tasteSession != null)
        _Results<TastePage>(
          key: ValueKey('taste-$_generation'),
          load: _loadTasteNearby,
          refreshLabel: 'Tải lại',
          content: (page) {
            final ts = widget.tasteSession!;
            final visibleHits = page.hits
                .where((h) => !ts.isHidden(h.post.id) && h.place != null)
                .toList();
            final mapPlaces = <Place>[
              for (final hit in visibleHits)
                (
                  name: hit.place!.name,
                  distance: hit.place!.distanceMeters,
                  location:
                      hit.place!.latitude != null &&
                          hit.place!.longitude != null
                      ? (
                          latitude: hit.place!.latitude!,
                          longitude: hit.place!.longitude!,
                        )
                      : null,
                ),
            ];
            final postIdsByIndex = <int, String>{
              for (final (idx, hit) in visibleHits.indexed) idx: hit.post.id,
            };
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Text(
                  page.usedDefaultLocation
                      ? 'Trong 5 km quanh vùng mặc định tại $_defaultCity (chưa dùng GPS)'
                      : _manualArea != null
                      ? 'Trong 5 km quanh ${_manualArea!.label}'
                      : 'Trong 5 km quanh vị trí của bạn',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: AppTokens.space12),
                if (mapPlaces.any((p) => p.location != null)) ...<Widget>[
                  Container(
                    height: 300,
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(
                        AppTokens.panelRadius,
                      ),
                      border: Border.all(color: AppTokens.border),
                    ),
                    clipBehavior: Clip.antiAlias,
                    child:
                        widget.mapBuilder?.call(context, mapPlaces) ??
                        PlacesMap(
                          places: mapPlaces,
                          center: page.usedDefaultLocation ? null : _center,
                          centerLabel: _manualArea != null
                              ? 'Chấm xanh là tâm ${_manualArea!.label}'
                              : null,
                          onSearch: widget.onSearch,
                          onOpenPost: widget.onOpenPost == null
                              ? null
                              : (idx) {
                                  final pid = postIdsByIndex[idx];
                                  if (pid != null) widget.onOpenPost!(pid);
                                },
                        ),
                  ),
                  const SizedBox(height: AppTokens.space16),
                ],
                if (visibleHits.isEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 20),
                    child: Column(
                      children: <Widget>[
                        const Text('Chưa tìm thấy quán hợp khẩu vị trong 5 km'),
                        if (ts.hasIntent) ...<Widget>[
                          const SizedBox(height: AppTokens.space8),
                          OutlinedButton(
                            onPressed: ts.clearIntent,
                            child: const Text('Nới bộ lọc khẩu vị'),
                          ),
                        ],
                      ],
                    ),
                  )
                else
                  Material(
                    color: AppTokens.surface,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(
                        AppTokens.panelRadius,
                      ),
                      side: const BorderSide(color: AppTokens.border),
                    ),
                    clipBehavior: Clip.antiAlias,
                    child: Column(
                      children: <Widget>[
                        for (final (i, hit) in visibleHits.indexed) ...<Widget>[
                          if (i > 0)
                            const Divider(height: 1, color: AppTokens.border),
                          Builder(
                            builder: (_) {
                              void openDish() {
                                if (widget.onOpenPost == null) {
                                  widget.onSearch(hit.place!.name);
                                  return;
                                }
                                ts.trail.open(hit.post, MealGoal.dine);
                                widget.onOpenPost!(hit.post.id);
                              }

                              final meters = hit.place!.distanceMeters;
                              final distance = meters >= 1000
                                  ? '${(meters / 1000).toStringAsFixed(1).replaceAll(".", ",")} km'
                                  : '$meters m';
                              final tile = ListTile(
                                contentPadding: const EdgeInsets.symmetric(
                                  horizontal: 14,
                                  vertical: 6,
                                ),
                                leading: const Icon(
                                  Icons.place_outlined,
                                  color: AppTokens.brand,
                                ),
                                title: Text(
                                  hit.place!.name,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                                subtitle: Text(
                                  '$distance · ${hit.post.dishName}\n${hit.shortReasonText()}',
                                ),
                                isThreeLine: true,
                                trailing: IconButton(
                                  tooltip: 'Tìm quán',
                                  icon: const Icon(Icons.search_rounded),
                                  onPressed: () =>
                                      widget.onSearch(hit.place!.name),
                                ),
                                onTap: openDish,
                              );
                              final tracker = widget.tasteTracker;
                              if (tracker == null) return tile;
                              return TasteImpressionGate(
                                key: ValueKey(
                                  'taste-nearby-${hit.post.id}-${hit.token}',
                                ),
                                tracker: tracker,
                                token: hit.token,
                                postId: hit.post.id,
                                child: tile,
                              );
                            },
                          ),
                        ],
                      ],
                    ),
                  ),
              ],
            );
          },
        )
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
                      : _manualArea != null
                      ? 'Trong 5 km quanh ${_manualArea!.label}'
                      : 'Trong 5 km quanh vị trí của bạn',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: AppTokens.space12),
                if (pins.isNotEmpty) ...[
                  Container(
                    height: 300,
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(
                        AppTokens.panelRadius,
                      ),
                      border: Border.all(color: AppTokens.border),
                    ),
                    clipBehavior: Clip.antiAlias,
                    child:
                        widget.mapBuilder?.call(context, pins) ??
                        PlacesMap(
                          places: data.places,
                          center: data.defaultLocation ? null : _center,
                          centerLabel: _manualArea != null
                              ? 'Chấm xanh là tâm ${_manualArea!.label}'
                              : null,
                          onSearch: widget.onSearch,
                        ),
                  ),
                  const SizedBox(height: AppTokens.space16),
                ],
                if (data.places.length == 50)
                  const Padding(
                    padding: EdgeInsets.only(bottom: AppTokens.space8),
                    child: Text(
                      'Đang hiển thị 50 quán gần nhất trong 5 km.',
                      style: TextStyle(
                        fontSize: AppTokens.label,
                        color: AppTokens.muted,
                      ),
                    ),
                  ),
                if (data.places.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 20),
                    child: Text('Không có quán trong bán kính 5 km.'),
                  )
                else
                  Material(
                    color: AppTokens.surface,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(
                        AppTokens.panelRadius,
                      ),
                      side: const BorderSide(color: AppTokens.border),
                    ),
                    clipBehavior: Clip.antiAlias,
                    child: Column(
                      children: <Widget>[
                        for (final (i, p) in data.places.indexed) ...<Widget>[
                          if (i > 0)
                            const Divider(height: 1, color: AppTokens.border),
                          ListTile(
                            contentPadding: const EdgeInsets.symmetric(
                              horizontal: AppTokens.space16,
                              vertical: AppTokens.space4,
                            ),
                            leading: Container(
                              width: 32,
                              height: 32,
                              decoration: BoxDecoration(
                                color: AppTokens.canvasWarm,
                                borderRadius: BorderRadius.circular(
                                  AppTokens.innerRadius,
                                ),
                              ),
                              alignment: Alignment.center,
                              child: Text(
                                '${i + 1}',
                                style: const TextStyle(
                                  fontFamily: AppTokens.headingFont,
                                  fontWeight: FontWeight.w700,
                                  color: AppTokens.ink,
                                ),
                              ),
                            ),
                            title: Text(
                              p.name,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                                color: AppTokens.ink,
                              ),
                            ),
                            subtitle: Text(
                              '${p.distance} m',
                              style: const TextStyle(
                                fontSize: AppTokens.label,
                                color: AppTokens.muted,
                              ),
                            ),
                            trailing: const Icon(
                              Icons.search_rounded,
                              size: 20,
                              color: AppTokens.muted,
                            ),
                            onTap: () => widget.onSearch(p.name),
                          ),
                        ],
                      ],
                    ),
                  ),
              ],
            );
          },
        ),
    ],
  );
}
