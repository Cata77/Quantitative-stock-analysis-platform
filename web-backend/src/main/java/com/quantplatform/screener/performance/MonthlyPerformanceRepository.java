package com.quantplatform.screener.performance;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

import com.quantplatform.screener.performance.MonthlyPerformance.Month;

/** The calculation is the database function shared with the Python report; nothing is recomputed here. */
@Repository
public class MonthlyPerformanceRepository {
    private final JdbcClient jdbc;

    public MonthlyPerformanceRepository(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    public List<Month> months() {
        return jdbc.sql("""
            SELECT score_run_id, score_date, model_version, knowledge_cutoff, entry_session,
                   exit_session, evaluated_exit, status, vintage, ranked, without_prices, instruments,
                   group_size, all_return, top_return, bottom_return, rank_ic, cumulative_all,
                   cumulative_top, cumulative_bottom
            FROM research.monthly_performance() ORDER BY score_date
            """).query((rs, n) -> new Month(rs.getObject(1, UUID.class), date(rs, 2), rs.getString(3),
                    instant(rs, 4), date(rs, 5), date(rs, 6), date(rs, 7), rs.getString(8), date(rs, 9),
                    (Integer) rs.getObject(10), (Integer) rs.getObject(11), (Integer) rs.getObject(12),
                    (Integer) rs.getObject(13), number(rs, 14), number(rs, 15), number(rs, 16),
                    number(rs, 17), number(rs, 18), number(rs, 19), number(rs, 20)))
            .list();
    }

    private static LocalDate date(ResultSet rs, int column) throws SQLException {
        return rs.getObject(column, LocalDate.class);
    }

    private static Instant instant(ResultSet rs, int column) throws SQLException {
        var value = rs.getObject(column, OffsetDateTime.class);
        return value == null ? null : value.toInstant();
    }

    private static Double number(ResultSet rs, int column) throws SQLException {
        double value = rs.getDouble(column);
        return rs.wasNull() ? null : value;
    }
}
