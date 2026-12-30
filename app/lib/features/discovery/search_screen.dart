import 'package:flutter/material.dart';

import '../../shared/widgets/brand_header.dart';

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
    this.onQueryChanged,
    this.initialType,
  });
  final String initialQuery;
  final ValueChanged<String>? onOpenPost;
  final bool postsOnly;
  final String? initialType;
  final void Function(String query, String? type)? onQueryChanged;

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
  late String? _type = widget.postsOnly ? 'POST' : widget.initialType;

  @override
  void didUpdateWidget(DiscoverySearchScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.initialQuery == oldWidget.initialQuery &&
        widget.initialType == oldWidget.initialType &&
        widget.postsOnly == oldWidget.postsOnly &&
        widget.repository == oldWidget.repository) {
      return;
    }
    final next = widget.postsOnly ? 'POST' : widget.initialType;
    if (_type == next &&
        _lastQuery == widget.initialQuery &&
        widget.repository == oldWidget.repository) {
      return;
    }
    _type = next;
    _request++;
    _loading = false;
    _failure = null;
    _results = null;
    _tooShort = false;
    _lastQuery = '';
    input.text = widget.initialQuery;
    if (input.text.isNotEmpty) _search(input.text, updateUrl: false);
  }

  bool _tooShort = false;

  late final input = TextEditingController(text: widget.initialQuery);
  @override
  void initState() {
    super.initState();
    if (widget.initialQuery.isNotEmpty) {
      _search(widget.initialQuery, updateUrl: false);
    }
  }

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  Future<void> _search(String input, {bool updateUrl = true}) async {
    final String query = input.trim();
    if (_loading && query == _lastQuery) return;
    if (query.characters.length < 2) {
      _request++;
      _results = null;
      _loading = false;
      _failure = null;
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
    if (updateUrl) widget.onQueryChanged?.call(query, _type);
    final result = await widget.repository.search(
      query,
      postsOnly: widget.postsOnly,
      type: _type,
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
    appBar: BrandHeader.forScreen(context, title: 'Tìm kiếm'),
    body: Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 840),
        child: ListView(
          key: const PageStorageKey('discovery-search'),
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
                helperText: _results == null
                    ? 'Nhập ít nhất 2 ký tự rồi bấm Tìm kiếm.'
                    : null,
              ),
              textInputAction: TextInputAction.search,
              onSubmitted: _search,
            ),
            if (!widget.postsOnly)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Wrap(
                  spacing: 8,
                  runSpacing: 4,
                  children: [
                    for (final choice in const <String?, String>{
                      null: 'Tất cả',
                      'DISH': 'Món',
                      'RESTAURANT': 'Quán',
                      'POST': 'Bài viết',
                    }.entries)
                      ChoiceChip(
                        materialTapTargetSize: MaterialTapTargetSize.padded,
                        visualDensity: VisualDensity.standard,
                        label: Text(choice.value),
                        selected: _type == choice.key,
                        onSelected: (_) {
                          if (_type == choice.key) return;
                          setState(() {
                            _type = choice.key;
                            _request++;
                            _loading = false;
                            _results = null;
                            _failure = null;
                          });
                          if (input.text.trim().isNotEmpty) _search(input.text);
                        },
                      ),
                  ],
                ),
              ),
            if (_results?.isNotEmpty != true)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Text('Bài mới có thể mất vài giây để xuất hiện.'),
              ),
            if (_loading) const LinearProgressIndicator(),
            if (_failure == FailureKind.serviceUnavailable)
              ServiceUnavailableBanner(onRetry: () => _search(_lastQuery))
            else if (_failure != null)
              TextButton(
                onPressed: () => _search(_lastQuery),
                child: const Text('Tìm kiếm gặp lỗi. Thử lại'),
              ),
            if (_results?.isEmpty ?? false)
              const Text('Chưa có kết quả phù hợp.'),
            for (final hit in _results ?? const <SearchHit>[])
              Card(
                child: ListTile(
                  leading: CircleAvatar(
                    child: Icon(switch (hit.kind) {
                      'restaurant' => Icons.storefront_outlined,
                      'post' => Icons.article_outlined,
                      _ => Icons.ramen_dining_outlined,
                    }),
                  ),
                  title: Text(hit.name),
                  subtitle: Text(switch (hit.kind) {
                    'post' => 'Bài viết',
                    'restaurant' =>
                      hit.address?.trim().isNotEmpty == true
                          ? 'Quán ăn · ${hit.address!.trim()}'
                          : 'Quán ăn',
                    _ => 'Món ăn',
                  }),
                  trailing:
                      widget.onOpenPost == null || hit.kind == 'restaurant'
                      ? null
                      : const Icon(Icons.chevron_right),
                  onTap: widget.onOpenPost == null || hit.kind == 'restaurant'
                      ? null
                      : () {
                          final id = hit.postId;
                          if (id != null) {
                            widget.onOpenPost!(id);
                            return;
                          }
                          if (widget.onQueryChanged != null) {
                            _type = 'POST';
                            input.text = hit.name;
                            _search(hit.name);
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
              ),
          ],
        ),
      ),
    ),
  );
}
