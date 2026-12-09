package com.quantplatform.screener.api;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.quantplatform.screener.performance.MonthlyPerformance;
import com.quantplatform.screener.performance.MonthlyPerformanceService;

/** Forward returns of the month-end publications (ROADMAP M); an observation, not a validation. */
@RestController
@RequestMapping("/screener/performance")
public class PerformanceController {
    private final MonthlyPerformanceService service;

    public PerformanceController(MonthlyPerformanceService service) {
        this.service = service;
    }

    @GetMapping("/monthly")
    public MonthlyPerformance monthly() {
        return service.monthly();
    }
}
