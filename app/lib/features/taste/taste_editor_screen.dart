import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import 'taste_models.dart';
import 'taste_scale.dart';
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
  bool _showTechnicalDetails = false;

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
      builder: (dialog) {
        final dialogText = Theme.of(dialog).textTheme;
        return AlertDialog(
          title: Text(
            'Hủy thay đổi chưa lưu?',
            style: dialogText.titleLarge?.copyWith(
              fontFamily: AppTokens.bodyFont,
              fontWeight: FontWeight.w700,
              color: AppTokens.ink,
            ),
          ),
          content: const Text(
            'Các mức vị vừa chỉnh sẽ không được lưu nếu bạn rời khỏi màn hình này.',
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
        );
      },
    );
    return leave == true;
  }

  int get _selectedAxisCount =>
      _targets.values.where((value) => value != null).length;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    final headingStyle = textTheme.titleLarge?.copyWith(
      fontFamily: AppTokens.bodyFont,
      fontWeight: FontWeight.w700,
      letterSpacing: -0.2,
      color: AppTokens.ink,
    );
    final activeCount = _selectedAxisCount;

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
        appBar: AppBar(title: Text('Khẩu vị của tôi', style: headingStyle)),
        body: SafeArea(
          child: ListView(
            controller: _scroll,
            padding: const EdgeInsets.all(AppTokens.space16),
            children: <Widget>[
              Text(
                'Bạn thích vị nào?',
                style: textTheme.headlineSmall?.copyWith(
                  fontFamily: AppTokens.bodyFont,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -0.2,
                  color: AppTokens.ink,
                ),
              ),
              const SizedBox(height: AppTokens.space4),
              Text(
                'Mức 0 là không có vị, mức 4 là rất đậm',
                style: textTheme.bodyMedium?.copyWith(
                  fontFamily: AppTokens.bodyFont,
                  color: AppTokens.muted,
                ),
              ),
              const SizedBox(height: AppTokens.space12),
              Wrap(
                spacing: AppTokens.space8,
                runSpacing: AppTokens.space8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: <Widget>[
                  _StatusPill(
                    label: activeCount == 0
                        ? 'Chưa đặt vị nào'
                        : 'Đã chọn $activeCount/${TasteAxis.values.length} vị',
                    accent: activeCount > 0,
                  ),
                  if (_dirty)
                    const _StatusPill(label: 'Chưa lưu thay đổi', accent: true),
                ],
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
                  decoration: const BoxDecoration(
                    color: AppTokens.errorBackground,
                    border: Border(
                      left: BorderSide(color: AppTokens.error, width: 3),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        msg,
                        style: textTheme.bodyMedium?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          color: AppTokens.error,
                        ),
                      ),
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
              Container(
                decoration: BoxDecoration(
                  color: AppTokens.surface,
                  borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                  border: Border.all(color: AppTokens.border),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    for (
                      int i = 0;
                      i < TasteAxis.values.length;
                      i++
                    ) ...<Widget>[
                      if (i > 0)
                        const Divider(height: 1, color: AppTokens.border),
                      _AxisSection(
                        axis: TasteAxis.values[i],
                        target: _targets[TasteAxis.values[i]],
                        weight: _weights[TasteAxis.values[i]] ?? 1,
                        onTargetChanged: (next) => setState(() {
                          _targets[TasteAxis.values[i]] = next;
                          _dirty = true;
                          _pendingRequestId = null;
                        }),
                        onWeightChanged: (next) => setState(() {
                          _weights[TasteAxis.values[i]] = next;
                          _dirty = true;
                          _pendingRequestId = null;
                        }),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: AppTokens.space16),
              const Divider(height: 1, color: AppTokens.border),
              InkWell(
                key: const ValueKey<String>('taste_editor_tech_toggle'),
                borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                onTap: () => setState(
                  () => _showTechnicalDetails = !_showTechnicalDetails,
                ),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(
                    minHeight: AppTokens.minTouch,
                  ),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      vertical: AppTokens.space8,
                    ),
                    child: Row(
                      children: <Widget>[
                        const Icon(
                          Icons.info_outline_rounded,
                          size: 18,
                          color: AppTokens.muted,
                        ),
                        const SizedBox(width: AppTokens.space8),
                        Expanded(
                          child: Text(
                            'Cách chọn mức vị',
                            style: textTheme.titleSmall?.copyWith(
                              fontFamily: AppTokens.bodyFont,
                              fontWeight: FontWeight.w600,
                              color: AppTokens.muted,
                            ),
                          ),
                        ),
                        Icon(
                          _showTechnicalDetails
                              ? Icons.keyboard_arrow_up_rounded
                              : Icons.keyboard_arrow_down_rounded,
                          size: 20,
                          color: AppTokens.muted,
                        ),
                      ],
                    ),
                  ),
                ),
              ),
              if (_showTechnicalDetails)
                Container(
                  padding: const EdgeInsets.only(
                    left: AppTokens.space12,
                    top: AppTokens.space4,
                    bottom: AppTokens.space8,
                  ),
                  decoration: const BoxDecoration(
                    border: Border(
                      left: BorderSide(color: AppTokens.borderStrong, width: 2),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        'Phiên bản hồ sơ: rev $_expectedRevision',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          fontWeight: FontWeight.w600,
                          color: AppTokens.ink,
                        ),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        'Chọn 0 nếu bạn muốn tránh vị này, 4 nếu bạn thích vị thật đậm',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          color: AppTokens.muted,
                        ),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        'Vị càng quan trọng thì càng được ưu tiên khi chọn món',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          color: AppTokens.muted,
                        ),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        'Chọn vị riêng cho một bữa sẽ giữ nguyên khẩu vị đã lưu',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          color: AppTokens.muted,
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
        bottomNavigationBar: SafeArea(
          top: false,
          child: Container(
            padding: const EdgeInsets.symmetric(
              horizontal: AppTokens.space16,
              vertical: AppTokens.space12,
            ),
            decoration: const BoxDecoration(
              color: AppTokens.surface,
              border: Border(top: BorderSide(color: AppTokens.border)),
            ),
            child: Row(
              children: <Widget>[
                Expanded(
                  flex: 2,
                  child: OutlinedButton(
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
                  flex: 3,
                  child: FilledButton(
                    onPressed: _saving ? null : _save,
                    child: Text(_saving ? 'Đang lưu…' : 'Lưu'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill({required this.label, this.accent = false});

  final String label;
  final bool accent;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppTokens.space12,
        vertical: AppTokens.space4,
      ),
      decoration: BoxDecoration(
        color: accent ? AppTokens.brandSoft : AppTokens.canvasWarm,
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
      ),
      child: Text(
        label,
        style: textTheme.labelMedium?.copyWith(
          fontFamily: AppTokens.bodyFont,
          fontWeight: FontWeight.w600,
          color: accent ? AppTokens.brand : AppTokens.muted,
        ),
      ),
    );
  }
}

class _AxisSection extends StatelessWidget {
  const _AxisSection({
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

  IconData get _icon => switch (axis) {
    TasteAxis.spicy => Icons.local_fire_department_outlined,
    TasteAxis.sweet => Icons.cake_outlined,
    TasteAxis.salty => Icons.grain_rounded,
    TasteAxis.sour => Icons.eco_outlined,
    TasteAxis.rich => Icons.soup_kitchen_outlined,
  };

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    final active = target != null;

    return Padding(
      padding: const EdgeInsets.all(AppTokens.space16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Icon(
                _icon,
                size: 18,
                color: active ? AppTokens.brand : AppTokens.muted,
              ),
              const SizedBox(width: AppTokens.space8),
              Expanded(
                child: Text(
                  axis.label,
                  style: textTheme.titleMedium?.copyWith(
                    fontFamily: AppTokens.bodyFont,
                    fontWeight: FontWeight.w700,
                    color: AppTokens.ink,
                  ),
                ),
              ),
              const SizedBox(width: AppTokens.space8),
              Flexible(
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppTokens.space8,
                    vertical: AppTokens.space4,
                  ),
                  decoration: BoxDecoration(
                    color: active ? AppTokens.brandSoft : AppTokens.canvasWarm,
                    borderRadius: BorderRadius.circular(AppTokens.chipRadius),
                  ),
                  child: Text(
                    active ? tasteLevelLabel(target!) : 'Chưa chọn',
                    style: textTheme.labelMedium?.copyWith(
                      fontFamily: AppTokens.bodyFont,
                      fontWeight: FontWeight.w600,
                      color: active ? AppTokens.brand : AppTokens.muted,
                    ),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: AppTokens.space12),
          TasteScale(axis: axis, value: target, onChanged: onTargetChanged),
          if (active)
            PopupMenuButton<int>(
              tooltip: 'Đổi mức quan trọng của vị ${axis.label.toLowerCase()}',
              initialValue: weight,
              onSelected: onWeightChanged,
              itemBuilder: (context) => [
                for (int i = 1; i <= 3; i++)
                  PopupMenuItem(value: i, child: Text(tasteWeightLabel(i))),
              ],
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 48),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        'Ưu tiên',
                        style: textTheme.bodySmall?.copyWith(
                          color: AppTokens.muted,
                        ),
                      ),
                    ),
                    Flexible(
                      flex: 2,
                      child: Text(
                        tasteWeightLabel(weight),
                        style: textTheme.labelLarge,
                      ),
                    ),
                    const Icon(
                      Icons.expand_more_rounded,
                      size: 18,
                      color: AppTokens.muted,
                    ),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }
}
