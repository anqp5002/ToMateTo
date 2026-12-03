import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/async_feedback.dart';
import 'discovery_api.dart';

final class NearbyPlacesScreen extends StatefulWidget {
  const NearbyPlacesScreen({
    required this.api,
    required this.locate,
    this.openRelated,
    super.key,
  });

  final DiscoveryApi api;
  final LocationReader locate;
  final ValueChanged<String>? openRelated;

  @override
  State<NearbyPlacesScreen> createState() => _NearbyPlacesScreenState();
}

final class _NearbyPlacesScreenState extends State<NearbyPlacesScreen> {
  late Future<Result<NearbyPlaces>> _places = widget.api.nearby(null);

  Future<Result<NearbyPlaces>> _readWithLocation() async {
    final location = await widget.locate();
    return widget.api.nearby(location);
  }

  void _reload({required bool useLocation}) {
    final places = useLocation ? _readWithLocation() : widget.api.nearby(null);
    setState(() {
      _places = places;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Quán gần')),
    body: FutureBuilder<Result<NearbyPlaces>>(
      future: _places,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const AsyncFeedback(phase: FeedbackPhase.loading);
        }
        return ListView(
          padding: const EdgeInsets.all(AppTokens.space16),
          children: [
            OutlinedButton.icon(
              onPressed: () => _reload(useLocation: true),
              icon: const Icon(Icons.my_location),
              label: const Text('Dùng vị trí của tôi'),
            ),
            const SizedBox(height: AppTokens.space16),
            if (snapshot.data case Success<NearbyPlaces>(:final value)) ...[
              if (value.usedDefaultLocation)
                const Text('Đang hiển thị quán quanh trung tâm Hà Nội.'),
              if (value.places.isEmpty)
                const Text('Không tìm thấy quán trong 5 km.'),
              for (final place in value.places)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.place_outlined),
                  title: Text(place.name),
                  subtitle: Text('${place.distanceMeters} m'),
                  onTap: widget.openRelated == null
                      ? null
                      : () => widget.openRelated!(place.name),
                ),
            ] else ...[
              Text(switch (snapshot.data) {
                Failure<NearbyPlaces>(:final failure)
                    when failure.fieldErrors.containsValue(
                      'LOCATION_INVALID',
                    ) =>
                  'Vị trí chưa hợp lệ. Vui lòng thử lại.',
                _ => 'Chưa tải được danh sách quán.',
              }),
              TextButton(
                onPressed: () => _reload(useLocation: false),
                child: const Text('Thử lại với vị trí mặc định'),
              ),
            ],
          ],
        );
      },
    ),
  );
}

final class RandomDishScreen extends StatefulWidget {
  const RandomDishScreen({required this.api, this.openRelated, super.key});
  final DiscoveryApi api;
  final ValueChanged<String>? openRelated;

  @override
  State<RandomDishScreen> createState() => _RandomDishScreenState();
}

final class _RandomDishScreenState extends State<RandomDishScreen> {
  Future<Result<DishSuggestion?>>? _suggestion;

  void _spin() {
    final suggestion = widget.api.randomDish();
    setState(() {
      _suggestion = suggestion;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Quay món')),
    body: FutureBuilder<Result<DishSuggestion?>>(
      future: _suggestion,
      builder: (context, snapshot) {
        final loading = snapshot.connectionState == ConnectionState.waiting;
        final result = snapshot.data;
        final dish = result is Success<DishSuggestion?> ? result.value : null;
        return ListView(
          padding: const EdgeInsets.all(AppTokens.space16),
          children: [
            if (loading)
              const LinearProgressIndicator()
            else if (dish != null) ...[
              Text(dish.name, style: Theme.of(context).textTheme.headlineSmall),
              if (dish.reason != null) Text(dish.reason!),
              if (widget.openRelated != null)
                TextButton(
                  onPressed: () => widget.openRelated!(dish.name),
                  child: const Text('Xem bài liên quan'),
                ),
            ] else if (result is Success<DishSuggestion?>)
              const Text('Chưa có món phù hợp.')
            else if (result is Failure<DishSuggestion?>)
              Text(
                result.failure.kind == FailureKind.serviceUnavailable
                    ? 'Dịch vụ quay món tạm thời chưa sẵn sàng.'
                    : 'Chưa lấy được gợi ý món.',
              )
            else
              const Text('Bấm Quay món để lấy một gợi ý.'),
            const SizedBox(height: AppTokens.space16),
            FilledButton(
              onPressed: loading ? null : _spin,
              child: Text(
                result is Failure<DishSuggestion?> ? 'Thử lại' : 'Quay món',
              ),
            ),
          ],
        );
      },
    ),
  );
}
