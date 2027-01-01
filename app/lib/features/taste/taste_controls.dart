import 'package:flutter/material.dart';

import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/app_buttons.dart';
import 'taste_models.dart';
import 'taste_scale.dart';
import 'taste_session_controller.dart';

/// Quick session-intent chip strip shared across Feed, Search, and Nearby (D1/H3).
final class TasteIntentBar extends StatelessWidget {
  const TasteIntentBar({
    super.key,
    required this.session,
    this.onOpenPicker,
    this.compact = false,
  });

  final TasteSessionController session;
  final VoidCallback? onOpenPicker;
  final bool compact;

  String _summary(TasteOverride item) {
    final name = item.axis.label;
    if (item.minimum != null && item.maximum != null) {
      return '$name ${item.minimum}–${item.maximum}';
    }
    if (item.minimum != null) return '$name từ mức ${item.minimum}';
    if (item.maximum != null) return '$name tối đa ${item.maximum}';
    return '$name mức ${item.target}';
  }

  bool get _isLowSpicy => session.intent.any(
    (o) => o.axis == TasteAxis.spicy && o.target <= 1 && !o.isHardConstrained,
  );

  bool get _isStrictLowSpicy => session.intent.any(
    (o) => o.axis == TasteAxis.spicy && o.maximum != null && o.maximum! <= 1,
  );

  void _changeSpice(TasteOverride? next) {
    session.applyIntent([
      for (final item in session.intent)
        if (item.axis != TasteAxis.spicy) item,
      ?next,
    ]);
  }

  void _toggleLowSpicy() {
    if (_isStrictLowSpicy ||
        session.intent.any(
          (o) => o.axis == TasteAxis.spicy && o.isHardConstrained,
        )) {
      return;
    }
    _changeSpice(
      _isLowSpicy
          ? null
          : const TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3),
    );
  }

  void _toggleStrictLowSpicy() {
    _changeSpice(
      TasteOverride(
        axis: TasteAxis.spicy,
        target: 1,
        weight: 3,
        maximum: _isStrictLowSpicy ? null : 1,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: session,
      builder: (context, _) {
        if (compact && session.hasIntent) {
          return Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final item in session.intent)
                InputChip(
                  label: Text(_summary(item)),
                  deleteButtonTooltipMessage:
                      'Bỏ lựa chọn vị ${item.axis.label.toLowerCase()}',
                  onDeleted: () => session.applyIntent([
                    for (final o in session.intent)
                      if (o.axis != item.axis) o,
                  ]),
                  onPressed:
                      onOpenPicker ??
                      () => showTasteIntentSheet(context, session: session),
                ),
            ],
          );
        }
        return SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: <Widget>[
              FilterChip(
                label: const Text('Ít cay hôm nay'),
                selected: _isLowSpicy || _isStrictLowSpicy,
                onSelected:
                    session.intent.any(
                      (o) => o.axis == TasteAxis.spicy && o.isHardConstrained,
                    )
                    ? null
                    : (_) => _toggleLowSpicy(),
              ),
              const SizedBox(width: AppTokens.space8),
              FilterChip(
                label: const Text('Chỉ hiện món ít cay'),
                selected: _isStrictLowSpicy,
                onSelected: (_) => _toggleStrictLowSpicy(),
              ),
              const SizedBox(width: AppTokens.space8),
              ActionChip(
                avatar: const Icon(Icons.tune_rounded, size: 17),
                label: Text(
                  session.hasIntent ? 'Đổi vị bữa này' : 'Chọn vị nhanh',
                ),
                onPressed:
                    onOpenPicker ??
                    () => showTasteIntentSheet(context, session: session),
              ),
              if (session.hasIntent) ...<Widget>[
                const SizedBox(width: AppTokens.space8),
                ActionChip(
                  avatar: const Icon(Icons.close_rounded, size: 17),
                  label: const Text('Xóa lựa chọn'),
                  onPressed: session.clearIntent,
                ),
                const SizedBox(width: AppTokens.space8),
                ActionChip(
                  avatar: const Icon(Icons.restart_alt_rounded, size: 17),
                  label: const Text('Kết thúc bữa này'),
                  onPressed: session.resetTemporarySession,
                ),
              ],
            ],
          ),
        );
      },
    );
  }
}

