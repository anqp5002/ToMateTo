import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import 'taste_events.dart';
import 'taste_models.dart';
import 'taste_scale.dart';
import 'taste_session_controller.dart';

/// D4 panel on `PostDetailScreen`: grounded recipe hints, private X4 adjustment,
/// diff view, discard draft, post-cook feedback, and standalone tasting rating (`RATE_LEVEL`).
final class TasteRecipePanel extends StatefulWidget {
  const TasteRecipePanel({
    super.key,
    required this.postId,
    required this.hasRecipe,
    required this.session,
    required this.tracker,
    this.instructions = const <String>[],
    this.onHighlightStep,
    this.onReloadPost,
  });

  final String postId;
  final bool hasRecipe;
  final TasteSessionController session;
  final TasteEventTracker tracker;
  final List<String> instructions;
  final ValueChanged<int>? onHighlightStep;
  final VoidCallback? onReloadPost;

  @override
  State<TasteRecipePanel> createState() => _TasteRecipePanelState();
}

final class _TasteRecipePanelState extends State<TasteRecipePanel> {
  final TextEditingController _servingsController = TextEditingController();
  TasteDetail? _detail;
  TasteAdjustment? _draft;
  bool _loading = false;
  bool _adjusting = false;
  bool _discarding = false;
  String? _error;
  String? _servingsError;
  String? _feedbackStatus;
  TasteAxis _rateAxis = TasteAxis.spicy;
  int? _rateLevel;
  bool _submittingRate = false;
  int _generation = -1;
  bool _showTechnicalDetails = false;
  bool _showRating = false;
  bool _schemaUnavailable = false;
  bool _feedbackAccepted = false;

  bool _accepted(Result<List<TasteReceipt>> result) =>
      result is Success<List<TasteReceipt>> &&
      result.value.length == 1 &&
      result.value.single.accepted;

  bool _isValidDraft(TasteAdjustment draft, TasteDetail detail) {
    if (detail.recipeVersion == null ||
        draft.recipeVersion != detail.recipeVersion) {
      return false;
    }
    if (widget.instructions.isEmpty) {
      return draft.stepIndex >= 0;
    }
    if (draft.stepIndex < 0 || draft.stepIndex >= widget.instructions.length) {
      return false;
    }
    return widget.instructions[draft.stepIndex].trim() ==
        draft.originalStep.trim();
  }

  @override
  void initState() {
    super.initState();
    widget.session.addListener(_onSessionChanged);
    _loadDetail();
  }

