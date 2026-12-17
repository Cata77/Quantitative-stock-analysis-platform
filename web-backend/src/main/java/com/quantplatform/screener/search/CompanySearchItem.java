package com.quantplatform.screener.search;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

/**
 * One search result; {@code relevance} is the PostgreSQL match score (higher is better).
 * {@code score} is null when the latest complete publication does not contain the instrument.
 */
public record CompanySearchItem(String instrumentId, String symbol, String name, String exchange,
        String country, String sector, String industry, String description, String updatedAt,
        Score score, int schemaVersion, double relevance) {

    /** The instrument in the latest complete publication; a missing score or rank is null, never zero. */
    public record Score(UUID runId, LocalDate asOfDate, UUID modelVersionId, String symbolAtScore,
            boolean eligible, Integer rank, BigDecimal percentile, BigDecimal compositeScore,
            BigDecimal valueScore, BigDecimal qualityScore, BigDecimal momentumScore,
            String profile, String peerGroup, List<String> warnings) {}
}
