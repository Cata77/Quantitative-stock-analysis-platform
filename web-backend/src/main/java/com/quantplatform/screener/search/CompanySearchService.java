package com.quantplatform.screener.search;

import java.time.Clock;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** Company search on PostgreSQL; the former Elasticsearch index and rebuild job were removed (P2s). */
@Service
public class CompanySearchService {
    static final int MAX_WINDOW = 10000;
    private final CompanySearchRepository repository;
    private final Clock clock;

    public CompanySearchService(CompanySearchRepository repository, Clock clock) {
        this.repository = repository;
        this.clock = clock;
    }

    @Transactional(readOnly = true)
    public CompanySearchPage search(String rawQuery, int page, int size) {
        if (page < 0 || size < 1 || size > 100 || (long) page * size + size > MAX_WINDOW)
            throw new IllegalArgumentException("Search pagination exceeds the 10000 result window");
        var query = rawQuery.trim();
        var tokens = tokens(query);
        if (tokens.isEmpty()) return CompanySearchPage.empty(query, page, size);
        var result = repository.search(tokens, page, size, clock.instant());
        long total = result.total();
        return new CompanySearchPage(query, page, size, total, (int) Math.ceil((double) total / size), result.content());
    }

    static List<String> tokens(String query) {
        return Arrays.stream(query.toLowerCase(Locale.ROOT).split("\\s+")).filter(t -> !t.isEmpty()).distinct().toList();
    }
}