/// Bottom sheet for choosing temporary session overrides + optional preview-confirmed save.
Future<void> showTasteIntentSheet(
  BuildContext context, {
  required TasteSessionController session,
}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    backgroundColor: AppTokens.surface,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(
        top: Radius.circular(AppTokens.panelRadius),
      ),
    ),
    builder: (_) => _TasteIntentSheetBody(session: session),
  );
}

class _TasteIntentSheetBody extends StatefulWidget {
  const _TasteIntentSheetBody({required this.session});

  final TasteSessionController session;

  @override
  State<_TasteIntentSheetBody> createState() => _TasteIntentSheetBodyState();
}

class _TasteIntentSheetBodyState extends State<_TasteIntentSheetBody> {
  final Map<TasteAxis, int?> _targets = <TasteAxis, int?>{};
  final Map<TasteAxis, int> _weights = <TasteAxis, int>{};
  final Map<TasteAxis, bool> _hardMax = <TasteAxis, bool>{};
  bool _savingProfile = false;

  @override
  void initState() {
    super.initState();
    for (final axis in TasteAxis.values) {
      _targets[axis] = null;
      _weights[axis] = axis == TasteAxis.spicy ? 3 : 1;
      _hardMax[axis] = false;
    }
    for (final item in widget.session.intent) {
      _targets[item.axis] = item.target;
      _weights[item.axis] = item.weight;
      _hardMax[item.axis] = item.maximum != null;
    }
  }

  List<TasteOverride> _buildOverrides() {
    final result = <TasteOverride>[];
    for (final axis in TasteAxis.values) {
      final target = _targets[axis];
      if (target == null) continue;
      final hard = _hardMax[axis] == true;
      final previous = widget.session.intent
          .where((v) => v.axis == axis)
          .firstOrNull;
      if (previous != null &&
          previous.target == target &&
          hard == (previous.maximum != null)) {
        result.add(previous);
        continue;
      }
      result.add(
        TasteOverride(
          axis: axis,
          target: target,
          weight: _weights[axis] ?? 1,
          maximum: hard ? target : null,
        ),
      );
    }
    return result;
  }

