import '../../repositories/content_repository.dart';

/// Five canonical taste axes shared by Flutter, GraphQL SDL, and backend.
enum TasteAxis {
  spicy('SPICY', 'Cay'),
  sweet('SWEET', 'Ngọt'),
  salty('SALTY', 'Mặn'),
  sour('SOUR', 'Chua'),
  rich('RICH', 'Béo');

  const TasteAxis(this.wire, this.label);
  final String wire;
  final String label;

  static TasteAxis? tryParse(Object? raw) {
    if (raw is! String) return null;
    for (final axis in values) {
      if (axis.wire == raw) return axis;
    }
    return null;
  }
}

String tasteLevelLabel(int level) => switch (level) {
  0 => '0 · Không',
  1 => '1 · Rất nhẹ',
  2 => '2 · Vừa',
  3 => '3 · Đậm',
  4 => '4 · Rất đậm',
  _ => '$level',
};

String tasteWeightLabel(int weight) => switch (weight) {
  1 => 'Bình thường',
  2 => 'Khá quan trọng',
  3 => 'Quan trọng',
  _ => 'Bình thường',
};

enum TasteSurface {
  feed('FEED'),
  search('SEARCH'),
  nearby('NEARBY');

  const TasteSurface(this.wire);
  final String wire;
}

enum TasteStrategy {
  personalized('PERSONALIZED'),
  trending('TRENDING'),
  empty('EMPTY');

  const TasteStrategy(this.wire);
  final String wire;

  static TasteStrategy parse(Object? raw) => values.firstWhere(
    (item) => item.wire == raw,
    orElse: () => TasteStrategy.empty,
  );
}

enum TasteEvidence {
  insufficient('INSUFFICIENT'),
  limited('LIMITED'),
  supported('SUPPORTED');

  const TasteEvidence(this.wire);
  final String wire;

  static TasteEvidence parse(Object? raw) => values.firstWhere(
    (item) => item.wire == raw,
    orElse: () => TasteEvidence.insufficient,
  );
}

enum TasteReason {
  sessionMatch('SESSION_MATCH', 'Hợp nhu cầu hôm nay'),
  profileMatch('PROFILE_MATCH', 'Gần khẩu vị của bạn'),
  newDish('NEW_DISH', 'Món mới nên thử'),
  trending('TRENDING', 'Đang được yêu thích'),
  nearby('NEARBY', 'Quán trong bán kính chọn'),
  limitedEvidence('LIMITED_EVIDENCE', 'Dữ liệu vị còn hạn chế');

  const TasteReason(this.wire, this.label);
  final String wire;
  final String label;

  static TasteReason? tryParse(Object? raw) {
    if (raw is! String) return null;
    for (final item in values) {
      if (item.wire == raw) return item;
    }
    return null;
  }
}

enum TasteAction {
  impression('IMPRESSION'),
  notInterested('NOT_INTERESTED'),
  undoHide('UNDO_HIDE'),
  match('MATCH'),
  mismatch('MISMATCH'),
  justRight('JUST_RIGHT'),
  tooHigh('TOO_HIGH'),
  tooLow('TOO_LOW'),
  rateLevel('RATE_LEVEL');

  const TasteAction(this.wire);
  final String wire;
}

final class TastePreference {
  const TastePreference({
    required this.axis,
    required this.target,
    required this.weight,
  });

  final TasteAxis axis;
  final int target;
  final int weight;

  Map<String, Object?> toJson() => <String, Object?>{
    'axis': axis.wire,
    'target': target,
    'weight': weight,
  };

  @override
  bool operator ==(Object other) =>
      other is TastePreference &&
      other.axis == axis &&
      other.target == target &&
      other.weight == weight;

  @override
  int get hashCode => Object.hash(axis, target, weight);
}

final class TasteProfile {
  const TasteProfile({required this.revision, required this.preferences});

  final int revision;
  final List<TastePreference> preferences;

  static const TasteProfile empty = TasteProfile(
    revision: 0,
    preferences: <TastePreference>[],
  );

  TastePreference? forAxis(TasteAxis axis) {
    for (final pref in preferences) {
      if (pref.axis == axis) return pref;
    }
    return null;
  }
}

final class TasteOverride {
  const TasteOverride({
    required this.axis,
    required this.target,
    required this.weight,
    this.minimum,
    this.maximum,
  });

  final TasteAxis axis;
  final int target;
  final int weight;
  final int? minimum;
  final int? maximum;

  bool get isHardConstrained => minimum != null || maximum != null;

  Map<String, Object?> toJson() => <String, Object?>{
    'axis': axis.wire,
    'target': target,
    'weight': weight,
    if (minimum != null) 'minimum': minimum,
    if (maximum != null) 'maximum': maximum,
  };

  TastePreference toPreference() =>
      TastePreference(axis: axis, target: target, weight: weight);

  @override
  bool operator ==(Object other) =>
      other is TasteOverride &&
      other.axis == axis &&
      other.target == target &&
      other.weight == weight &&
      other.minimum == minimum &&
      other.maximum == maximum;

  @override
  int get hashCode => Object.hash(axis, target, weight, minimum, maximum);
}

final class TastePlaceHit {
  const TastePlaceHit({
    required this.id,
    required this.name,
    required this.distanceMeters,
    this.latitude,
    this.longitude,
  });

  final String id;
  final String name;
  final int distanceMeters;
  final double? latitude;
  final double? longitude;
}

