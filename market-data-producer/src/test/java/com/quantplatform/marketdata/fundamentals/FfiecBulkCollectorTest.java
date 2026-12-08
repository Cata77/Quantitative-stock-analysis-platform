package com.quantplatform.marketdata.fundamentals;

import static org.assertj.core.api.Assertions.*;
import com.quantplatform.ingestion.CanonicalJson;
import java.util.*;
import org.junit.jupiter.api.Test;

class FfiecBulkCollectorTest {
    final String raw="IDRSSD\tRCOAP793\tRCOWP793\nRSSD\tCET1 column A\tCET1 column B\n852218\t0.15\t0.14\n";
    String manifest(String data) {
        return CanonicalJson.write(Map.of("sha256",CanonicalJson.sha256(data),
            "sourceUri","https://cdr.ffiec.gov/public/PWS/DownloadBulkData.aspx","periodEnd","2026-06-30",
            "availableAt","2026-08-15T12:00:00Z","entities",List.of(Map.of(
                "cik","0000019617","rssd","852218","legalName","JPMorgan Chase Bank, National Association",
                "effectiveFrom","2026-01-01","scope","SUBSIDIARY_ONLY",
                "evidenceUri","https://jpmorganchaseco.gcs-web.com/ir/sec-other-filings/other-us-regulatory-filings/"))));
    }
    @Test void importsReportedRatiosWithoutPercentOrEntityConflation() {
        var reports=FfiecBulkCollector.parse(raw,manifest(raw));
        assertThat(reports).hasSize(1);
        assertThat(reports.getFirst().facts().get("RCOAP793")).isEqualByComparingTo("0.15");
        assertThat(reports.getFirst().facts().get("RCOWP793")).isEqualByComparingTo("0.14");
        assertThat(reports.getFirst().scope()).isEqualTo("SUBSIDIARY_ONLY");
    }
    @Test void refusesChecksumMismatchAndDuplicateInstitutions() {
        assertThatThrownBy(()->FfiecBulkCollector.parse(raw+" ",manifest(raw))).hasMessageContaining("checksum");
        String duplicate=raw+"852218\t0.16\t0.15\n";
        assertThatThrownBy(()->FfiecBulkCollector.parse(duplicate,manifest(duplicate))).hasMessageContaining("duplicate");
    }
    // FR Y-9C (NIC BHCF): caret-delimited, RSSD9001 identity, RSSD9999 report date (yyyyMMdd).
    final String bhcf="RSSD9001^RSSD9017^RSSD9999^BHCAP859^BHCAA223^BHCAP793^BHCK1403^BHCK2122^BHCK9999\n"
        +"1039502^JPMORGAN CHASE & CO.^20260930^ 290000000 ^1800000000^16.1111^7500000^1350000000^1\n"
        +"9999999^OTHER HC^20260930^1^2^3^4^5^6\n";
    String y9c(String data,String source) {
        return CanonicalJson.write(Map.of("report","FR_Y9C","sha256",CanonicalJson.sha256(data),
            "sourceUri",source,"periodEnd","2026-09-30","availableAt","2026-11-24T12:00:00Z",
            "entities",List.of(Map.of("cik","0000019617","rssd","1039502","legalName","JPMORGAN CHASE & CO.",
                "effectiveFrom","2026-01-01","scope","SAME_LEGAL_ENTITY",
                "evidenceUri","https://www.ffiec.gov/npw/Institution/Profile/1039502"))));
    }
    @Test void importsHoldingCompanyY9cItemsAsReportedWithTheirOwnMapping() {
        var reports=FfiecBulkCollector.parse(bhcf,y9c(bhcf,"https://www.ffiec.gov/npw/FinancialReport/FinancialDataDownload"));
        assertThat(reports).hasSize(1);
        var report=reports.getFirst();
        assertThat(report.mappingVersion()).isEqualTo("ffiec-y9c-v1");
        assertThat(report.scope()).isEqualTo("SAME_LEGAL_ENTITY");
        // Values stay as reported (thousands, percent); unit conversion belongs to the mapping.
        assertThat(report.facts()).containsOnlyKeys("BHCAP859","BHCAA223","BHCAP793","BHCK1403","BHCK2122");
        assertThat(report.facts().get("BHCAP859")).isEqualByComparingTo("290000000");
        assertThat(report.facts().get("BHCAP793")).isEqualByComparingTo("16.1111");
    }
    @Test void y9cMappingV2AddsTheBankAccountingItemsOnlyWhenTheManifestAsksForIt() {
        String v2="RSSD9001^RSSD9999^BHCAP859^BHCK2170^BHCK3210^BHCK3283^BHCK3163^BHCKJF76^BHCK4340^BHCK4598^BHCK4460^BHCK4783\n"
            +"1039502^20260930^290000000^5091545000^372368000^21040000^52717000^2378000^-5^889000^12522000^16212000\n";
        var manifest=new HashMap<>(CanonicalJson.readObject(y9c(v2,"https://www.ffiec.gov/npw/FinancialReport/FinancialDataDownload")));
        assertThat(FfiecBulkCollector.parse(v2,CanonicalJson.write(manifest)).getFirst().facts()).containsOnlyKeys("BHCAP859");
        manifest.put("mappingVersion","ffiec-y9c-v2");
        var report=FfiecBulkCollector.parse(v2,CanonicalJson.write(manifest)).getFirst();
        assertThat(report.mappingVersion()).isEqualTo("ffiec-y9c-v2");
        // Treasury purchases (HI-A item 8) stay unmapped: retirements of repurchased shares are elsewhere.
        assertThat(report.facts()).containsOnlyKeys("BHCAP859","BHCK2170","BHCK3210","BHCK3283","BHCK3163","BHCKJF76",
            "BHCK4340","BHCK4598","BHCK4460");
        assertThat(report.facts().get("BHCK4340")).isEqualByComparingTo("-5");
        manifest.put("mappingVersion","ffiec-y9c-v9");
        assertThatThrownBy(()->FfiecBulkCollector.parse(v2,CanonicalJson.write(manifest))).hasMessageContaining("mapping");
    }
    @Test void y9cRequiresNicProvenanceAndTheManifestQuarter() {
        assertThatThrownBy(()->FfiecBulkCollector.parse(bhcf,y9c(bhcf,"https://cdr.ffiec.gov/public/PWS/DownloadBulkData.aspx")))
            .hasMessageContaining("provenance");
        String otherQuarter=bhcf.replace("1039502^JPMORGAN CHASE & CO.^20260930","1039502^JPMORGAN CHASE & CO.^20260630");
        assertThatThrownBy(()->FfiecBulkCollector.parse(otherQuarter,y9c(otherQuarter,
            "https://www.ffiec.gov/npw/FinancialReport/FinancialDataDownload"))).hasMessageContaining("period");
        assertThatThrownBy(()->FfiecBulkCollector.parse(bhcf,CanonicalJson.write(Map.of("report","FR_Y9X"))))
            .hasMessageContaining("layout");
    }
    /** Operator dry run on a real NIC file before importing it: FFIEC_DRY_RUN_FILE and FFIEC_DRY_RUN_MANIFEST. */
    @Test @org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable(named="FFIEC_DRY_RUN_FILE",matches=".+")
    void realBulkFileParsesWithItsReviewedManifest() throws Exception {
        var manifest=java.nio.file.Files.readString(java.nio.file.Path.of(System.getenv("FFIEC_DRY_RUN_MANIFEST")));
        var raw=new String(java.nio.file.Files.readAllBytes(java.nio.file.Path.of(System.getenv("FFIEC_DRY_RUN_FILE"))),
            FfiecBulkCollector.Format.of(CanonicalJson.readObject(manifest)).charset());
        var reports=FfiecBulkCollector.parse(raw,manifest);
        assertThat(reports).hasSize(((List<?>)CanonicalJson.readObject(manifest).get("entities")).size());
        for(var report:reports) {
            assertThat(report.facts()).as(report.legalName()).containsKeys("BHCAP793","BHCAA223","BHCK2122","BHCK1403");
            assertThat(report.facts().containsKey("BHCAP859")||report.facts().containsKey("BHCWP859")).as(report.legalName()).isTrue();
            System.out.println("DRY-RUN "+report.rssd()+" "+report.cik()+" "+report.legalName()+" "+report.facts().size()
                +" CET1%="+report.facts().get("BHCAP793"));
        }
    }
    @Test void missingAndNonNumericValuesAreNotFabricated() {
        String missing="IDRSSD\tRCOAP793\n852218\t\n";
        assertThatThrownBy(()->FfiecBulkCollector.parse(missing,manifest(missing))).hasMessageContaining("no mapped");
        String invalid="IDRSSD\tRCOAP793\n852218\tN/A\n";
        assertThatThrownBy(()->FfiecBulkCollector.parse(invalid,manifest(invalid))).isInstanceOf(NumberFormatException.class);
    }
}
