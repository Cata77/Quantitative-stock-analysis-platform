package com.quantplatform.screener.ranking;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * One instrument of a published run. A missing score, rank or contribution is null, never zero;
 * excluded instruments carry their exclusions instead. Nested factor and exclusion fields keep the
 * snake_case names of their source columns, as the endpoint always returned them.
 */
public record RankingRow(UUID instrumentId, UUID issuerId, String symbol,
        String maximumInputAvailabilityTimestamp, Integer rank, BigDecimal percentile,
        BigDecimal compositeScore, BigDecimal valueScore, BigDecimal qualityScore,
        BigDecimal momentumScore, BigDecimal valueContribution, BigDecimal qualityContribution,
        BigDecimal momentumContribution, boolean eligible, String scoreStatus,
        ScoreCoverage scoreCoverage, Map<String, BigDecimal> effectiveWeights, String profile,
        String sector, String peerGroup, Boolean inSp500, Boolean inNasdaq100,
        int availableMetricCount, int missingMetricCount, List<String> warnings,
        List<Factor> factors, List<Exclusion> exclusions) {

    /** Normalized metric coverage from the model output (models 1.3.0 and later; null before). */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record ScoreCoverage(
            @JsonProperty("normalized_metrics") Integer normalizedMetrics,
            @JsonProperty("expected_metrics") Integer expectedMetrics,
            @JsonProperty("available_families") Integer availableFamilies) {}

    /** One metric of the instrument: raw value, cohort normalization and weighted contribution. */
    public record Factor(String metric, String family,
            @JsonProperty("raw_value") BigDecimal rawValue,
            @JsonProperty("transformed_value") BigDecimal transformedValue,
            @JsonProperty("winsorized_value") BigDecimal winsorizedValue,
            String cohort,
            @JsonProperty("cohort_count") int cohortCount,
            @JsonProperty("lower_bound") BigDecimal lowerBound,
            @JsonProperty("upper_bound") BigDecimal upperBound,
            @JsonProperty("cohort_mean") BigDecimal cohortMean,
            @JsonProperty("cohort_deviation") BigDecimal cohortDeviation,
            @JsonProperty("z_score") BigDecimal zScore,
            @JsonProperty("clipped_score") BigDecimal clippedScore,
            BigDecimal weight, BigDecimal contribution, String reason) {}

    /** One documented reason an instrument or metric was excluded; no metric is an empty string. */
    public record Exclusion(String stage,
            @JsonProperty("reason_code") String reasonCode,
            @JsonProperty("affected_metric") String affectedMetric,
            String detail) {}
}