final class TasteHit {
  const TasteHit({
    required this.token,
    required this.post,
    required this.evidence,
    required this.reasons,
    required this.matchedAxes,
    required this.missingAxes,
    required this.calibratedAxes,
    this.place,
    this.matchScore,
  });

  final String token;
  final PostData post;
  final TastePlaceHit? place;
  final TasteEvidence evidence;
  final double? matchScore;
  final List<TasteReason> reasons;
  final List<TasteAxis> matchedAxes;
  final List<TasteAxis> missingAxes;
  final List<TasteAxis> calibratedAxes;

  String shortReasonText() {
    if (matchScore == null ||
        matchedAxes.isEmpty ||
        evidence == TasteEvidence.insufficient) {
      return reasons.contains(TasteReason.trending)
          ? 'Món đang được nhiều người quan tâm'
          : 'Chưa có đủ nhận xét về vị món này';
    }
    if (missingAxes.isNotEmpty) {
      return 'Chưa rõ độ ${missingAxes.map((a) => a.label.toLowerCase()).join(" và ")} của món này';
    }
    if (evidence != TasteEvidence.supported) {
      return 'Chưa đủ thông tin để biết món này hợp vị đến đâu';
    }
    if (matchScore! < 75) return 'Món này hơi khác khẩu vị bạn chọn';
    if (reasons.contains(TasteReason.sessionMatch)) {
      return 'Hương vị gần với lựa chọn của bạn cho bữa này';
    }
    if (reasons.contains(TasteReason.newDish)) {
      return 'Thử một món mới có vị gần với gu của bạn';
    }
    if (matchedAxes.length <= 2) {
      final axes = matchedAxes.map((a) => a.label.toLowerCase()).join(' và ');
      return 'Món này hợp gu bạn về độ $axes';
    }
    return 'Hương vị gần với khẩu vị bạn đã lưu';
  }
}

final class TastePage {
  const TastePage({
    required this.requestId,
    required this.strategy,
    required this.policyVersion,
    required this.usedDefaultLocation,
    required this.hits,
    required this.hasNextPage,
    this.endCursor,
  });

  final String requestId;
  final TasteStrategy strategy;
  final String policyVersion;
  final bool usedDefaultLocation;
  final List<TasteHit> hits;
  final String? endCursor;
  final bool hasNextPage;
}

final class TasteHint {
  const TasteHint({
    required this.axis,
    required this.ingredientIndex,
    required this.stepIndex,
    required this.description,
  });

  final TasteAxis axis;
  final int ingredientIndex;
  final int stepIndex;
  final String description;
}

final class TasteAdjustment {
  const TasteAdjustment({
    required this.draftId,
    required this.recipeVersion,
    required this.axis,
    required this.stepIndex,
    required this.originalStep,
    required this.suggestion,
  });

  final String draftId;
  final String recipeVersion;
  final TasteAxis axis;
  final int stepIndex;
  final String originalStep;
  final String suggestion;
}

final class TasteDetail {
  const TasteDetail({
    required this.token,
    required this.hints,
    required this.canAdjust,
    this.recipeVersion,
    this.activeDraft,
  });

  final String token;
  final String? recipeVersion;
  final List<TasteHint> hints;
  final bool canAdjust;
  final TasteAdjustment? activeDraft;
}

final class TasteEventDraft {
  const TasteEventDraft({
    required this.eventId,
    required this.token,
    required this.action,
    required this.observedAt,
    this.draftId,
    this.axis,
    this.perceivedLevel,
  });

  final String eventId;
  final String token;
  final TasteAction action;
  final DateTime observedAt;
  final String? draftId;
  final TasteAxis? axis;
  final int? perceivedLevel;

  Map<String, Object?> toJson() => <String, Object?>{
    'eventId': eventId,
    'token': token,
    'action': action.wire,
    'observedAt': observedAt.toUtc().toIso8601String(),
    if (draftId != null) 'draftId': draftId,
    if (axis != null) 'axis': axis!.wire,
    if (perceivedLevel != null) 'perceivedLevel': perceivedLevel,
  };
}

final class TasteReceipt {
  const TasteReceipt({required this.eventId, required this.accepted});

  final String eventId;
  final bool accepted;
}

/// Verified manual area presets when Android GPS is unavailable or declined.
final class TasteAreaPreset {
  const TasteAreaPreset({
    required this.id,
    required this.label,
    required this.latitude,
    required this.longitude,
  });

  final String id;
  final String label;
  final double latitude;
  final double longitude;

  static const List<TasteAreaPreset> defaults = <TasteAreaPreset>[
    TasteAreaPreset(
      id: 'hn-hoankiem',
      label: 'Hoàn Kiếm, Hà Nội',
      latitude: 21.0285,
      longitude: 105.8542,
    ),
    TasteAreaPreset(
      id: 'hn-caugiay',
      label: 'Cầu Giấy, Hà Nội',
      latitude: 21.0362,
      longitude: 105.7906,
    ),
    TasteAreaPreset(
      id: 'hcm-q1',
      label: 'Quận 1, TP.HCM',
      latitude: 10.7769,
      longitude: 106.7009,
    ),
    TasteAreaPreset(
      id: 'hcm-q3',
      label: 'Quận 3, TP.HCM',
      latitude: 10.7843,
      longitude: 106.6844,
    ),
  ];
}
