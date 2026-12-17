package com.quantplatform.screener.ranking;

import java.time.LocalDate;
import java.util.List;

/** {@code run} is null and {@code freshness} UNAVAILABLE when no complete publication matches. */
public record RankingPage(LocalDate requestedAsOf, RankingRun run, String freshness,
        Long ageDays, int maximumAgeDays,
        String wording, int page, int size, long totalElements, int totalPages,
        List<RankingRow> content) {}
