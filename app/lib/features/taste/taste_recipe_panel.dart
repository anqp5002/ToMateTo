import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/app_buttons.dart';
import 'taste_events.dart';
import 'taste_models.dart';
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
    this.onHighlightStep,
  });

  final String postId;
  final bool hasRecipe;
  final TasteSessionController session;
  final TasteEventTracker tracker;
  final ValueChanged<int>? onHighlightStep;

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
        setState(() {
          _loading = false;
          _detail = value;
          _draft = value.activeDraft;
          _error = null;
        });
      case Failure<TasteDetail>(:final failure):
        setState(() {
          _loading = false;
          _error = failure.kind == FailureKind.serviceUnavailable
              ? serviceUnavailableMessage
              : 'Chưa tải được gợi ý khẩu vị cho bài viết này.';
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
          _servingsError = 'Số người ăn phải là số nguyên từ 1 đến 100.';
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
              : 'AI tạm chưa trả lời được, bạn vẫn có thể làm theo hướng dẫn có căn cứ ở trên.';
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
    if (detail == null || draft == null) return;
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
      _feedbackStatus = res is Success<List<TasteReceipt>>
          ? 'Đã ghi nhận phản hồi “$label” cho lần nấu sau.'
          : 'Chưa gửi được phản hồi. Hệ thống sẽ thử lại khi có mạng.';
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
      _feedbackStatus = res is Success<List<TasteReceipt>>
          ? 'Đã ghi nhận đánh giá đề xuất “$label”.'
          : 'Chưa gửi được phản hồi. Hệ thống sẽ thử lại khi có mạng.';
    });
  }

  Future<void> _submitTastingRating() async {
    final detail = _detail;
    final level = _rateLevel;
    if (detail == null || level == null || _submittingRate) return;
    setState(() => _submittingRate = true);
    final res = await widget.tracker.sendImmediate(
      TasteEventDraft(
        eventId: TasteSessionController.nextRequestId('rate'),
        token: detail.token,
        action: TasteAction.rateLevel,
        observedAt: DateTime.now().toUtc(),
        axis: _rateAxis,
        perceivedLevel: level,
      ),
    );
    if (!mounted) return;
    setState(() {
      _submittingRate = false;
      _feedbackStatus = res is Success<List<TasteReceipt>>
          ? 'Đã ghi nhận cảm nhận ${_rateAxis.label}: ${tasteLevelLabel(level)}.'
          : 'Chưa gửi được mức vị đã nếm. Vui lòng thử lại.';
    });
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.session.isLoggedIn) {
      return const SizedBox.shrink();
    }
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
          const Row(
            children: <Widget>[
              Icon(Icons.tune_rounded, size: 18, color: AppTokens.brand),
              SizedBox(width: AppTokens.space8),
              Expanded(
                child: Text(
                  'Gợi ý theo khẩu vị của bạn',
                  style: TextStyle(
                    fontFamily: AppTokens.headingFont,
                    fontSize: 18,
                    fontWeight: FontWeight.w700,
                    color: AppTokens.ink,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: AppTokens.space8),
          if (_loading) const LinearProgressIndicator(),
          if (_error case final msg?)
            Container(
              margin: const EdgeInsets.only(bottom: AppTokens.space12),
              padding: const EdgeInsets.all(AppTokens.space12),
              decoration: BoxDecoration(
                color: AppTokens.errorBackground,
                borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              ),
              child: Row(
                children: <Widget>[
                  Expanded(
                    child: Text(
                      msg,
                      style: const TextStyle(color: AppTokens.error),
                    ),
                  ),
                  TextButton(
                    onPressed: _loadDetail,
                    child: const Text('Thử lại'),
                  ),
                ],
              ),
            ),
          if (_detail case final detail?) ...<Widget>[
            if (widget.hasRecipe && detail.hints.isEmpty)
              const Text(
                'Chưa xác định được nguyên liệu và bước nấu tương ứng để gợi ý điều chỉnh.',
                style: TextStyle(fontSize: 14, color: AppTokens.muted),
              ),
            for (final hint in detail.hints) ...<Widget>[
              InkWell(
                borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                onTap: () => widget.onHighlightStep?.call(hint.stepIndex),
                child: Container(
                  margin: const EdgeInsets.only(bottom: AppTokens.space12),
                  padding: const EdgeInsets.all(AppTokens.space12),
                  decoration: BoxDecoration(
                    color: AppTokens.canvasWarm,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                    border: Border.all(color: AppTokens.border),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        '${hint.axis.label} · Bước ${hint.stepIndex + 1}',
                        style: const TextStyle(
                          fontWeight: FontWeight.w700,
                          color: AppTokens.brand,
                        ),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        hint.description,
                        style: const TextStyle(
                          fontSize: 14,
                          color: AppTokens.ink,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              if (detail.canAdjust) ...<Widget>[
                SizedBox(
                  width: 240,
                  child: TextField(
                    controller: _servingsController,
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(
                      isDense: true,
                      labelText: 'Số người ăn (tùy chọn)',
                      hintText: 'Để trống để gợi ý định tính',
                      errorText: _servingsError,
                    ),
                  ),
                ),
                const SizedBox(height: AppTokens.space8),
                Align(
                  alignment: Alignment.centerLeft,
                  child: PrimaryButton(
                    label: _adjusting
                        ? 'Đang tạo gợi ý…'
                        : 'Gợi ý điều chỉnh bằng AI',
                    icon: Icons.auto_awesome_outlined,
                    onPressed: _adjusting ? null : () => _adjust(hint),
                  ),
                ),
              ],
            ],
            if (_draft case final draft?) ...<Widget>[
              const SizedBox(height: AppTokens.space12),
              Container(
                padding: const EdgeInsets.all(AppTokens.space12),
                decoration: BoxDecoration(
                  color: AppTokens.successBackground,
                  borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                  border: Border.all(
                    color: AppTokens.success.withValues(alpha: 0.35),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      'Bản chỉnh riêng · Bước ${draft.stepIndex + 1} (${draft.axis.label})',
                      style: const TextStyle(
                        fontWeight: FontWeight.w700,
                        color: AppTokens.success,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space8),
                    Text(
                      'Bước gốc: ${draft.originalStep}',
                      style: const TextStyle(
                        fontSize: 13.5,
                        color: AppTokens.muted,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space4),
                    Text(
                      'Đề xuất: ${draft.suggestion}',
                      style: const TextStyle(
                        fontSize: 14.5,
                        fontWeight: FontWeight.w600,
                        color: AppTokens.ink,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space12),
                    const Text(
                      'Phản hồi sau khi nấu thử:',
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
            const Text(
              'Đề xuất này có đúng khẩu vị của bạn không?',
              style: TextStyle(
                fontWeight: FontWeight.w600,
                color: AppTokens.ink,
              ),
            ),
            const SizedBox(height: AppTokens.space8),
            Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space4,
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
            const Text(
              'Chấm vị đã nếm (độc lập, không cần AI)',
              style: TextStyle(
                fontWeight: FontWeight.w700,
                color: AppTokens.ink,
              ),
            ),
            const SizedBox(height: AppTokens.space8),
            Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space4,
              children: <Widget>[
                for (final axis in TasteAxis.values)
                  ChoiceChip(
                    label: Text(axis.label),
                    selected: _rateAxis == axis,
                    onSelected: (_) => setState(() => _rateAxis = axis),
                  ),
              ],
            ),
            const SizedBox(height: AppTokens.space8),
            Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space4,
              children: <Widget>[
                for (int lvl = 0; lvl <= 4; lvl++)
                  ChoiceChip(
                    label: Text('$lvl'),
                    selected: _rateLevel == lvl,
                    onSelected: (_) => setState(() => _rateLevel = lvl),
                  ),
              ],
            ),
            const SizedBox(height: AppTokens.space8),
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
            const SizedBox(height: AppTokens.space8),
            Text(
              status,
              style: const TextStyle(
                fontSize: 13.5,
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
