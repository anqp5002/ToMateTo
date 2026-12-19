import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import 'search_repository.dart';

class DiscoverySearchScreen extends StatefulWidget {
  const DiscoverySearchScreen({
    super.key,
    required this.repository,
    this.initialQuery = '',
    this.onOpenPost,
    this.postsOnly = false,
  });
  final String initialQuery;
  final ValueChanged<String>? onOpenPost;
  final bool postsOnly;

  final DiscoverySearchRepository repository;

  @override
  State<DiscoverySearchScreen> createState() => _DiscoverySearchScreenState();
}

class _DiscoverySearchScreenState extends State<DiscoverySearchScreen> {
  List<SearchHit>? _results;
  bool _loading = false;
  FailureKind? _failure;
  String _lastQuery = '';
  int _request = 0;
  bool _tooShort = false;

  late final input = TextEditingController(text: widget.initialQuery);
  @override
  void initState() {
    super.initState();
    if (widget.initialQuery.isNotEmpty) {
      _search(widget.initialQuery);
    }
  }

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  Future<void> _search(String input) async {
    final String query = input.trim();
    if (query.runes.length < 2) {
      setState(() {
        _tooShort = true;
      });
      return;
    }
    final int request = ++_request;
    setState(() {
      _tooShort = false;
      _loading = true;
      _lastQuery = query;
      _failure = null;
      _results = null;
    });
    final result = await widget.repository.search(
      query,
      postsOnly: widget.postsOnly,
    );
    if (!mounted || request != _request) return;
    setState(() {
      _loading = false;
      _results = switch (result) {
        Success<List<SearchHit>>(:final value) => value,
        Failure<List<SearchHit>>() => null,
      };
      _failure = result is Failure<List<SearchHit>>
          ? result.failure.kind
          : null;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Tìm kiếm')),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        TextField(
          controller: input,
          onChanged: (value) {
            if (_tooShort || value.trim() != _lastQuery) {
              setState(() {
                _tooShort = false;
                _request++;
                _failure = null;
                _results = null;
                _loading = false;
              });
            }
          },
          autocorrect: false,
          enableSuggestions: false,
          decoration: InputDecoration(
            suffixIcon: IconButton(
              tooltip: 'Tìm ngay',
              icon: const Icon(Icons.search),
              onPressed: _loading ? null : () => _search(input.text),
            ),
            errorText: _tooShort
                ? 'Dịch vụ tìm kiếm cần ít nhất 2 ký tự.'
                : null,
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
        for (final hit in _results ?? const <SearchHit>[])
          ListTile(
            title: Text(hit.name),
            subtitle: Text(switch (hit.kind) {
              'post' => 'Bài viết',
              'restaurant' => 'Quán ăn',
              _ => 'Món ăn',
            }),
            trailing: widget.onOpenPost == null
                ? null
                : const Icon(Icons.chevron_right),
            onTap: widget.onOpenPost == null
                ? null
                : () {
                    final id = hit.postId;
                    if (id != null) {
                      widget.onOpenPost!(id);
                      return;
                    }
                    Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => DiscoverySearchScreen(
                          repository: widget.repository,
                          initialQuery: hit.name,
                          postsOnly: true,
                          onOpenPost: widget.onOpenPost,
                        ),
                      ),
                    );
                  },
          ),
      ],
    ),
  );
}
