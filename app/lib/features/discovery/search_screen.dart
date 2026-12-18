import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import 'search_repository.dart';

class DiscoverySearchScreen extends StatefulWidget {
  const DiscoverySearchScreen({super.key, required this.repository});

  final DiscoverySearchRepository repository;

  @override
  State<DiscoverySearchScreen> createState() => _DiscoverySearchScreenState();
}

class _DiscoverySearchScreenState extends State<DiscoverySearchScreen> {
  List<String>? _results;
  bool _loading = false;
  FailureKind? _failure;
  String _lastQuery = '';
  int _request = 0;

  Future<void> _search(String input) async {
    final String query = input.trim();
    if (query.length < 2) return;
    final int request = ++_request;
    setState(() {
      _loading = true;
      _lastQuery = query;
      _failure = null;
      _results = null;
    });
    final result = await widget.repository.search(query);
    if (!mounted || request != _request) return;
    setState(() {
      _loading = false;
      _results = switch (result) {
        Success<List<String>>(:final value) => value,
        Failure<List<String>>() => null,
      };
      _failure = result is Failure<List<String>> ? result.failure.kind : null;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Tìm kiếm')),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        TextField(
          autocorrect: false,
          enableSuggestions: false,
          decoration: const InputDecoration(
            labelText: 'Tìm món, quán hoặc bài đăng',
            helperText: 'Nhập ít nhất 2 ký tự rồi bấm Tìm kiếm.',
          ),
          textInputAction: TextInputAction.search,
          onSubmitted: _search,
        ),
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 12),
          child: Text('Bài mới có thể mất vài giây để xuất hiện.'),
        ),
        if (_loading) const LinearProgressIndicator(),
        if (_failure == FailureKind.serviceUnavailable)
          ServiceUnavailableBanner(onRetry: () => _search(_lastQuery))
        else if (_failure != null)
          const Text('Tạm thời chưa tìm kiếm được. Vui lòng thử lại.'),
        if (_results?.isEmpty ?? false) const Text('Chưa có kết quả phù hợp.'),
        for (final String name in _results ?? const <String>[])
          ListTile(title: Text(name)),
      ],
    ),
  );
}
