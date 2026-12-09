package com.quantplatform.screener.performance;

import java.util.List;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.quantplatform.screener.performance.MonthlyPerformance.Month;
import com.quantplatform.screener.performance.MonthlyPerformance.Summary;

@Service
public class MonthlyPerformanceService {
    static final String COMPLETE = "COMPLETE";
    private final MonthlyPerformanceRepository repository;

    public MonthlyPerformanceService(MonthlyPerformanceRepository repository) {
        this.repository = repository;
    }

    @Transactional(readOnly = true)
    public MonthlyPerformance monthly() {
        var months = repository.months();
        return new MonthlyPerformance(months, summary(months));
    }

    static Summary summary(List<Month> months) {
        var complete = months.stream()
                .filter(m -> COMPLETE.equals(m.status()) && m.topReturn() != null).toList();
        var last = complete.isEmpty() ? null : complete.getLast();
        int beat = (int) complete.stream().filter(m -> m.topReturn() > m.allReturn()).count();
        return new Summary(complete.size(), beat, last == null ? null : last.cumulativeAll(),
                last == null ? null : last.cumulativeTop(), last == null ? null : last.cumulativeBottom());
    }
}
