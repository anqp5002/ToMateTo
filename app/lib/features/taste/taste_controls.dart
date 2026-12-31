import 'package:flutter/material.dart';

import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/app_buttons.dart';
import 'taste_models.dart';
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

  bool get _isLowSpicy => session.intent.any(
    (o) => o.axis == TasteAxis.spicy && o.target <= 1 && !o.isHardConstrained,
  );

  bool get _isStrictLowSpicy => session.intent.any(
    (o) => o.axis == TasteAxis.spicy && o.maximum != null && o.maximum! <= 1,
  );

  void _toggleLowSpicy() {
    if (_isLowSpicy) {
      session.clearIntent();
      return;
    }
    session.applyIntent(const <TasteOverride>[
      TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3),
    ]);
  }

  void _toggleStrictLowSpicy() {
    if (_isStrictLowSpicy) {
      session.applyIntent(const <TasteOverride>[
        TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3),
      ]);
      return;
    }
    session.applyIntent(const <TasteOverride>[
      TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3, maximum: 1),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: session,
      builder: (context, _) {
        return SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: <Widget>[
              FilterChip(
                label: const Text('Ít cay hôm nay'),
                selected: _isLowSpicy || _isStrictLowSpicy,
                onSelected: (_) => _toggleLowSpicy(),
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
                  session.hasIntent ? 'Đổi khẩu vị phiên' : 'Chọn vị nhanh',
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
                  label: const Text('Kết thúc phiên'),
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
          'Hồ sơ mặc định sẽ cập nhật thành: $summary. Giới hạn lọc cứng chỉ áp dụng trong phiên hôm nay.',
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
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Đã lưu vào khẩu vị của tôi.')),
      );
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
                'Chọn vị cho phiên hôm nay',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: AppTokens.space4),
              const Text(
                'Lựa chọn này ưu tiên trên bảng tin, tìm kiếm và bản đồ mà không sửa khẩu vị mặc định.',
                style: TextStyle(fontSize: 13.5, color: AppTokens.muted),
              ),
              const SizedBox(height: AppTokens.space16),
              for (final axis in TasteAxis.values) ...<Widget>[
                Row(
                  children: <Widget>[
                    Text(
                      axis.label,
                      style: const TextStyle(
                        fontWeight: FontWeight.w700,
                        color: AppTokens.ink,
                      ),
                    ),
                    const Spacer(),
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
                Wrap(
                  spacing: AppTokens.space8,
                  runSpacing: AppTokens.space4,
                  children: <Widget>[
                    ChoiceChip(
                      label: const Text('Bỏ qua'),
                      selected: _targets[axis] == null,
                      onSelected: (_) => setState(() {
                        _targets[axis] = null;
                        _hardMax[axis] = false;
                      }),
                    ),
                    for (int lvl = 0; lvl <= 4; lvl++)
                      ChoiceChip(
                        label: Text('$lvl'),
                        selected: _targets[axis] == lvl,
                        onSelected: (_) => setState(() => _targets[axis] = lvl),
                      ),
                  ],
                ),
                if (_targets[axis] != null)
                  CheckboxListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    value: _hardMax[axis] == true,
                    onChanged: (val) =>
                        setState(() => _hardMax[axis] = val == true),
                    title: Text(
                      'Chỉ hiện món có ${axis.label.toLowerCase()} ≤ ${_targets[axis]}',
                      style: const TextStyle(fontSize: 13.5),
                    ),
                  ),
                const SizedBox(height: AppTokens.space8),
              ],
              if (widget.session.isLoggedIn) ...<Widget>[
                OutlinedButton.icon(
                  onPressed: _savingProfile || _buildOverrides().isEmpty
                      ? null
                      : _saveIntoProfile,
                  icon: const Icon(Icons.bookmark_add_outlined, size: 18),
                  label: const Text('Lưu thành khẩu vị riêng'),
                ),
                const SizedBox(height: AppTokens.space8),
              ],
              Wrap(
                spacing: AppTokens.space8,
                runSpacing: AppTokens.space8,
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: <Widget>[
                  TextButton(
                    onPressed: () {
                      widget.session.clearIntent();
                      Navigator.of(context).pop();
                    },
                    child: const Text('Bỏ chọn'),
                  ),
                  TextButton(
                    onPressed: () {
                      widget.session.resetTemporarySession();
                      Navigator.of(context).pop();
                    },
                    child: const Text('Kết thúc phiên'),
                  ),
                  TextButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Hủy'),
                  ),
                  PrimaryButton(
                    label: 'Áp dụng',
                    onPressed: () {
                      widget.session.applyIntent(_buildOverrides());
                      Navigator.of(context).pop();
                    },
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

/// Explanation & hide strip rendered on a Taste hit card (D1).
final class TasteHitMetaBar extends StatelessWidget {
  const TasteHitMetaBar({super.key, required this.hit, required this.onHide});

  final TasteHit hit;
  final VoidCallback onHide;

  @override
  Widget build(BuildContext context) {
    final score = hit.matchScore;
    final scoreLabel = score == null
        ? 'Chưa đủ dữ liệu'
        : 'Hợp ${score.toStringAsFixed(score % 1 == 0 ? 0 : 2)}%';

    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppTokens.space12,
        vertical: AppTokens.space8,
      ),
      color: AppTokens.canvasWarm,
      child: Row(
        children: <Widget>[
          Expanded(
            child: InkWell(
              onTap: () => showTasteExplanationSheet(context, hit: hit),
              child: Wrap(
                spacing: AppTokens.space8,
                runSpacing: AppTokens.space4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: <Widget>[
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: AppTokens.brandSoft,
                      borderRadius: BorderRadius.circular(AppTokens.chipRadius),
                    ),
                    child: Text(
                      scoreLabel,
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        color: AppTokens.brand,
                      ),
                    ),
                  ),
                  Text(
                    hit.shortReasonText(),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 12.5,
                      color: AppTokens.ink,
                    ),
                  ),
                ],
              ),
            ),
          ),
          IconButton(
            tooltip: 'Không quan tâm',
            icon: const Icon(
              Icons.visibility_off_outlined,
              size: 18,
              color: AppTokens.muted,
            ),
            onPressed: onHide,
          ),
        ],
      ),
    );
  }
}

