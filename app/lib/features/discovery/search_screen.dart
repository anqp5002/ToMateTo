import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../shared/widgets/brand_header.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/editorial_motion.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../taste/taste_controls.dart';
import '../taste/taste_events.dart';
import '../taste/taste_models.dart';
import '../taste/taste_session_controller.dart';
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
    this.autofocus = false,
    this.imageUri,
    this.tasteSession,
    this.tasteTracker,
  });
  final String initialQuery;
  final ValueChanged<String>? onOpenPost;
  final bool postsOnly;
  final String? initialType;
  final bool autofocus;
  final Uri Function(String)? imageUri;
  final void Function(String query, String? type)? onQueryChanged;
  final TasteSessionController? tasteSession;
  final TasteEventTracker? tasteTracker;

  final DiscoverySearchRepository repository;

  @override
  State<DiscoverySearchScreen> createState() => _DiscoverySearchScreenState();
}

class _DiscoverySearchScreenState extends State<DiscoverySearchScreen> {
  List<SearchHit>? _results;
  List<TasteHit>? _tasteHits;
  TasteStrategy? _tasteStrategy;
  bool _tasteFilterActive = false;
  bool _loading = false;
  FailureKind? _failure;
  String _lastQuery = '';
  int _request = 0;
  int _tasteGeneration = -1;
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
    final ts = widget.tasteSession;
    if (ts != null) {
      _tasteFilterActive =
          ts.hasIntent && _type != 'RESTAURANT' && _type != 'DISH';
      if (_tasteFilterActive && _type == null) {
        _type = 'POST';
      }
      _tasteGeneration = ts.generation;
      ts.addListener(_onTasteSessionChanged);
    }
    if (widget.initialQuery.isNotEmpty) {
      _search(widget.initialQuery, updateUrl: false);
    }
  }

  @override
  void dispose() {
    widget.tasteSession?.removeListener(_onTasteSessionChanged);
    input.dispose();
    super.dispose();
  }

  void _onTasteSessionChanged() {
    final ts = widget.tasteSession;
    if (ts == null) return;
    if (_tasteHits != null) {
      setState(() {
        _tasteHits = _tasteHits!.where((h) => !ts.isHidden(h.post.id)).toList();
      });
    }
    if (_tasteGeneration != ts.generation) {
      _tasteGeneration = ts.generation;
      if (_tasteFilterActive && _lastQuery.characters.length >= 2) {
        _search(_lastQuery, updateUrl: false);
      }
    }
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
      _tasteHits = null;
      _tasteStrategy = null;
    });
    if (updateUrl) widget.onQueryChanged?.call(query, _type);

    final ts = widget.tasteSession;
    if (_tasteFilterActive && ts != null) {
      final gen = ts.generation;
      final res = await ts.gateway.browse(
        surface: TasteSurface.search,
        sessionId: ts.sessionId,
        intent: ts.intent,
        query: query,
      );
      if (!mounted || request != _request || gen != ts.generation) return;
      setState(() {
        _loading = false;
        switch (res) {
          case Success<TastePage>(:final value):
            _tasteStrategy = value.strategy;
            _tasteHits = value.hits
                .where((h) => !ts.isHidden(h.post.id))
                .toList();
            _failure = null;
          case Failure<TastePage>(:final failure):
            _tasteHits = null;
            _failure = failure.kind;
        }
      });
      return;
    }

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

  Widget? _thumbnail(SearchHit hit) {
    final image = hit.imageUrl;
    final resolve = widget.imageUri;
    if (image == null || resolve == null) return null;
    return ClipRRect(
      borderRadius: BorderRadius.circular(AppTokens.innerRadius),
      child: Image.network(
        resolve(image).toString(),
        width: 48,
        height: 48,
        fit: BoxFit.cover,
        errorBuilder: (_, _, _) => const SizedBox.square(
          dimension: 48,
          child: Icon(Icons.article_outlined),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final hits = _results ?? const <SearchHit>[];
    final ordered = _type != null
        ? hits
        : [
            ...hits.where((hit) => hit.kind == 'post'),
            ...hits.where((hit) => hit.kind != 'post'),
          ];
    return Scaffold(
      backgroundColor: AppTokens.canvas,
      appBar: BrandHeader.forScreen(context, title: 'Tìm kiếm'),
      body: LayoutBuilder(
        builder: (context, box) {
          final double side = math.max(
            AppTokens.space16,
            (box.maxWidth - 728) / 2,
          );
          return ListView(
            key: const PageStorageKey('discovery-search'),
            padding: EdgeInsets.symmetric(
              horizontal: side,
              vertical: AppTokens.space24,
            ),
            children: [
              TextField(
                controller: input,
                autofocus: widget.autofocus,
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
                  prefixIcon: const Icon(
                    Icons.search_rounded,
                    color: AppTokens.muted,
                  ),
                  suffixIcon: IconButton(
                    tooltip: 'Tìm ngay',
                    icon: const Icon(Icons.arrow_forward_rounded),
                    color: AppTokens.brand,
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
              if (!widget.postsOnly)
                Padding(
                  padding: const EdgeInsets.only(top: AppTokens.space12),
                  child: Wrap(
                    spacing: AppTokens.space8,
                    runSpacing: AppTokens.space4,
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
                          onSelected: (_) async {
                            if (_type == choice.key) return;
                            final ts = widget.tasteSession;
                            if (_tasteFilterActive &&
                                choice.key != 'POST' &&
                                ts != null &&
                                ts.hasHardConstraint) {
                              final leave = await showDialog<bool>(
                                context: context,
                                builder: (dialog) => AlertDialog(
                                  title: const Text('Rời chế độ lọc khẩu vị?'),
                                  content: const Text(
                                    'Chuyển sang tìm Món hoặc Quán sẽ tạm tắt bộ lọc khẩu vị đang áp dụng.',
                                  ),
                                  actions: <Widget>[
                                    TextButton(
                                      onPressed: () =>
                                          Navigator.of(dialog).pop(false),
                                      child: const Text('Ở lại'),
                                    ),
                                    FilledButton(
                                      onPressed: () =>
                                          Navigator.of(dialog).pop(true),
                                      child: const Text('Chuyển'),
                                    ),
                                  ],
                                ),
                              );
                              if (leave != true || !mounted) return;
                            }
                            setState(() {
                              _type = choice.key;
                              if (choice.key != 'POST') {
                                _tasteFilterActive = false;
                              }
                              _request++;
                              _loading = false;
                              _results = null;
                              _tasteHits = null;
                              _failure = null;
                            });
                            if (input.text.trim().isNotEmpty) {
                              unawaited(_search(input.text));
                            }
                          },
                        ),
                    ],
                  ),
                ),
              if (widget.tasteSession case final ts?) ...<Widget>[
                const SizedBox(height: AppTokens.space12),
                Row(
                  children: <Widget>[
                    FilterChip(
                      label: const Text('Hợp khẩu vị'),
                      selected: _tasteFilterActive,
                      onSelected: (enabled) {
                        setState(() {
                          _tasteFilterActive = enabled;
                          if (enabled && _type != 'POST') {
                            _type = 'POST';
                          }
                          _results = null;
                          _tasteHits = null;
                        });
                        if (input.text.trim().characters.length >= 2) {
                          _search(input.text);
                        }
                      },
                    ),
                    const SizedBox(width: AppTokens.space8),
                    Expanded(child: TasteIntentBar(session: ts, compact: true)),
                  ],
                ),
                if (_tasteFilterActive)
                  const Padding(
                    padding: EdgeInsets.only(top: AppTokens.space8),
                    child: Text(
                      'Đang lọc theo khẩu vị trên phạm vi Bài viết (không trộn mục Món/Quán chưa lọc).',
                      style: TextStyle(
                        fontSize: AppTokens.label,
                        color: AppTokens.muted,
                      ),
                    ),
                  ),
              ],
              if (hits.isEmpty)
                const Padding(
                  padding: EdgeInsets.only(
                    top: AppTokens.space12,
                    bottom: AppTokens.space16,
                  ),
                  child: Text(
                    'Bài mới có thể mất vài giây để xuất hiện.',
                    style: TextStyle(
                      fontSize: AppTokens.label,
                      color: AppTokens.muted,
                    ),
                  ),
                ),
              if (_loading)
                const Column(
                  children: <Widget>[
                    LinearProgressIndicator(),
                    SizedBox(height: AppTokens.space12),
                    EditorialSkeletonBox(
                      height: 64,
                      radius: AppTokens.controlRadius,
                    ),
                    SizedBox(height: AppTokens.space8),
                    EditorialSkeletonBox(
                      height: 64,
                      radius: AppTokens.controlRadius,
                    ),
                  ],
                ),
              if (_failure == FailureKind.serviceUnavailable)
                ServiceUnavailableBanner(onRetry: () => _search(_lastQuery))
              else if (_failure != null)
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton(
                    onPressed: () => _search(_lastQuery),
                    style: TextButton.styleFrom(
                      foregroundColor: AppTokens.error,
                    ),
                    child: const Text('Tìm kiếm gặp lỗi. Thử lại'),
                  ),
                ),
              if (_tasteFilterActive &&
                  _tasteHits != null &&
                  _tasteHits!.isEmpty)
                Container(
                  padding: const EdgeInsets.all(AppTokens.space24),
                  decoration: BoxDecoration(
                    color: AppTokens.surface,
                    borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                    border: Border.all(color: AppTokens.border),
                  ),
                  child: Column(
                    children: <Widget>[
                      const Icon(
                        Icons.filter_alt_off_outlined,
                        size: 32,
                        color: AppTokens.muted,
                      ),
                      const SizedBox(height: AppTokens.space8),
                      Text(
                        widget.tasteSession?.hasHardConstraint == true
                            ? 'Có thể có bài về “$_lastQuery”, nhưng không có bài nào thỏa bộ lọc khẩu vị hiện tại.'
                            : 'Không tìm thấy bài viết phù hợp với “$_lastQuery”.',
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          fontWeight: FontWeight.w600,
                          color: AppTokens.ink,
                        ),
                      ),
                      const SizedBox(height: AppTokens.space12),
                      OutlinedButton(
                        onPressed: () {
                          widget.tasteSession?.clearIntent();
                          setState(() => _tasteFilterActive = false);
                          if (_lastQuery.isNotEmpty) _search(_lastQuery);
                        },
                        child: const Text('Tắt lọc khẩu vị để xem tất cả'),
                      ),
                    ],
                  ),
                ),
              if (_tasteFilterActive &&
                  _tasteHits != null &&
                  _tasteHits!.isNotEmpty)
                Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    if (_tasteStrategy == TasteStrategy.trending)
                      const Padding(
                        padding: EdgeInsets.only(bottom: AppTokens.space8),
                        child: Text(
                          'Một số bài chưa đủ dữ liệu vị, đang ưu tiên bài nổi bật khớp từ khóa.',
                          style: TextStyle(
                            fontSize: AppTokens.label,
                            color: AppTokens.muted,
                          ),
                        ),
                      ),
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
                          for (final (idx, hit)
                              in _tasteHits!.indexed) ...<Widget>[
                            if (idx > 0)
                              const Divider(height: 1, color: AppTokens.border),
                            ListTile(
                              contentPadding: const EdgeInsets.symmetric(
                                horizontal: AppTokens.space16,
                                vertical: AppTokens.space8,
                              ),
                              title: Text(
                                hit.post.dishName,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w600,
                                  color: AppTokens.ink,
                                ),
                              ),
                              subtitle: Text(
                                [
                                  if (hit.matchScore != null)
                                    'Hợp ${hit.matchScore!.toStringAsFixed(0)}%',
                                  hit.shortReasonText(),
                                ].join(' · '),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                  fontSize: AppTokens.label,
                                  color: AppTokens.muted,
                                ),
                              ),
                              trailing: const Icon(
                                Icons.chevron_right_rounded,
                                color: AppTokens.muted,
                              ),
                              onTap: widget.onOpenPost == null
                                  ? null
                                  : () => widget.onOpenPost!(hit.post.id),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ],
                ),
              if (_results?.isEmpty ?? false)
                Container(
                  padding: const EdgeInsets.all(AppTokens.space24),
                  decoration: BoxDecoration(
                    color: AppTokens.surface,
                    borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                    border: Border.all(color: AppTokens.border),
                  ),
                  child: const Column(
                    children: <Widget>[
                      Icon(
                        Icons.search_off_rounded,
                        size: 32,
                        color: AppTokens.muted,
                      ),
                      SizedBox(height: AppTokens.space8),
                      Text(
                        'Chưa có kết quả phù hợp.',
                        style: TextStyle(
                          fontWeight: FontWeight.w600,
                          color: AppTokens.ink,
                        ),
                      ),
                    ],
                  ),
                ),
              if (hits.isNotEmpty)
                Material(
                  color: AppTokens.surface,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                    side: const BorderSide(color: AppTokens.border),
                  ),
                  clipBehavior: Clip.antiAlias,
                  child: Column(
                    children: <Widget>[
                      for (final (index, hit) in ordered.indexed) ...<Widget>[
                        if (index > 0)
                          const Divider(height: 1, color: AppTokens.border),
                        ListTile(
                          contentPadding: const EdgeInsets.symmetric(
                            horizontal: AppTokens.space16,
                            vertical: AppTokens.space8,
                          ),
                          leading:
                              _thumbnail(hit) ??
                              Container(
                                width: 40,
                                height: 40,
                                decoration: BoxDecoration(
                                  color: AppTokens.canvasWarm,
                                  borderRadius: BorderRadius.circular(
                                    AppTokens.innerRadius,
                                  ),
                                ),
                                child: Icon(
                                  switch (hit.kind) {
                                    'restaurant' => Icons.storefront_outlined,
                                    'post' => Icons.article_outlined,
                                    _ => Icons.ramen_dining_outlined,
                                  },
                                  size: 20,
                                  color: AppTokens.ink,
                                ),
                              ),
                          title: Text(
                            hit.name,
                            style: const TextStyle(
                              fontWeight: FontWeight.w600,
                              color: AppTokens.ink,
                            ),
                          ),
                          subtitle: Text(
                            switch (hit.kind) {
                              'post' => [
                                'Bài viết',
                                if (hit.author?.trim().isNotEmpty == true)
                                  hit.author!.trim(),
                                if (hit.caption?.trim().isNotEmpty == true)
                                  hit.caption!.trim(),
                              ].join(' · '),
                              'restaurant' =>
                                hit.address?.trim().isNotEmpty == true
                                    ? 'Quán ăn · ${hit.address!.trim()}'
                                    : 'Quán ăn',
                              _ => 'Món ăn',
                            },
                            maxLines: hit.kind == 'post' ? 3 : 2,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: AppTokens.label,
                              color: AppTokens.muted,
                            ),
                          ),
                          trailing:
                              (hit.kind == 'restaurant' ||
                                  widget.onOpenPost == null)
                              ? null
                              : const Icon(
                                  Icons.chevron_right_rounded,
                                  color: AppTokens.muted,
                                ),
                          onTap:
                              (hit.kind == 'restaurant' ||
                                  widget.onOpenPost == null)
                              ? null
                              : () {
                                  final id = hit.postId;
                                  if (id != null) {
                                    widget.onOpenPost!(id);
                                    return;
                                  }
                                  if (widget.onQueryChanged != null) {
                                    setState(() {
                                      _type = 'POST';
                                      input.text = hit.name;
                                    });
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
                      ],
                    ],
                  ),
                ),
            ],
          );
        },
      ),
    );
  }
}
