package com.quantplatform.migrations;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.UUID;

import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
class DatabaseMigrationIntegrationTest {

    private static final DockerImageName TIMESCALE_IMAGE = DockerImageName
            .parse("timescale/timescaledb:2.29.1-pg18")
            .asCompatibleSubstituteFor("postgres");

    @Container
    private static final PostgreSQLContainer<?> TIMESCALE = new PostgreSQLContainer<>(TIMESCALE_IMAGE)
            .withDatabaseName("postgres")
            .withUsername("postgres")
            .withPassword("postgres");

    @Test
    void freshMigrationIsValidIdempotentAndCreatesHypertables() throws SQLException {
        var database = createDatabase();
        var flyway = flyway(database, null);

        var firstRun = flyway.migrate();

        assertThat(firstRun.migrationsExecuted).isEqualTo(46);
        assertThat(flyway.validateWithResult().validationSuccessful).isTrue();
        assertThat(flyway.migrate().migrationsExecuted).isZero();
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM pg_indexes WHERE schemaname='operations'
                    AND indexname IN ('idx_outbox_pending_fifo','idx_outbox_pending_attempts')
                    """)).isEqualTo(2);
        }

        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertThat(queryInt(connection, """
                    SELECT COUNT(*) FROM timescaledb_information.hypertables
                    WHERE hypertable_schema='market_data' AND hypertable_name='daily_bar_observations'
                    """)).isEqualTo(1);
            assertThat(queryInt(connection, """
                    SELECT COUNT(*) FROM timescaledb_information.jobs
                    WHERE hypertable_schema='market_data' AND proc_name IN ('policy_retention','policy_compression')
                    """)).isZero();
        }

        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertThat(queryInt(connection, """
                    SELECT COUNT(*)
                    FROM information_schema.schemata
                    WHERE schema_name IN (
                        'identity', 'portfolio', 'reference', 'operations',
                        'market_data', 'fundamentals', 'research'
                    )
                    """)).isEqualTo(5);
            assertThat(queryInt(connection, """
                    SELECT COUNT(*)
                    FROM timescaledb_information.hypertables
                    WHERE hypertable_schema = 'public'
                      AND hypertable_name IN (
                          'tick_data', 'market_bars', 'fundamental_snapshots', 'factor_scores'
                      )
                    """)).isEqualTo(3);
            assertCleanupObjectsAbsent(connection);
            assertThat(queryInt(connection, """
                    SELECT COUNT(*)
                    FROM information_schema.tables
                    WHERE table_schema = 'reference'
                      AND table_name IN (
                          'exchanges', 'issuers', 'instruments', 'instrument_identifiers',
                          'instrument_symbols', 'classification_versions',
                          'issuer_classifications', 'trading_sessions', 'universes',
                          'universe_snapshots', 'universe_memberships'
                      )
                    """)).isEqualTo(11);
            assertThat(queryInt(connection, """
                    SELECT COUNT(*)
                    FROM reference.universes
                    WHERE code IN ('SP500', 'NASDAQ100')
                    """)).isEqualTo(2);
            assertThat(queryInt(connection, """
                    SELECT COUNT(*) FROM information_schema.tables
                    WHERE table_schema = 'operations' AND table_name IN (
                        'data_providers', 'datasets', 'job_definitions', 'ingestion_runs',
                        'ingestion_run_snapshots', 'ingestion_run_items', 'ingestion_attempts',
                        'ingestion_checkpoints', 'data_quality_issues', 'data_coverage', 'data_watermarks',
                        'source_artifacts', 'outbox_events', 'ingestion_item_events', 'ingestion_item_artifacts', 'kafka_inbox'
                    )
                    """)).isEqualTo(16);
            // V030: sec-us-gaap-v3 = v2 plus five bank Value fallbacks; v2 itself is unchanged.
            assertThat(queryInt(connection, """
                    SELECT (SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v3')
                         - (SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v2')
                    """)).isEqualTo(5);
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM fundamentals.source_metric_mappings
                    WHERE (mapping_version,source_concept,priority) IN (
                        ('sec-us-gaap-v3','IntangibleAssetsNetExcludingGoodwill',1),
                        ('sec-us-gaap-v3','FiniteLivedIntangibleAssetsNet',2),
                        ('sec-us-gaap-v3','ProceedsFromIssuanceOfCommonStock',1),
                        ('sec-us-gaap-v3','ProceedsFromStockIssuance',2),
                        ('sec-us-gaap-v2','FiniteLivedIntangibleAssetsNet',1),
                        ('sec-us-gaap-v2','ProceedsFromStockIssuance',1))
                    """)).isEqualTo(6);
            // V040: sec-us-gaap-v4 = v3 plus three pre-2018 fallbacks; research collections accept v4.
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM fundamentals.source_metric_mappings v4
                    WHERE v4.mapping_version='sec-us-gaap-v4' AND NOT EXISTS (
                        SELECT 1 FROM fundamentals.source_metric_mappings v3
                        WHERE v3.mapping_version='sec-us-gaap-v3' AND v3.taxonomy=v4.taxonomy
                          AND v3.source_concept=v4.source_concept AND v3.priority=v4.priority)
                      AND v4.source_concept IN ('CostOfGoodsSold',
                        'NetCashProvidedByUsedInOperatingActivitiesContinuingOperations',
                        'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments')
                    """)).isEqualTo(3);
            assertThat(queryInt(connection, """
                    SELECT (SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v4')
                         - (SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v3')
                    """)).isEqualTo(3);
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM pg_constraint WHERE conname='ck_research_sec_collection_mapping'
                      AND pg_get_constraintdef(oid) LIKE '%sec-us-gaap-v4%'
                    """)).isEqualTo(1);
            // V041: sec-us-gaap-v5 = v4 plus the renamed interest concept and ten evidence concepts.
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM fundamentals.source_metric_mappings v4
                    JOIN fundamentals.source_metric_mappings v5 USING (taxonomy,source_concept,metric_code,priority)
                    WHERE v4.mapping_version='sec-us-gaap-v4' AND v5.mapping_version='sec-us-gaap-v5'
                    """)).isEqualTo(queryInt(connection,
                    "SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v4'"));
            assertThat(queryInt(connection, """
                    SELECT (SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v5')
                         - (SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v4')
                    """)).isEqualTo(11);
            assertThat(queryInt(connection, """
                    SELECT priority FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v5'
                      AND source_concept='InterestExpenseNonoperating' AND metric_code='INTEREST_EXPENSE'
                    """)).isEqualTo(2);
            // V042: sec-us-gaap-v6 = v5 plus three long-term debt concepts with metrics of their own.
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM fundamentals.source_metric_mappings v5
                    JOIN fundamentals.source_metric_mappings v6 USING (taxonomy,source_concept,metric_code,priority)
                    WHERE v5.mapping_version='sec-us-gaap-v5' AND v6.mapping_version='sec-us-gaap-v6'
                    """)).isEqualTo(queryInt(connection,
                    "SELECT count(*) FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v5'"));
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM fundamentals.source_metric_mappings v6
                    WHERE v6.mapping_version='sec-us-gaap-v6' AND NOT EXISTS (
                        SELECT 1 FROM fundamentals.source_metric_mappings v5 WHERE v5.mapping_version='sec-us-gaap-v5'
                          AND (v5.source_concept=v6.source_concept OR v5.metric_code=v6.metric_code))
                    """)).isEqualTo(3);
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM pg_constraint WHERE conname='ck_research_sec_collection_mapping'
                      AND pg_get_constraintdef(oid) LIKE '%sec-us-gaap-v6%'
                    """)).isEqualTo(1);
        }
    }

    @Test
    void upgradesFromThePreviousMigrationVersion() throws SQLException {
        var database = createDatabase();

        assertThat(flyway(database, "014").migrate().migrationsExecuted).isEqualTo(14);
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres");
                var statement = connection.createStatement()) {
            statement.execute("INSERT INTO reference.issuers (legal_name, cik) VALUES ('Upgrade fixture', '0000000001')");
        }

        var upgraded = flyway(database, null);
        assertThat(upgraded.migrate().migrationsExecuted).isEqualTo(32);
        assertThat(upgraded.validateWithResult().validationSuccessful).isTrue();
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertThat(queryInt(connection, "SELECT count(*) FROM research.model_versions WHERE semantic_version IN ('1.0.0','1.1.0') AND approval_state='FROZEN_RESEARCH_HYPOTHESIS'"))
                    .isEqualTo(2);
            assertThat(queryInt(connection, "SELECT COUNT(*) FROM reference.issuers WHERE cik = '0000000001'"))
                    .isEqualTo(1);
        }
    }

    @Test
    void cleanupUpgradesV018WithoutChangingRetainedData() throws SQLException {
        var database = createDatabase();
        flyway(database, "018").migrate();
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres");
                var statement = connection.createStatement()) {
            statement.execute("INSERT INTO public.users(username,password_hash) VALUES('cleanup-preserved','hash')");
            statement.execute("""
                    INSERT INTO public.market_bars(time,symbol,provider,open_price,high_price,
                        low_price,close_price,volume,trade_count)
                    VALUES('2026-01-02T15:00Z','KEEP','fixture',100,101,99,100,10,1)
                    """);
        }
        var upgraded = flyway(database, null);
        assertThat(upgraded.migrate().migrationsExecuted).isEqualTo(28);
        assertThat(upgraded.validateWithResult().validationSuccessful).isTrue();
        assertThat(upgraded.migrate().migrationsExecuted).isZero();
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertCleanupObjectsAbsent(connection);
            assertThat(queryInt(connection, "SELECT count(*) FROM public.users WHERE username='cleanup-preserved'"))
                    .isEqualTo(1);
            assertThat(queryInt(connection, "SELECT count(*) FROM public.market_bars WHERE symbol='KEEP' AND close_price=100"))
                    .isEqualTo(1);
            assertThat(queryInt(connection, "SELECT count(*) FROM research.model_versions"))
                    .isEqualTo(8);
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"tick_data", "month_end_score_jobs", "identity", "portfolio", "dependent_view"})
    void cleanupRefusesDataOrUnexpectedDependenciesAndRollsBack(String obstruction) throws SQLException {
        var database = createDatabase();
        flyway(database, "018").migrate();
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres");
                var statement = connection.createStatement()) {
            switch (obstruction) {
                case "tick_data" -> statement.execute("""
                        INSERT INTO public.tick_data(time,symbol,bid,ask)
                        VALUES('2026-01-02T15:00Z','KEEP',100,101)
                        """);
                case "month_end_score_jobs" -> {
                    statement.execute("""
                            INSERT INTO reference.universe_snapshots(universe_id,effective_date,observed_at,
                                source,source_checksum,import_mode,completeness_status,
                                expected_member_count,imported_member_count)
                            SELECT universe_id,'2026-01-01','2026-01-01T00:00Z','cleanup-fixture',repeat('a',64),
                                'CURRENT_SNAPSHOT_FORWARD','COMPLETE',0,0 FROM reference.universes
                            """);
                    statement.execute("""
                            INSERT INTO operations.month_end_score_jobs(as_of_date,cutoff,model_code,
                                sp500_snapshot_id,nasdaq100_snapshot_id)
                            SELECT '2026-01-31','2026-01-31T21:00Z','preserved-legacy-job',
                                a.universe_snapshot_id,b.universe_snapshot_id
                            FROM reference.universe_snapshots a JOIN reference.universes ua USING(universe_id),
                                 reference.universe_snapshots b JOIN reference.universes ub USING(universe_id)
                            WHERE ua.code='SP500' AND ub.code='NASDAQ100'
                            """);
                }
                case "identity", "portfolio" -> {
                    statement.execute("CREATE TABLE " + obstruction + ".keep_me(id integer)");
                    statement.execute("INSERT INTO " + obstruction + ".keep_me VALUES(1)");
                }
                case "dependent_view" -> statement.execute(
                        "CREATE VIEW public.keep_ticks AS SELECT * FROM public.tick_data");
                default -> throw new IllegalArgumentException(obstruction);
            }
        }
        assertThatThrownBy(() -> flyway(database, null).migrate())
                .isInstanceOf(org.flywaydb.core.api.FlywayException.class);
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertThat(queryInt(connection, "SELECT count(*) FROM pg_namespace WHERE nspname IN ('identity','portfolio')"))
                    .isEqualTo(2);
            assertThat(queryInt(connection, "SELECT count(*) FROM public.tick_data"))
                    .isEqualTo(obstruction.equals("tick_data") ? 1 : 0);
            assertThat(queryInt(connection, "SELECT count(*) FROM operations.month_end_score_jobs"))
                    .isEqualTo(obstruction.equals("month_end_score_jobs") ? 1 : 0);
            assertThat(queryInt(connection, "SELECT count(*) FROM operations.flyway_schema_history WHERE version='019'"))
                    .isZero();
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM timescaledb_information.hypertables
                    WHERE hypertable_schema='public' AND hypertable_name='tick_data'
                    """)).isEqualTo(1);
            if (obstruction.equals("identity") || obstruction.equals("portfolio")) {
                assertThat(queryInt(connection, "SELECT count(*) FROM " + obstruction + ".keep_me"))
                        .isEqualTo(1);
            }
            if (obstruction.equals("dependent_view")) {
                assertThat(queryInt(connection, "SELECT count(*) FROM public.keep_ticks")).isZero();
            }
        }
    }

    private void assertCleanupObjectsAbsent(java.sql.Connection connection) throws SQLException {
        assertThat(queryInt(connection, "SELECT count(*) FROM pg_namespace WHERE nspname IN ('identity','portfolio')"))
                .isZero();
        assertThat(queryInt(connection, """
                SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE (n.nspname='public' AND c.relname='tick_data')
                   OR (n.nspname='operations' AND c.relname='month_end_score_jobs')
                """)).isZero();
    }

    @Test
    void modelRegistryRetainsFrozenManifestAndRejectsChecksumMismatch() throws SQLException {
        var database = createDatabase();
        flyway(database, null).migrate();
        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres")) {
            assertThat(queryInt(connection, """
                    SELECT count(*) FROM research.model_versions
                    WHERE model_code='stock-value-quality-momentum' AND semantic_version='1.0.0'
                      AND approval_state='FROZEN_RESEARCH_HYPOTHESIS'
                      AND manifest->'research'->>'final_test_opened'='false'
                      AND length(source_commit)=40 AND length(source_tree_sha256)=64
                      AND manifest_sha256=encode(sha256(convert_to(canonical_manifest,'UTF8')),'hex')
                    """)).isEqualTo(1);
            org.assertj.core.api.Assertions.assertThatThrownBy(() -> {
                try (var statement = connection.createStatement()) {
                    statement.executeUpdate("UPDATE research.model_versions SET manifest_sha256=repeat('0',64)");
                }
            }).isInstanceOf(SQLException.class);
        }
    }

    private String createDatabase() {
        var database = "migration_" + UUID.randomUUID().toString().replace("-", "");
        try (var connection = DriverManager.getConnection(TIMESCALE.getJdbcUrl(), "postgres", "postgres");
                var statement = connection.createStatement()) {
            statement.execute("CREATE DATABASE " + database);
        } catch (SQLException exception) {
            throw new IllegalStateException("Could not create isolated migration test database", exception);
        }

        try (var connection = DriverManager.getConnection(jdbcUrl(database), "postgres", "postgres");
                var statement = connection.createStatement()) {
            statement.execute("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE");
        } catch (SQLException exception) {
            throw new IllegalStateException("Could not enable TimescaleDB for migration test", exception);
        }
        return database;
    }

    private Flyway flyway(String database, String target) {
        var configuration = Flyway.configure()
                .dataSource(jdbcUrl(database), "postgres", "postgres")
                .defaultSchema("operations")
                .schemas("operations")
                .createSchemas(true)
                .cleanDisabled(true)
                .validateMigrationNaming(true)
                .locations("classpath:db/migration");
        if (target != null) {
            configuration.target(target);
            // An older installation contains only its versioned SQL, not views from future phases.
            try {
                var subset = java.nio.file.Files.createTempDirectory("migration-upgrade-fixture");
                var resources = java.nio.file.Path.of(getClass().getResource("/db/migration").toURI());
                try (var files = java.nio.file.Files.list(resources)) {
                    for (var file : files.toList()) {
                        String name = file.getFileName().toString();
                        if (name.startsWith("V") && Integer.parseInt(name.substring(1,4)) <= Integer.parseInt(target))
                            java.nio.file.Files.copy(file, subset.resolve(name));
                    }
                }
                configuration.locations("filesystem:" + subset);
            } catch (Exception failure) { throw new IllegalStateException(failure); }
        }
        return configuration.load();
    }

    private String jdbcUrl(String database) {
        return "jdbc:postgresql://%s:%d/%s".formatted(
                TIMESCALE.getHost(),
                TIMESCALE.getMappedPort(PostgreSQLContainer.POSTGRESQL_PORT),
                database);
    }

    private int queryInt(java.sql.Connection connection, String sql) throws SQLException {
        try (var statement = connection.createStatement(); var resultSet = statement.executeQuery(sql)) {
            resultSet.next();
            return resultSet.getInt(1);
        }
    }
}