Future<void> showTasteExplanationSheet(
  BuildContext context, {
  required TasteHit hit,
}) {
  return showModalBottomSheet<void>(
    context: context,
    backgroundColor: AppTokens.surface,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(
        top: Radius.circular(AppTokens.panelRadius),
      ),
    ),
    builder: (sheet) => SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(AppTokens.space16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              'Vì sao món này được ưu tiên',
              style: Theme.of(sheet).textTheme.titleLarge,
            ),
            const SizedBox(height: AppTokens.space8),
            Text(
              hit.shortReasonText(),
              style: const TextStyle(fontSize: 15, color: AppTokens.ink),
            ),
            const SizedBox(height: AppTokens.space12),
            if (hit.matchScore != null)
              Text(
                'Điểm khớp khẩu vị (H): ${hit.matchScore!.toStringAsFixed(2)} / 100',
                style: const TextStyle(
                  fontWeight: FontWeight.w600,
                  color: AppTokens.brand,
                ),
              ),
            if (hit.matchedAxes.isNotEmpty) ...<Widget>[
              const SizedBox(height: AppTokens.space8),
              Text(
                'Trục đã so sánh: ${hit.matchedAxes.map((a) => a.label).join(', ')}',
              ),
            ],
            if (hit.missingAxes.isNotEmpty) ...<Widget>[
              const SizedBox(height: AppTokens.space4),
              Text(
                'Trục còn thiếu dữ liệu: ${hit.missingAxes.map((a) => a.label).join(', ')}',
                style: const TextStyle(color: AppTokens.muted),
              ),
            ],
            if (hit.calibratedAxes.isNotEmpty) ...<Widget>[
              const SizedBox(height: AppTokens.space4),
              Text(
                'Đã hiệu chỉnh thang cảm nhận: ${hit.calibratedAxes.map((a) => a.label).join(', ')}',
                style: const TextStyle(fontSize: 13, color: AppTokens.success),
              ),
            ],
            const SizedBox(height: AppTokens.space16),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(
                onPressed: () => Navigator.of(sheet).pop(),
                child: const Text('Đóng'),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}
