import 'package:flutter/material.dart';

import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

class DiscoverySearchScreen extends StatefulWidget {
  const DiscoverySearchScreen({super.key, required this.transport});

  final GraphQLTransport transport;

  @override
  State<DiscoverySearchScreen> createState() => _DiscoverySearchScreenState();
}

class _DiscoverySearchScreenState extends State<DiscoverySearchScreen> {
  List<String>? _results;
  bool _loading = false;
  bool _failed = false;
  int _request = 0;

  Future<void> _search(String input) async {
    final String query = input.trim();
    if (query.length < 2) return;
    final int request = ++_request;
    setState(() {
      _loading = true;
      _failed = false;
      _results = null;
    });
    final TransportResponse response = await widget.transport.query(
      r'''query DiscoverySearch($query: String!) {
        search(query: $query) {
          edges { node {
            dish { name }
            restaurant { name }
            post { dishName }
          } }
        }
      }''',
      variables: {'query': query},
    );
    if (!mounted || request != _request) return;
    final Object? connection = response.data?['search'];
    final Object? edges = connection is JsonMap ? connection['edges'] : null;
    setState(() {
      _loading = false;
      _failed = !response.isSuccess || edges is! List<Object?>;
      if (!_failed && edges is List<Object?>) {
        _results = edges
            .whereType<JsonMap>()
            .map((edge) => edge['node'])
            .whereType<JsonMap>()
            .map(_name)
            .whereType<String>()
            .toList();
      }
    });
  }

  String? _name(JsonMap node) {
    for (final (String key, String name) in [
      ('dish', 'name'),
      ('restaurant', 'name'),
      ('post', 'dishName'),
    ]) {
      final Object? value = node[key];
      if (value is JsonMap && value[name] is String) {
        return value[name] as String;
      }
    }
    return null;
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Tìm kiếm')),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        TextField(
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
        if (_failed)
          const Text('Tạm thời chưa tìm kiếm được. Vui lòng thử lại.'),
        if (_results?.isEmpty ?? false) const Text('Chưa có kết quả phù hợp.'),
        for (final String name in _results ?? const <String>[])
          ListTile(title: Text(name)),
      ],
    ),
  );
}
