# AI Usage

**Tool:** Claude (Anthropic), used as a coding support and review tool throughout the assignment.

I primarily developed and implemented the project myself, using Claude as a supplementary tool whenever I needed assistance. I used it to review existing code, identify potential errors, improve code quality, troubleshoot bugs, explain technical concepts and suggest alternative approaches where necessary.

Rather than relying on AI to generate the entire solution, I worked through the assignment step by step, writing and modifying the code, executing it locally in Jupyter, examining the outputs and using Claude to help investigate issues or improve particular implementations.

## Part A: Data Ingestion and Modelling

- **AI assistance:** Used Claude to review and improve the ingestion pipeline, SQL queries, data transformations, table structures and idempotency logic.
- **My implementation:** Developed the raw, clean and fact layers, including loading raw data as text, handling NULL values, generating surrogate keys and implementing the rebuild process.
- **My decisions:** Determined the final table structure, including keeping data quality flags in a separate `fact_dq` table.
- **Verification:**
  - Compared row counts across layers (246,091 raw = clean = fact).
  - Verified 33 states and 652 districts.
  - Tested primary key enforcement.
  - Ran the pipeline twice and compared table hashes.
  - Compared median yields against known agricultural benchmarks.

## Part B: Data Quality

- **AI assistance:** Used Claude to review SQL checks, troubleshoot queries, investigate unusual results and improve the data quality report.
- **My investigation:** Identified zero-production batches, agricultural unit inconsistencies, cotton and jute bale conversions, coconut unit issues and the Punjab sugarcane 2011 area anomaly.
- **My decisions:** Established which records to retain, flag or exclude. Decided against automatically correcting questionable partner data without confirmation.
- **Verification:**
  - Compared notebook check counts against pipeline results.
  - Reviewed example records for individual checks.
  - Investigated the Punjab sugarcane series year by year.
  - Verified the C08 result of 9,763 records.
  - Fixed a pandas 3 compatibility issue in the report writer.

## Part C: Geospatial Analysis

- **AI assistance:** Used Claude to review geospatial code, improve district matching logic, troubleshoot spatial operations and validate area calculations.
- **My implementation:** Developed the district matching workflow, including exact matching, spelling variants, state-restricted fuzzy matching and manually reviewed aliases.
- **My verification:**
  - Reviewed all 24 fuzzy matches and 24 transliteration matches.
  - Checked all 40 district aliases.
  - Investigated and corrected the Lakshadweep matching issue.
  - Identified and corrected the district-dissolve area calculation problem.
  - Corrected an incorrect cross-state Bilaspur matching fallback.
  - Compared calculated national land area against India's official approximate area.
  - Compared projected and geodesic area calculations.
  - Inspected the resulting map for obvious spatial errors.

## Part D: System Design

- **AI assistance:** Used Claude to review the proposed architecture and suggest improvements to the `DESIGN.md` documentation, including Dagster orchestration, partitioning, AWS infrastructure, monitoring and cost considerations.
- **My contribution:** Adapted the design to reflect the actual implementation, including the data quality checks, `fact_dq` structure and batch-level validation rules.
- **Verification:** Reviewed the design against the implemented pipeline. Cost figures are approximate estimates rather than formal quotations.

## Testing, Documentation and Project Structure

- **AI assistance:** Used Claude to review the automated tests, README and project structure, and to troubleshoot issues encountered during restructuring into the `src/` package.
- **My contribution:** Ran the tests, examined failures and investigated the underlying problems.
- **Issues identified:** Testing exposed implementation issues involving cross-state district matching and transaction rollback during a blocked first run.
- **Verification:** Used automated tests and pipeline execution to check the implementation.

## Overall Acknowledgement

Claude was used as a supplementary development tool to improve code quality, troubleshoot problems, review implementation decisions and provide technical guidance where necessary. The project implementation, execution, investigation of data anomalies, validation of results and final technical decisions were my responsibility. I reviewed and tested suggested changes before incorporating them into the project.
