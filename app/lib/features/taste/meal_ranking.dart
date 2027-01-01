import 'taste_models.dart';
import 'taste_session_controller.dart';

/// Project the existing server score onto all requested axes. Unknown
/// levels range from 0 to 4. This is a sensitivity analysis, never a new
/// probability, never an imputed rating and never a substitute for hard filters.
({double low, double high})? mealRange(
  TasteHit hit,
  TasteSessionController session,
) {
  final score = hit.matchScore;
  if (score == null ||
      !score.isFinite ||
      score < 0 ||
      score > 100 ||
      hit.matchedAxes.isEmpty) {
    return null;
  }
  final prefs = {
    for (final p in session.savedProfile.preferences) p.axis: p,
    for (final p in session.intent) p.axis: p.toPreference(),
  };
  final known = hit.matchedAxes.toSet();
  final missing = hit.missingAxes.toSet();
  if (known.intersection(missing).isNotEmpty ||
      known.length != hit.matchedAxes.length ||
      missing.length != hit.missingAxes.length) {
    return null;
  }
  if (session.intent.any(
    (o) => o.isHardConstrained && !known.contains(o.axis),
  )) {
    return null;
  }
  if (missing.isEmpty) return (low: score, high: score);
  if (!prefs.keys.toSet().containsAll({...known, ...missing}) ||
      prefs.length != known.length + missing.length) {
    return null;
  }
  var weight = 0, unknownWeight = 0, worstError = 0;
  for (final item in prefs.values) {
    if (item.weight < 1 ||
        item.weight > 3 ||
        item.target < 0 ||
        item.target > 4) {
      return null;
    }
    weight += item.weight;
    if (missing.contains(item.axis)) {
      unknownWeight += item.weight;
      final t = item.target;
      worstError += item.weight * (t > 2 ? t : 4 - t);
    }
  }
  final high =
      (score * (weight - unknownWeight) + 100 * unknownWeight) / weight;
  return (low: high - 25 * worstError / weight, high: high);
}

/// Preserve server ordering on ties. A partial 100 should not automatically
/// hide a well-evidenced 90. Restrict the pool to already authorized results.
List<TasteHit> mealOptions(
  List<TasteHit> hits,
  TasteStrategy strategy,
  TasteSessionController session,
) {
  if (strategy != TasteStrategy.personalized) return const [];
  final ranked = <({TasteHit hit, double floor})>[];
  final tokens = <String>{};
  for (final h in hits) {
    if (h.evidence == TasteEvidence.insufficient ||
        h.post.dishName.trim().isEmpty ||
        session.isHidden(h.post.id) ||
        h.token.isEmpty ||
        !tokens.add(h.token)) {
      continue;
    }
    final range = mealRange(h, session);
    if (range == null) continue;
    final i = ranked.indexWhere(
      (other) =>
          range.low > other.floor ||
          (range.low == other.floor &&
              h.evidence == TasteEvidence.supported &&
              other.hit.evidence != TasteEvidence.supported),
    );
    ranked.insert(i < 0 ? ranked.length : i, (hit: h, floor: range.low));
  }
  final names = <String>{};
  return [
    for (final row in ranked)
      if (names.add(
        row.hit.post.dishName.trim().toLowerCase().replaceAll(
          RegExp(r'\s+'),
          ' ',
        ),
      ))
        row.hit,
  ];
}
