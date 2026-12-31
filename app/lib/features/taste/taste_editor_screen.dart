import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/app_buttons.dart';
import 'taste_models.dart';
import 'taste_session_controller.dart';

/// H2: Owner-only taste profile editor (`Khẩu vị của tôi`).
///
/// Supports 0–4 levels AND explicit "Bỏ qua" (null, distinct from level 0),
/// importance weight 1–3, `PopScope` unsaved-changes confirmation, and
/// optimistic-concurrency `CONFLICT` handling.
final class TasteEditorScreen extends StatefulWidget {
  const TasteEditorScreen({super.key, required this.session});

  final TasteSessionController session;

  @override
  State<TasteEditorScreen> createState() => _TasteEditorScreenState();
}

final class _TasteEditorScreenState extends State<TasteEditorScreen> {
  final ScrollController _scroll = ScrollController();
  final Map<TasteAxis, int?> _targets = <TasteAxis, int?>{};
  final Map<TasteAxis, int> _weights = <TasteAxis, int>{};
  int _expectedRevision = 0;
  bool _saving = false;
  bool _dirty = false;
  String? _error;
  bool _conflict = false;
  String? _pendingRequestId;

  @override
  void initState() {
    super.initState();
    _hydrateFromSession();
    if (!widget.session.profileLoaded) {
      _loadFresh();
    }
  }

