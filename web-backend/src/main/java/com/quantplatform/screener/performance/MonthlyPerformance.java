package com.quantplatform.screener.performance;

import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

/**
 * Forward returns of the month-end publications, as computed by research.monthly_performance()
 * (migration V034). Returns are fractions (0.0123 = 1.23%), gross of costs, from adjusted closes.
 * Group fields are null when fewer than 10 ranked instruments have prices at entry and exit.
 */
public record MonthlyPerformance(List<Month> months, Summary summary) {
    /** status: COMPLETE, PARTIAL (exit session not collected yet) or NOT_STARTED. */
    public record Month(UUID runId, LocalDate scoreDate, String modelVersion, Instant knowledgeCutoff,
            LocalDate entrySession, LocalDate exitSession, LocalDate evaluatedExit, String status,
            LocalDate vintage, Integer ranked, Integer withoutPrices, Integer instruments, Integer groupSize,
            Double allReturn, Double topReturn, Double bottomReturn, Double rankIc,
            Double cumulativeAll, Double cumulativeTop, Double cumulativeBottom) {
    }

    /** Cumulative returns compound the complete months only; null when there is none. */
    public record Summary(int completeMonths, int monthsTopBeatAll, Double cumulativeAll,
            Double cumulativeTop, Double cumulativeBottom) {
    }
}
