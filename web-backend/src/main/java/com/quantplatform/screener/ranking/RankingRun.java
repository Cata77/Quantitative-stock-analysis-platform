package com.quantplatform.screener.ranking;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.Map;
import java.util.UUID;

/**
 * The complete publication a ranking page reads. Timestamps keep the ISO-8601 text PostgreSQL
 * renders (with the session offset), as the endpoint returned before typed DTOs; numbers keep
 * their stored precision. {@code classificationVersionId} comes from the run request, not a column.
 */
public record RankingRun(UUID id, LocalDate asOfDate, String marketCutoff, String knowledgeCutoff,
        String effectiveFrom, String publishedAt, String candidate, UUID supersedes,
        UUID modelVersionId, String modelVersion, String modelStatus, String manifestSha256,
        String timingPolicy, String publicationType, String inputVersion, String preprocessingVersion,
        String classificationVersionId, UUID sp500SnapshotId, UUID nasdaq100SnapshotId,
        String sp500Mode, String nasdaq100Mode, String sp500Bias, String nasdaq100Bias,
        int expectedCount, int scoredCount, int excludedCount, boolean complete, BigDecimal coverage,
        Map<String, ProfileCounts> profileCoverage) {

    /** Instruments of one scoring profile in the run: expected = scored + excluded. */
    public record ProfileCounts(long expected, long scored, long excluded) {}
}
