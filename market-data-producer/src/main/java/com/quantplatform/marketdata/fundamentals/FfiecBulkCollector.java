package com.quantplatform.marketdata.fundamentals;

import com.quantplatform.ingestion.*;
import com.quantplatform.marketdata.operations.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.*;
import java.util.*;
import javax.sql.DataSource;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;

/** Import a downloaded CDR tab-delimited schedule with an explicit, reviewed identity manifest. */
@Service
public class FfiecBulkCollector {
    private final FundamentalProperties properties;
    private final IngestionProperties ingestion;
    private final IngestionRunStore store;
    private final JdbcClient jdbc;
    private final Clock clock;
    public FfiecBulkCollector(DataSource source,FundamentalProperties properties,IngestionProperties ingestion,
            IngestionRunStore store,Clock clock) {
        this.properties=properties;this.ingestion=ingestion;this.store=store;this.clock=clock;jdbc=JdbcClient.create(source);
    }
    public boolean enabled(){return !properties.ffiecFile().isBlank();}
    public Map<String,Object> configuration() {
        var input=read();
        return Map.of("mappingVersion",Format.of(CanonicalJson.readObject(input.manifest())).mappingVersion(),
            "contentHash",CanonicalJson.sha256(input.raw()),
            "manifestHash",CanonicalJson.sha256(input.manifest()));
    }
    public void collect(JobLease lease,String topic) {
        try {
            var input=read();
            String cik=jdbc.sql("""
                SELECT i.cik FROM reference.issuers i JOIN reference.instruments s USING (issuer_id)
                WHERE s.instrument_id=:id
                """).param("id",lease.instrumentId()).query((rs,row)->Objects.toString(rs.getString(1),"")).single();
            var reports=parse(input.raw(),input.manifest()).stream().filter(r->r.cik().equals(cik)).toList();
            var artifact=new SourceArtifact("ffiec:"+CanonicalJson.sha256(input.raw())+":"+CanonicalJson.sha256(input.manifest()),
                CanonicalJson.readObject(input.manifest()).get("sourceUri").toString(),clock.instant(),
                Format.of(CanonicalJson.readObject(input.manifest())).parserVersion(),
                CanonicalJson.write(Map.of("rawTsv",input.raw(),"manifest",input.manifest())));
            var events=new ArrayList<OutboxObservation>();
            for(var report:reports)events.add(new OutboxObservation(topic,"REGULATORY_FACTS",
                report.periodEnd().atStartOfDay(ZoneOffset.UTC).toInstant(),"NONE",CanonicalJson.MAPPER.writeValueAsString(report)));
            if(events.isEmpty()) {
                // Explicit absence is inspectable; never substitute a subsidiary or fabricate a bank anchor.
                events.add(new OutboxObservation(topic,"FUNDAMENTAL_COLLECTION_STATUS",Instant.EPOCH,"NONE",
                    CanonicalJson.write(Map.of("cik",cik,"status","NOT_APPLICABLE"))));
            }
            store.stage(lease,artifact,events,"{}",true);
        } catch(Exception failure) {
            try {store.retry(lease,"FFIEC_IMPORT_FAILED",failure.getClass().getSimpleName(),ingestion.retryBackoff());}
            catch(IllegalStateException expired) { /* The replacement worker owns the lease. */ }
        }
    }
    private Input read() {
        try {
            var data=Path.of(properties.ffiecFile());
            var manifest=Path.of(properties.ffiecManifest());
            if(Files.size(data)>50_000_000||Files.size(manifest)>1_000_000)
                throw new IllegalArgumentException("FFIEC input exceeds size bound");
            String manifestText=Files.readString(manifest,StandardCharsets.UTF_8);
            // NIC BHCF text fields are not UTF-8 (verified on BHCF20260930): decode losslessly byte for byte.
            var charset=Format.of(CanonicalJson.readObject(manifestText)).charset();
            return new Input(new String(Files.readAllBytes(data),charset),manifestText);
        } catch(java.io.IOException e){throw new IllegalArgumentException("cannot read FFIEC input",e);}
    }
    public static List<RegulatoryReport> parse(String raw,String manifestJson) {
        var manifest=CanonicalJson.readObject(manifestJson);
        var format=Format.of(manifest);
        if(!CanonicalJson.sha256(raw).equals(manifest.get("sha256")))
            throw new IllegalArgumentException("FFIEC file checksum mismatch");
        String source=Objects.toString(manifest.get("sourceUri"),"");
        if(!source.startsWith(format.sourcePrefix()))throw new IllegalArgumentException("FFIEC source provenance is required");
        var lines=raw.lines().toList();
        if(lines.isEmpty())throw new IllegalArgumentException("empty FFIEC file");
        var headers=lines.getFirst().replace("\uFEFF","").split(format.delimiter(),-1);
        int id=Arrays.asList(headers).indexOf(format.idColumn());
        int reportDate=Arrays.asList(headers).indexOf("RSSD9999");
        String period=LocalDate.parse(manifest.get("periodEnd").toString())
            .format(java.time.format.DateTimeFormatter.BASIC_ISO_DATE);
        if(id<0||new HashSet<>(Arrays.asList(headers)).size()!=headers.length)
            throw new IllegalArgumentException("invalid FFIEC columns");
        var rows=new HashMap<String,Map<String,java.math.BigDecimal>>();
        for(int i=1;i<lines.size();i++) {
            if(lines.get(i).isBlank())continue;
            var values=lines.get(i).split(format.delimiter(),-1);
            if(values.length!=headers.length)throw new IllegalArgumentException("ragged FFIEC row");
            if(!values[id].trim().matches("[0-9]+")) {
                if(i==1)continue; // Optional description row.
                throw new IllegalArgumentException("invalid RSSD");
            }
            // A row of another quarter must never be read as the manifest's period.
            if(reportDate>=0&&!values[reportDate].isBlank()&&!values[reportDate].trim().equals(period))
                throw new IllegalArgumentException("FFIEC row date differs from manifest period");
            var facts=new TreeMap<String,java.math.BigDecimal>();
            for(int j=0;j<headers.length;j++)if(format.columns().contains(headers[j])
                    &&!values[j].isBlank())facts.put(headers[j],new java.math.BigDecimal(values[j].trim()));
            if(rows.putIfAbsent(values[id].trim(),facts)!=null)throw new IllegalArgumentException("duplicate RSSD in schedule");
        }
        var reports=new ArrayList<RegulatoryReport>();
        if(!(manifest.get("entities") instanceof List<?> entities))throw new IllegalArgumentException("identity manifest is required");
        for(var rawEntity:entities) {
            var entity=CanonicalJson.readObject(CanonicalJson.write(rawEntity));
            String rssd=entity.get("rssd").toString();
            var facts=rows.get(rssd);
            if(facts==null||facts.isEmpty())throw new IllegalArgumentException("manifest entity has no mapped regulatory facts");
            reports.add(new RegulatoryReport(entity.get("cik").toString(),rssd,entity.get("legalName").toString(),
                LocalDate.parse(manifest.get("periodEnd").toString()),Instant.parse(manifest.get("availableAt").toString()),
                LocalDate.parse(entity.get("effectiveFrom").toString()),entity.get("effectiveTo")==null?null:
                    LocalDate.parse(entity.get("effectiveTo").toString()),entity.get("scope").toString(),
                entity.get("evidenceUri").toString(),format.mappingVersion(),facts));
        }
        return List.copyOf(reports);
    }
    private record Input(String raw,String manifest){}