  @override
  void didUpdateWidget(TasteRecipePanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.postId != widget.postId) {
      _loadDetail();
    } else if (_draft != null &&
        _detail != null &&
        !_isValidDraft(_draft!, _detail!)) {
      _draft = null;
    }
  }

  @override
  void dispose() {
    widget.session.removeListener(_onSessionChanged);
    _servingsController.dispose();
    super.dispose();
  }

  void _onSessionChanged() {
    if (_generation != widget.session.generation) {
      _loadDetail();
    }
  }

  Future<void> _loadDetail() async {
    if (!widget.session.isLoggedIn) {
      setState(() {
        _detail = null;
        _draft = null;
        _loading = false;
        _error = null;
      });
      return;
    }
    final gen = widget.session.generation;
    _generation = gen;
    setState(() {
      _loading = true;
      _schemaUnavailable = false;
      _showRating = false;
      _rateLevel = null;
      _feedbackStatus = null;
      _error = null;
    });
    final res = await widget.session.gateway.detail(
      sessionId: widget.session.sessionId,
      postId: widget.postId,
      intent: widget.session.intent,
    );
    if (!mounted || gen != widget.session.generation) return;
    switch (res) {
      case Success<TasteDetail>(:final value):
        final active = value.activeDraft;
        final validDraft = active != null && _isValidDraft(active, value)
            ? active
            : null;
        final staleDraft = active != null && validDraft == null;
        setState(() {
          _loading = false;
          _detail = value;
          _draft = validDraft;
          _error = staleDraft
              ? 'Công thức vừa được cập nhật nên bản chỉnh cũ không còn khớp. Vui lòng tải lại.'
              : null;
        });
        if (staleDraft) {
          widget.onReloadPost?.call();
        }
      case Failure<TasteDetail>(:final failure):
        setState(() {
          _schemaUnavailable = failure.apiCode == 'GRAPHQL_VALIDATION_FAILED';
          _loading = false;
          _error = failure.kind == FailureKind.serviceUnavailable
              ? serviceUnavailableMessage
              : 'Chưa tải được gợi ý cho món này';
        });
    }
  }

  Future<void> _adjust(TasteHint hint) async {
    final detail = _detail;
    if (detail == null || detail.recipeVersion == null || _adjusting) return;
    final rawServings = _servingsController.text.trim();
    int? parsedServings;
    if (rawServings.isNotEmpty) {
      final parsed = int.tryParse(rawServings);
      if (parsed == null || parsed < 1 || parsed > 100) {
        setState(() {
          _servingsError = 'Số người ăn phải là số nguyên từ 1 đến 100';
        });
        return;
      }
      parsedServings = parsed;
    }
    setState(() {
      _adjusting = true;
      _error = null;
      _servingsError = null;
      _feedbackStatus = null;
    });
    final res = await widget.session.gateway.adjustRecipe(
      requestId: TasteSessionController.nextRequestId('adj'),
      token: detail.token,
      recipeVersion: detail.recipeVersion!,
      axis: hint.axis,
      servings: parsedServings,
    );
    if (!mounted) return;
    switch (res) {
      case Success<TasteAdjustment>(:final value):
        if (!_isValidDraft(value, detail)) {
          setState(() {
            _adjusting = false;
            _draft = null;
            _error = 'Công thức vừa thay đổi nên bước chỉnh không còn khớp. Đang tải lại công thức…';
          });
          widget.onReloadPost?.call();
          return;
        }
        setState(() {
          _adjusting = false;
          _draft = value;
        });
        widget.onHighlightStep?.call(value.stepIndex);
      case Failure<TasteAdjustment>(:final failure):
        setState(() {
          _adjusting = false;
          _error =
              failure.kind == FailureKind.conflict ||
                  failure.apiCode == 'CONFLICT'
              ? 'Công thức vừa được tác giả cập nhật. Vui lòng tải lại gợi ý.'
              : failure.kind == FailureKind.rateLimited ||
                    failure.apiCode == 'RATE_LIMITED'
              ? 'Bạn yêu cầu gợi ý quá nhanh. Vui lòng thử lại sau ít phút.'
              : 'Chưa tạo được bản chỉnh, bạn có thể thử lại sau';
        });
    }
  }

  Future<void> _discardDraft() async {
    final draft = _draft;
    if (draft == null || _discarding) return;
    setState(() {
      _discarding = true;
      _error = null;
    });
    final res = await widget.session.gateway.discardDraft(
      draftId: draft.draftId,
      requestId: TasteSessionController.nextRequestId('disc'),
    );
    if (!mounted) return;
    setState(() {
      _discarding = false;
      if (res is Success<bool> && res.value) {
        _draft = null;
        _feedbackAccepted = true;
        _feedbackStatus =
            'Đã bỏ bản điều chỉnh riêng. Công thức gốc vẫn giữ nguyên.';
      } else {
        _error = 'Chưa thể bỏ bản điều chỉnh. Vui lòng thử lại.';
      }
    });
  }

  Future<void> _sendCookFeedback(TasteAction action, String label) async {
    final detail = _detail;
    final draft = _draft;
    if (detail == null || draft == null || !_isValidDraft(draft, detail)) {
      return;
    }
    final res = await widget.tracker.sendImmediate(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('cook'),
        token: detail.token,
        action: action,
        observedAt: DateTime.now().toUtc(),
        draftId: draft.draftId,
        axis: draft.axis,
      ),
    );
    if (!mounted) return;
    setState(() {
      _feedbackAccepted = _accepted(res);
      _feedbackStatus = _feedbackAccepted
          ? 'Đã ghi nhận “$label” cho lần nấu sau'
          : 'Chưa gửi được phản hồi, vui lòng thử lại';
    });
  }

  Future<void> _sendRecommendationFeedback(
    TasteAction action,
    String label,
  ) async {
    final detail = _detail;
    if (detail == null) return;
    final res = await widget.tracker.sendImmediate(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('rec'),
        token: detail.token,
        action: action,
        observedAt: DateTime.now().toUtc(),
      ),
    );
    if (!mounted) return;
    setState(() {
      _feedbackAccepted = _accepted(res);
      _feedbackStatus = _feedbackAccepted
          ? 'Đã ghi nhận “$label”'
          : 'Chưa gửi được phản hồi, vui lòng thử lại';
    });
  }

  Future<void> _submitTastingRating() async {
    final detail = _detail;
    final level = _rateLevel;
    final axis = _rateAxis;
    if (detail == null || level == null || _submittingRate) return;
    setState(() => _submittingRate = true);
    final res = await widget.tracker.sendImmediate(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('rate'),
        token: detail.token,
        action: TasteAction.rateLevel,
        observedAt: DateTime.now().toUtc(),
        axis: axis,
        perceivedLevel: level,
      ),
    );
    if (!mounted) return;
    setState(() {
      _submittingRate = false;
      _feedbackAccepted = _accepted(res);
      _feedbackStatus = _feedbackAccepted
          ? 'Đã ghi nhận vị ${axis.label.toLowerCase()} ở mức $level'
          : 'Chưa gửi được đánh giá, vui lòng thử lại';
    });
  }

  String? _introText(TasteDetail? detail) {
    if (_loading) {
      return widget.hasRecipe ? 'Đang xem công thức' : 'Đang tải thông tin món';
    }
    if (detail == null) return null;
    if (widget.hasRecipe && detail.hints.isEmpty) {
      return 'Chưa đủ thông tin để chỉnh công thức này';
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.session.isLoggedIn || _schemaUnavailable) {
      return const SizedBox.shrink();
    }
    final textTheme = Theme.of(context).textTheme;
    final detail = _detail;
    final intro = _introText(detail);

    return Container(
      margin: const EdgeInsets.only(top: AppTokens.space16),
      padding: const EdgeInsets.all(AppTokens.space16),
      decoration: BoxDecoration(
        color: AppTokens.surface,
        borderRadius: BorderRadius.circular(AppTokens.panelRadius),
        border: Border.all(color: AppTokens.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            children: <Widget>[
              const Icon(Icons.tune_rounded, size: 20, color: AppTokens.brand),
              const SizedBox(width: AppTokens.space8),
              Expanded(
                child: Text(
                  'Gợi ý theo khẩu vị của bạn',
                  style: textTheme.titleLarge?.copyWith(
                    fontFamily: AppTokens.bodyFont,
                    fontSize: 18,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.2,
                    color: AppTokens.ink,
                  ),
                ),
              ),
            ],
          ),
          if (intro != null) ...<Widget>[
            const SizedBox(height: AppTokens.space4),
            Text(
              intro,
              style: textTheme.bodySmall?.copyWith(
                fontFamily: AppTokens.bodyFont,
                color: AppTokens.muted,
              ),
            ),
          ],
          const SizedBox(height: AppTokens.space12),
          if (_loading)
            const Padding(
              padding: EdgeInsets.only(bottom: AppTokens.space12),
              child: LinearProgressIndicator(),
            ),
          if (_error case final msg?)
            Container(
              margin: const EdgeInsets.only(bottom: AppTokens.space12),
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
                  const SizedBox(height: AppTokens.space4),
                  TextButton(
                    onPressed: _loadDetail,
                    child: const Text('Thử lại'),
                  ),
                ],
              ),
            ),
          if (detail != null) ...<Widget>[
            if (detail.canAdjust && detail.hints.isNotEmpty) ...<Widget>[
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 280),
                child: TextField(
                  controller: _servingsController,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(
                    isDense: true,
                    labelText: 'Số người ăn (tùy chọn)',
                    hintText: 'Ví dụ 2',
                    errorText: _servingsError,
                  ),
                ),
              ),
              const SizedBox(height: AppTokens.space12),
            ],
            for (int i = 0; i < detail.hints.length; i++) ...<Widget>[
              if (i > 0)
                const Divider(
                  height: AppTokens.space24,
                  color: AppTokens.border,
                ),
              _HintBlock(
                hint: detail.hints[i],
                canAdjust: detail.canAdjust,
                adjusting: _adjusting,
                onHighlight: () =>
                    widget.onHighlightStep?.call(detail.hints[i].stepIndex),
                onAdjust: () => _adjust(detail.hints[i]),
              ),
            ],
            if (_draft case final draft?) ...<Widget>[
              const Divider(height: AppTokens.space24, color: AppTokens.border),
              Container(
                padding: const EdgeInsets.all(AppTokens.space12),
                decoration: const BoxDecoration(
                  color: AppTokens.successBackground,
                  border: Border(
                    left: BorderSide(color: AppTokens.success, width: 3),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      'Bản chỉnh riêng · Bước ${draft.stepIndex + 1} (${draft.axis.label})',
                      style: textTheme.titleSmall?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        fontWeight: FontWeight.w700,
                        color: AppTokens.success,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space8),
                    Text(
                      'Đề xuất: ${draft.suggestion}',
                      style: textTheme.bodyMedium?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        fontWeight: FontWeight.w600,
                        color: AppTokens.ink,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space4),
                    Text(
                      'Bước gốc: ${draft.originalStep}',
                      style: textTheme.bodySmall?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        color: AppTokens.muted,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space12),
                    Text(
                      'Phản hồi sau khi nấu thử',
                      style: textTheme.labelMedium?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        fontWeight: FontWeight.w600,
                        color: AppTokens.muted,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space8),
                    Wrap(
                      spacing: AppTokens.space8,
                      runSpacing: AppTokens.space8,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: <Widget>[
                        ActionChip(
                          label: const Text('Vừa vị'),
                          onPressed: () => _sendCookFeedback(
                            TasteAction.justRight,
                            'Vừa vị',
                          ),
                        ),
                        ActionChip(
                          label: Text(
                            draft.axis == TasteAxis.spicy
                                ? 'Vẫn quá cay'
                                : 'Vẫn quá đậm',
                          ),
                          onPressed: () => _sendCookFeedback(
                            TasteAction.tooHigh,
                            draft.axis == TasteAxis.spicy
                                ? 'Vẫn quá cay'
                                : 'Vẫn quá đậm',
                          ),
                        ),
                        ActionChip(
                          label: const Text('Hơi nhạt'),
                          onPressed: () =>
                              _sendCookFeedback(TasteAction.tooLow, 'Hơi nhạt'),
                        ),
                        TextButton(
                          onPressed: _discarding ? null : _discardDraft,
                          child: const Text('Bỏ bản chỉnh'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
            const Divider(height: AppTokens.space24, color: AppTokens.border),
            Text(
              'Món này hợp gu bạn không?',
              style: textTheme.titleSmall?.copyWith(
                fontFamily: AppTokens.bodyFont,
                fontWeight: FontWeight.w700,
                color: AppTokens.ink,
              ),
            ),
            const SizedBox(height: AppTokens.space8),
            Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space8,
              children: <Widget>[
                ActionChip(
                  avatar: const Icon(Icons.thumb_up_outlined, size: 16),
                  label: const Text('Hợp vị'),
                  onPressed: () =>
                      _sendRecommendationFeedback(TasteAction.match, 'Hợp vị'),
                ),
                ActionChip(
                  avatar: const Icon(Icons.thumb_down_outlined, size: 16),
                  label: const Text('Chưa hợp'),
                  onPressed: () => _sendRecommendationFeedback(
                    TasteAction.mismatch,
                    'Chưa hợp',
                  ),
                ),
              ],
            ),
            const Divider(height: AppTokens.space24, color: AppTokens.border),
            TextButton.icon(
              onPressed: () => setState(() => _showRating = !_showRating),
              icon: Icon(
                _showRating
                    ? Icons.expand_less_rounded
                    : Icons.expand_more_rounded,
              ),
              iconAlignment: IconAlignment.end,
              style: TextButton.styleFrom(
                alignment: Alignment.centerLeft,
                padding: EdgeInsets.zero,
              ),
              label: const Text('Chấm vị sau khi ăn'),
            ),
            if (_showRating) ...[
              const SizedBox(height: AppTokens.space4),
              Text(
                'Mức 0 là không có vị, mức 4 là rất đậm',
                style: textTheme.bodySmall?.copyWith(
                  fontFamily: AppTokens.bodyFont,
                  color: AppTokens.muted,
                ),
              ),
              const SizedBox(height: AppTokens.space8),
              DropdownButton<TasteAxis>(
                isExpanded: true,
                value: _rateAxis,
                items: [
                  for (final axis in TasteAxis.values)
                    DropdownMenuItem(value: axis, child: Text(axis.label)),
                ],
                onChanged: _submittingRate
                    ? null
                    : (axis) {
                        if (axis != null && axis != _rateAxis) {
                          setState(() {
                            _rateAxis = axis;
                            _rateLevel = null;
                          });
                        }
                      },
              ),
              const SizedBox(height: 8),
              TasteScale(
                axis: _rateAxis,
                value: _rateLevel,
                allowSkip: false,
                enabled: !_submittingRate,
                onChanged: (level) => setState(() => _rateLevel = level),
              ),
              if (_rateLevel case final lvl?)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text(
                    tasteLevelLabel(lvl),
                    style: textTheme.labelMedium,
                  ),
                ),
              const SizedBox(height: AppTokens.space12),
              Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton(
                  onPressed: _rateLevel == null || _submittingRate
                      ? null
                      : _submitTastingRating,
                  child: Text(_submittingRate ? 'Đang gửi…' : 'Gửi mức đã nếm'),
                ),
              ),
            ],
            if (_feedbackStatus case final status?) ...<Widget>[
              const SizedBox(height: AppTokens.space12),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Icon(
                      _feedbackAccepted
                          ? Icons.check_circle_outline_rounded
                          : Icons.error_outline,
                      size: 16,
                      color: _feedbackAccepted
                          ? AppTokens.success
                          : AppTokens.error,
                    ),
                  ),
                  const SizedBox(width: AppTokens.space8),
                  Expanded(
                    child: Text(
                      status,
                      style: textTheme.bodySmall?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        fontWeight: FontWeight.w600,
                        color: _feedbackAccepted
                            ? AppTokens.success
                            : AppTokens.error,
                      ),
                    ),
                  ),
                ],
              ),
            ],
            const Divider(height: AppTokens.space24, color: AppTokens.border),
            InkWell(
              key: const ValueKey<String>('taste_recipe_tech_toggle'),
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
                    vertical: AppTokens.space4,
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
                          widget.hasRecipe
                              ? 'Cách điều chỉnh'
                              : 'Cách dùng đánh giá',
                          style: textTheme.labelMedium?.copyWith(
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
                  bottom: AppTokens.space4,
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
                      widget.hasRecipe
                          ? 'Bản chỉnh chỉ dành cho bạn, công thức gốc được giữ nguyên'
                          : 'Bạn có thể chấm từng vị sau khi ăn',
                      style: textTheme.bodySmall?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        color: AppTokens.muted,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space4),
                    if (widget.hasRecipe)
                      Text(
                        'AI chỉ chỉnh khi bạn yêu cầu và giữ nguyên cách ghi nếu công thức thiếu định lượng',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          color: AppTokens.muted,
                        ),
                      ),
                    const SizedBox(height: AppTokens.space4),
                    Text(
                      'Bạn chấm vị để lần sau gợi ý sát hơn, khẩu vị đã lưu vẫn giữ nguyên',
                      style: textTheme.bodySmall?.copyWith(
                        fontFamily: AppTokens.bodyFont,
                        color: AppTokens.muted,
                      ),
                    ),
                    if (detail.recipeVersion case final version?) ...<Widget>[
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        'Phiên bản công thức: $version',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          fontWeight: FontWeight.w600,
                          color: AppTokens.ink,
                        ),
                      ),
                    ],
                    if (detail.hints.isNotEmpty) ...<Widget>[
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        'Căn cứ đối chiếu: ${detail.hints.map((h) => '${h.axis.label} (bước ${h.stepIndex + 1}, nguyên liệu ${h.ingredientIndex + 1})').join('; ')}',
                        style: textTheme.bodySmall?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          color: AppTokens.muted,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
          ] else if (_feedbackStatus case final status?) ...<Widget>[
            const SizedBox(height: AppTokens.space8),
            Text(
              status,
              style: textTheme.bodySmall?.copyWith(
                fontFamily: AppTokens.bodyFont,
                fontWeight: FontWeight.w600,
                color: AppTokens.success,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _HintBlock extends StatelessWidget {
  const _HintBlock({
    required this.hint,
    required this.canAdjust,
    required this.adjusting,
    required this.onHighlight,
    required this.onAdjust,
  });

  final TasteHint hint;
  final bool canAdjust;
  final bool adjusting;
  final VoidCallback onHighlight;
  final VoidCallback onAdjust;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        InkWell(
          borderRadius: BorderRadius.circular(AppTokens.controlRadius),
          onTap: onHighlight,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: AppTokens.space4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Wrap(
                  spacing: AppTokens.space8,
                  runSpacing: AppTokens.space4,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: <Widget>[
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: AppTokens.space8,
                        vertical: AppTokens.space4,
                      ),
                      decoration: BoxDecoration(
                        color: AppTokens.brandSoft,
                        borderRadius: BorderRadius.circular(
                          AppTokens.chipRadius,
                        ),
                      ),
                      child: Text(
                        '${hint.axis.label} · Bước ${hint.stepIndex + 1}',
                        style: textTheme.labelMedium?.copyWith(
                          fontFamily: AppTokens.bodyFont,
                          fontWeight: FontWeight.w700,
                          color: AppTokens.brand,
                        ),
                      ),
                    ),
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        Text(
                          'Xem bước',
                          style: textTheme.labelMedium?.copyWith(
                            fontFamily: AppTokens.bodyFont,
                            color: AppTokens.muted,
                          ),
                        ),
                        const Icon(
                          Icons.chevron_right_rounded,
                          size: 16,
                          color: AppTokens.muted,
                        ),
                      ],
                    ),
                  ],
                ),
                const SizedBox(height: AppTokens.space8),
                Text(
                  hint.description.trim().replaceFirst(RegExp(r'[.。]+$'), ''),
                  style: textTheme.bodyMedium?.copyWith(
                    fontFamily: AppTokens.bodyFont,
                    color: AppTokens.ink,
                    height: 1.45,
                  ),
                ),
              ],
            ),
          ),
        ),
        if (canAdjust) ...<Widget>[
          const SizedBox(height: AppTokens.space8),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.icon(
              onPressed: adjusting ? null : onAdjust,
              icon: adjusting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.tune_rounded, size: 18),
              label: Text(adjusting ? 'Đang tạo gợi ý…' : 'Chỉnh theo khẩu vị'),
            ),
          ),
        ],
      ],
    );
  }
}