  Future<void> _saveIntoProfile() async {
    final overrides = _buildOverrides();
    if (overrides.isEmpty || _savingProfile) return;
    final summary = overrides
        .map((o) => '${o.axis.label}: ${tasteLevelLabel(o.target)}')
        .join(', ');
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Lưu vào khẩu vị của tôi?'),
        content: Text(
          'Bạn sẽ lưu $summary. Mức tối đa chỉ áp dụng cho bữa này.',
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialog).pop(false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialog).pop(true),
            child: const Text('Xác nhận lưu'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _savingProfile = true);
    final merged = <TasteAxis, TastePreference>{
      for (final p in widget.session.savedProfile.preferences) p.axis: p,
      for (final o in overrides) o.axis: o.toPreference(),
    };
    final res = await widget.session.saveProfile(merged.values.toList());
    if (!mounted) return;
    setState(() => _savingProfile = false);
    if (res is Success<TasteProfile>) {
      widget.session.applyIntent(overrides);
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Đã lưu khẩu vị')));
      Navigator.of(context).pop();
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Chưa thể lưu hồ sơ khẩu vị. Vui lòng thử lại.'),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final bottomInset = MediaQuery.viewInsetsOf(context).bottom;
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(
          AppTokens.space16,
          AppTokens.space16,
          AppTokens.space16,
          AppTokens.space16 + bottomInset,
        ),
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(
                'Bữa này bạn muốn ăn thế nào?',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: AppTokens.space4),
              const Text(
                'Chọn từ 0 đến 4 hoặc bỏ qua để giữ vị đã lưu',
                style: TextStyle(fontSize: 13.5, color: AppTokens.muted),
              ),
              const SizedBox(height: AppTokens.space16),
              for (final axis in TasteAxis.values) ...<Widget>[
                Wrap(
                  spacing: 12,
                  alignment: WrapAlignment.spaceBetween,
                  children: <Widget>[
                    Text(
                      axis.label,
                      style: const TextStyle(
                        fontWeight: FontWeight.w700,
                        color: AppTokens.ink,
                      ),
                    ),
                    Text(
                      _targets[axis] == null
                          ? 'Không đổi'
                          : tasteLevelLabel(_targets[axis]!),
                      style: const TextStyle(
                        fontSize: 12.5,
                        color: AppTokens.muted,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: AppTokens.space4),
                TasteScale(
                  axis: axis,
                  value: _targets[axis],
                  onChanged: (level) => setState(() {
                    _targets[axis] = level;
                    if (level == null) _hardMax[axis] = false;
                  }),
                ),
                if (_targets[axis] != null)
                  CheckboxListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    value: _hardMax[axis] == true,
                    onChanged: (val) =>
                        setState(() => _hardMax[axis] = val == true),
                    title: Text(
                      'Chỉ chọn món có độ ${axis.label.toLowerCase()} tối đa mức ${_targets[axis]}',
                      style: const TextStyle(fontSize: 13.5),
                    ),
                  ),
                const SizedBox(height: AppTokens.space8),
              ],
              const Divider(),
              SwitchListTile.adaptive(
                contentPadding: EdgeInsets.zero,
                title: const Text('Gợi ý theo hoạt động gần đây'),
                subtitle: const Text(
                  'Dựa vào món bạn tìm, mở hoặc lưu trong 20 phút qua',
                ),
                value: widget.session.trail.enabled,
                onChanged: (v) {
                  widget.session.setTrailEnabled(v);
                  setState(() {});
                },
              ),
              if (widget.session.isLoggedIn && _buildOverrides().isNotEmpty)
                TextButton.icon(
                  onPressed: _savingProfile ? null : _saveIntoProfile,
                  icon: const Icon(Icons.bookmark_add_outlined, size: 18),
                  label: const Text('Lưu làm khẩu vị mặc định'),
                ),
              const SizedBox(height: AppTokens.space8),
              PrimaryButton(
                label: 'Áp dụng',
                onPressed: () {
                  final intent = _buildOverrides();
                  if (intent.isNotEmpty || widget.session.hasIntent) {
                    widget.session.applyIntent(intent);
                  }
                  Navigator.of(context).pop();
                },
              ),
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                children: <Widget>[
                  TextButton(
                    onPressed: () {
                      widget.session.resetTemporarySession();
                      Navigator.of(context).pop();
                    },
                    child: const Text('Kết thúc bữa này'),
                  ),
                  TextButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Hủy'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

Future<void> showTasteExplanationSheet(
  BuildContext context, {
  required TasteHit hit,
  String? detail,
  String? reason,
  VoidCallback? hide,
}) => showModalBottomSheet<void>(
  context: context,
  backgroundColor: AppTokens.surface,
  showDragHandle: true,
  isScrollControlled: true,
  builder: (ctx) => SafeArea(
    child: SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(22, 0, 22, 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Vì sao chọn món này?',
            style: Theme.of(ctx).textTheme.titleLarge,
          ),
          const SizedBox(height: 12),
          Text(reason ?? hit.shortReasonText()),
          if (hit.matchScore case final score?) ...[
            const SizedBox(height: 16),
            Text(
              'Điểm khớp ${score.toStringAsFixed(score % 1 == 0 ? 0 : 2).replaceAll(".", ",")}/100',
              style: Theme.of(ctx).textTheme.titleMedium,
            ),
            const Text(
              'Điểm càng cao thì vị món càng gần mức bạn chọn',
              style: TextStyle(color: AppTokens.muted, fontSize: 14),
            ),
          ],
          if (hit.matchedAxes.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                'Vị đã so sánh · ${hit.matchedAxes.map((a) => a.label.toLowerCase()).join(", ")}',
              ),
            ),
          if (hit.calibratedAxes.isNotEmpty)
            Text(
              'Đã tính theo cảm nhận của bạn về độ ${hit.calibratedAxes.map((a) => a.label.toLowerCase()).join(", ")}',
            ),
          if (detail != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(detail),
            ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 12,
            children: [
              if (hide != null)
                TextButton.icon(
                  onPressed: () {
                    Navigator.of(ctx).pop();
                    hide();
                  },
                  icon: const Icon(Icons.visibility_off_outlined),
                  label: const Text('Không quan tâm'),
                ),
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: const Text('Đóng'),
              ),
            ],
          ),
        ],
      ),
    ),
  ),
);