    /**
     * Bulk layouts. FFIEC Call Report (CDR): tab-delimited, IDRSSD. FR Y-9C (FFIEC NIC Financial
     * Data Download, BHCF files): caret-delimited, RSSD9001, report date RSSD9999 (yyyyMMdd). The
     * Y-9C items come from the official FR Y-9C form: Schedule HC-R Part I items 19, 31, 46, 47 and
     * 60 (columns BHCA standardized, BHCW advanced), HC-N item 9 and HC-C item 12. The
     * verification is recorded in Documentation/evidence/p3/README.md. ffiec-y9c-v2 (V032, chosen by
     * the manifest field "mappingVersion") adds HC items 12, 23 and 27.a, HC-M items 12.b and 12.c and
     * HI-A items 4, 10 and 11 (bank accounting inputs of model 1.7.0).
     */
    record Format(String delimiter,String idColumn,String sourcePrefix,String mappingVersion,String parserVersion,
            java.nio.charset.Charset charset,Set<String> columns) {
        static final Format CALL=new Format("\t","IDRSSD","https://cdr.ffiec.gov/","ffiec-call-v1","ffiec-tsv-v1",
            StandardCharsets.UTF_8,Set.of("RCOAP793","RCFAP793","RCOWP793","RCFWP793"));
        static final Format Y9C=new Format("\\^","RSSD9001","https://www.ffiec.gov/npw/","ffiec-y9c-v1",
            "ffiec-nic-bhcf-v1",StandardCharsets.ISO_8859_1,Set.of("BHCAP859","BHCWP859","BHCAA223","BHCWA223","BHCAP793","BHCWP793",
                "BHCA7204","BHCALE85","BHCALE86","BHCALE87","BHCWLE85","BHCWLE86","BHCWLE87",
                "BHCK1406","BHCK1407","BHCK1403","BHCK2122"));
        static final Format Y9C_V2=new Format(Y9C.delimiter(),Y9C.idColumn(),Y9C.sourcePrefix(),"ffiec-y9c-v2",
            Y9C.parserVersion(),Y9C.charset(),union(Y9C.columns(),Set.of("BHCK2170","BHCK3283","BHCK3210","BHCK3163",
                "BHCKJF76","BHCK4340","BHCK4598","BHCK4460")));
        static Format of(Map<String,Object> manifest) {
            var format=switch(Objects.toString(manifest.get("report"),"FFIEC_CALL")) {
                case "FFIEC_CALL"->CALL;
                case "FR_Y9C"->Y9C;
                default->throw new IllegalArgumentException("unknown FFIEC report layout");
            };
            // Without the field a manifest keeps the mapping it was reviewed for (v1 for FR Y-9C).
            var version=Objects.toString(manifest.get("mappingVersion"),format.mappingVersion());
            if(format==Y9C&&version.equals(Y9C_V2.mappingVersion()))return Y9C_V2;
            if(!version.equals(format.mappingVersion()))throw new IllegalArgumentException("unknown FFIEC mapping version");
            return format;
        }
        private static Set<String> union(Set<String> first,Set<String> second) {
            var all=new HashSet<>(first);all.addAll(second);return Set.copyOf(all);
        }
    }
}