  void _hydrateFromSession() {
    final profile = widget.session.savedProfile;
    _expectedRevision = profile.revision;
    _targets.clear();
    _weights.clear();
    for (final axis in TasteAxis.values) {
      final pref = profile.forAxis(axis);
      _targets[axis] = pref?.target;
      _weights[axis] = pref?.weight ?? (axis == TasteAxis.spicy ? 3 : 1);
    }
    _dirty = false;
    _conflict = false;
    _pendingRequestId = null;
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _loadFresh() async {
    await widget.session.loadSavedProfile();
    if (!mounted) return;
    setState(_hydrateFromSession);
  }

  List<TastePreference> _collectPreferences() {
    final list = <TastePreference>[];
    for (final axis in TasteAxis.values) {
      final target = _targets[axis];
      if (target != null) {
        list.add(
          TastePreference(
            axis: axis,
            target: target,
            weight: _weights[axis] ?? 1,
          ),
        );
      }
    }
    return list;
  }

  Future<void> _save() async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _error = null;
      _conflict = false;
    });
    _pendingRequestId ??= TasteSessionController.nextRequestId('prof');
    final result = await widget.session.saveProfile(
      _collectPreferences(),
      requestId: _pendingRequestId,
      expectedRevision: _expectedRevision,
    );
    if (!mounted) return;
    switch (result) {
      case Success<TasteProfile>(:final value):
        setState(() {
          _saving = false;
          _dirty = false;
          _expectedRevision = value.revision;
          _pendingRequestId = null;
        });
        Navigator.of(context).pop<TasteProfile>(value);
      case Failure<TasteProfile>(:final failure):
        final isConflict =
            failure.kind == FailureKind.conflict ||
            failure.apiCode == 'CONFLICT';
        setState(() {
          _saving = false;
          _conflict = isConflict;
          _error = isConflict
              ? 'Hồ sơ khẩu vị đã thay đổi trên thiết bị khác. Hãy tải bản mới nhất trước khi lưu lại.'
              : failure.kind == FailureKind.serviceUnavailable
              ? serviceUnavailableMessage
              : 'Chưa thể lưu khẩu vị. Vui lòng thử lại.';
          if (isConflict) {
            _pendingRequestId = null;
          }
        });
        if (_scroll.hasClients) {
          _scroll.jumpTo(0);
        }
    }
  }

  Future<bool> _confirmDiscard() async {
    if (!_dirty) return true;
    final leave = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Hủy thay đổi chưa lưu?'),
        content: const Text(
          'Bạn đã chỉnh sửa khẩu vị nhưng chưa lưu. Nếu rời đi, các thay đổi này sẽ mất.',
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialog).pop(false),
            child: const Text('Ở lại'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialog).pop(true),
            child: const Text('Bỏ thay đổi'),
          ),
        ],
      ),
    );
    return leave == true;
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !_dirty,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        final navigator = Navigator.of(context);
        if (await _confirmDiscard() && mounted) {
          navigator.pop();
        }
      },
      child: Scaffold(
        backgroundColor: AppTokens.canvas,
        appBar: AppBar(title: const Text('Khẩu vị của tôi')),
        body: SafeArea(
          child: ListView(
            controller: _scroll,
            padding: const EdgeInsets.all(AppTokens.space16),
            children: <Widget>[
              Text(
                'Tùy chỉnh khẩu vị mặc định',
                style: Theme.of(context).textTheme.headlineSmall,
              ),
              const SizedBox(height: AppTokens.space4),
              const Text(
                'Mức 0 nghĩa là không muốn vị đó; chọn Bỏ qua nếu bạn không đặt tiêu chí cho trục vị này.',
                style: TextStyle(fontSize: 14, color: AppTokens.muted),
              ),
              const SizedBox(height: AppTokens.space16),
              if (widget.session.loadingProfile)
                const Padding(
                  padding: EdgeInsets.only(bottom: AppTokens.space12),
                  child: LinearProgressIndicator(),
                ),
              if (_error case final msg?)
                Container(
                  margin: const EdgeInsets.only(bottom: AppTokens.space16),
                  padding: const EdgeInsets.all(AppTokens.space12),
                  decoration: BoxDecoration(
                    color: AppTokens.errorBackground,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                    border: Border.all(
                      color: AppTokens.error.withValues(alpha: 0.3),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(msg, style: const TextStyle(color: AppTokens.error)),
                      if (_conflict) ...<Widget>[
                        const SizedBox(height: AppTokens.space8),
                        OutlinedButton(
                          onPressed: _saving ? null : _loadFresh,
                          child: const Text('Tải bản mới nhất'),
                        ),
                      ],
                    ],
                  ),
                ),
              for (final axis in TasteAxis.values) ...<Widget>[
                _AxisCard(
                  axis: axis,
                  target: _targets[axis],
                  weight: _weights[axis] ?? 1,
                  onTargetChanged: (next) => setState(() {
                    _targets[axis] = next;
                    _dirty = true;
                    _pendingRequestId = null;
                  }),
                  onWeightChanged: (next) => setState(() {
                    _weights[axis] = next;
                    _dirty = true;
                    _pendingRequestId = null;
                  }),
                ),
                const SizedBox(height: AppTokens.space12),
              ],
              const SizedBox(height: AppTokens.space8),
              Row(
                children: <Widget>[
                  Expanded(
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(0, AppTokens.minTouch),
                      ),
                      onPressed: _saving
                          ? null
                          : () async {
                              final nav = Navigator.of(context);
                              if (await _confirmDiscard() && mounted) {
                                nav.pop();
                              }
                            },
                      child: const Text('Hủy'),
                    ),
                  ),
                  const SizedBox(width: AppTokens.space12),
                  Expanded(
                    child: PrimaryButton(
                      label: _saving ? 'Đang lưu…' : 'Lưu',
                      onPressed: _saving ? null : _save,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AppTokens.space16),
              Text(
                'Phiên bản hồ sơ: rev $_expectedRevision',
                style: const TextStyle(
                  fontSize: AppTokens.label,
                  color: AppTokens.muted,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _AxisCard extends StatelessWidget {
  const _AxisCard({
    required this.axis,
    required this.target,
    required this.weight,
    required this.onTargetChanged,
    required this.onWeightChanged,
  });

  final TasteAxis axis;
  final int? target;
  final int weight;
  final ValueChanged<int?> onTargetChanged;
  final ValueChanged<int> onWeightChanged;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(AppTokens.space16),
      decoration: BoxDecoration(
        color: AppTokens.surface,
        borderRadius: BorderRadius.circular(AppTokens.panelRadius),
        border: Border.all(color: AppTokens.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  axis.label,
                  style: const TextStyle(
                    fontFamily: AppTokens.headingFont,
                    fontSize: 18,
                    fontWeight: FontWeight.w700,
                    color: AppTokens.ink,
                  ),
                ),
              ),
              Text(
                target == null ? 'Bỏ qua' : tasteLevelLabel(target!),
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  color: target == null ? AppTokens.muted : AppTokens.brand,
                ),
              ),
            ],
          ),
          const SizedBox(height: AppTokens.space12),
          Wrap(
            spacing: AppTokens.space8,
            runSpacing: AppTokens.space8,
            children: <Widget>[
              ChoiceChip(
                label: const Text('Bỏ qua'),
                selected: target == null,
                onSelected: (_) => onTargetChanged(null),
              ),
              for (int level = 0; level <= 4; level++)
                ChoiceChip(
                  label: Text('$level'),
                  selected: target == level,
                  onSelected: (_) => onTargetChanged(level),
                ),
            ],
          ),
          if (target != null) ...<Widget>[
            const SizedBox(height: AppTokens.space12),
            const Text(
              'Mức quan trọng',
              style: TextStyle(
                fontSize: AppTokens.label,
                color: AppTokens.muted,
              ),
            ),
            const SizedBox(height: AppTokens.space4),
            Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space4,
              children: <Widget>[
                for (final w in const <int>[1, 2, 3])
                  ChoiceChip(
                    label: Text(tasteWeightLabel(w)),
                    selected: weight == w,
                    onSelected: (_) => onWeightChanged(w),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
