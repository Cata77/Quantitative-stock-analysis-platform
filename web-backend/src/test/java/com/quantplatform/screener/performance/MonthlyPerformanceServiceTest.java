package com.quantplatform.screener.performance;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import com.quantplatform.screener.api.ApiExceptionHandler;
import com.quantplatform.screener.api.PerformanceController;
import com.quantplatform.screener.performance.MonthlyPerformance.Month;

class MonthlyPerformanceServiceTest {
    static Month month(String date, String status, Double top, Double all, Double cumulativeTop) {
        return new Month(UUID.randomUUID(), LocalDate.parse(date), "1.7.0", null, null, null, null, status,
                null, 10, 0, 10, 2, all, top, 0.0, 0.1, all, cumulativeTop, 0.0);
    }

    @Test void summaryUsesCompleteMonthsAndTheLastCumulativeFigures() {
        var summary = MonthlyPerformanceService.summary(List.of(
                month("2026-09-30", "COMPLETE", 0.10, 0.05, 0.10),
                month("2026-10-30", "COMPLETE", -0.10, -0.05, -0.01),
                month("2026-11-30", "PARTIAL", 0.50, 0.0, null)));
        assertThat(summary.completeMonths()).isEqualTo(2);
        assertThat(summary.monthsTopBeatAll()).isEqualTo(1);
        assertThat(summary.cumulativeTop()).isEqualTo(-0.01);
    }

    @Test void summaryWithoutCompleteMonthsHasNoCumulativeFigures() {
        var summary = MonthlyPerformanceService.summary(List.of(month("2026-11-30", "PARTIAL", null, null, null)));
        assertThat(summary.completeMonths()).isZero();
        assertThat(summary.cumulativeTop()).isNull();
    }

    @Test void endpointReturnsMonthsAndSummaryAnd503OnDatabaseFailure() throws Exception {
        var repository = mock(MonthlyPerformanceRepository.class);
        when(repository.months()).thenReturn(List.of(month("2026-10-30", "COMPLETE", -0.02, -0.013, -0.02)));
        var mvc = MockMvcBuilders.standaloneSetup(new PerformanceController(new MonthlyPerformanceService(repository)))
                .setControllerAdvice(new ApiExceptionHandler()).build();
        mvc.perform(get("/screener/performance/monthly")).andExpect(status().isOk())
                .andExpect(jsonPath("$.months[0].status").value("COMPLETE"))
                .andExpect(jsonPath("$.summary.completeMonths").value(1));
        when(repository.months()).thenThrow(new org.springframework.dao.DataAccessResourceFailureException("host"));
        mvc.perform(get("/screener/performance/monthly")).andExpect(status().isServiceUnavailable());
    }
}
