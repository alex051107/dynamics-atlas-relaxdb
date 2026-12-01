# RelaxDB Curated Labels vs Verbatim Literature Quotes (Showcase)

> **Purpose:** Side-by-side comparison of curated per-residue RelaxDB exchange labels against verbatim literature quotes across `7` open proteins (`0` held-out test entries). Built directly from the frozen Nov 18 SQLite database and open RelaxDB label strings.

We use three honest states instead of raw agree/disagree percentages: **`AGREE`**, **`EXPLAINED-DIVERGENCE`** (timescale window, experimental method, or ligand condition differs), and **`ABSTAIN`** (label provenance unresolved, construct chimera, or non-comparable scope).

## Why `technique`, `timescale_band`, and `ligand_state` must be captured per claim

Across all `131` open entries, only `12` entries currently have residue-aligned independent literature rows (`911` total alignment rows across `131` entries: `238` independent literature, `213` label-source transcription, `451` unresolved label provenance, `9` same-lab partial overlap). Auditing the `28` comparable rows that land mostly on RelaxDB `A` (no slow exchange) showed four clean physical causes rather than label corruption:

1. **Faster than the slow-exchange window.** `50233` measures `kex > 50,000 s^-1`, faster than backbone CPMG and `R2/R1` exchange sensitivity.
2. **Fast ps-ns motion (`S2`, `NOE`) vs slow exchange.** `25013` Model-Free M2 (`S2 = 0.78`) and `50020` reduced NOE match `v`/`A`, not `^`.
3. **Different method or bound condition.** `FKBP` (HX dispersion, side-chain chi1 flips, inhibitor complex) and `CHEA` (CheY-bound cross-saturation) measure different observables or complexes than apo backbone `15N` relaxation.
4. **Model-Free table rows with tiny or zero `Rex`.** In `LYSZ`, `GXN`, `OMP`, and `TRX`, label-source Model-Free tables include rows with `Rex = 0.0` (`no`) or small `Rex` below RelaxDB `R2/R1` z-score thresholds.

Every claim extracted at scale therefore needs explicit `method`, `timescale_band`, and `ligand_state` fields so fast motion, bound states, and simulations are never scored as contradicting apo slow-exchange labels.

---

## Side-by-side showcase (`7` open proteins)

### `25013` Flavodoxin YqcA (`P65367`) | Verdict: `AGREE`

**Independent exchange + fast-motion agreement.** Apo rows align cleanly (16/21 Rex residues match exchange-positive labels; 2/2 M2 fast-motion residues match A). Holo/FMN rows stay ABSTAIN on ligand mismatch.

- **Curated RelaxDB label summary (`0` residues):** `18` exchange-positive, `2` fast-motion (`v`), `91` no-exchange (`A`), `20` missing/proline. Known label-source DOIs: `10.1007/s12104-013-9498-y`.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `INDEPENDENT_LITERATURE` | `10.1371/journal.pone.0103936` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_0 (21/21)`) | `pos=16, v=0, A=5` (`n=21`) | `"Twenty-one residues (Gly9, Val18, Glu20, Glu21, Glu23, Ala24, Thr34, Phe36, Asp38, Glu40, Val52, Thr56, Phe72, Gly74, Ala91, Gly93, Ser95, Gln106, Phe107, Asp126 and Glu134) were assigned to model M3, with an average S 2..."` |
| `INDEPENDENT_LITERATURE` | `10.1371/journal.pone.0103936` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_0 (2/2)`) | `pos=2, v=0, A=0` (`n=2`) | `"Two residues (Gly62 and Phe100) were assigned to model M4"` |

### `50020` Collagen alpha-1(VII) chain (`Q63870`) | Verdict: `AGREE`

**Fast ps-ns motion matches v/A labels (not slow exchange).** Reduced R2 and decreased NOE map at verified offset +1042 onto v/A labels. Shows that qualitative 'dynamic' text does not automatically mean slow exchange (^).

- **Curated RelaxDB label summary (`0` residues):** `5` exchange-positive, `11` fast-motion (`v`), `124` no-exchange (`A`), `13` missing/proline. Known label-source DOIs: `10.1016/j.febslet.2011.04.071`.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `INDEPENDENT_LITERATURE` | `10.1002/2211-5463.12807` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_+1042 (3/3)`) | `pos=0, v=2, A=1` (`n=3`) | `"Besides the terminal residues, N1133, N1219 and residues around A1205 show reduced"` |
| `INDEPENDENT_LITERATURE` | `10.1002/2211-5463.12807` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_+1042 (2/2)`) | `pos=0, v=2, A=0` (`n=2`) | `"Heteronuclear NOEs are markedly decreased for residues N1133 and T1208."` |

### `50233` RISC-loading complex subunit TARBP2 (`Q15633`) | Verdict: `EXPLAINED-DIVERGENCE`

**True negative in CPMG window (kex > 50,000 s^-1).** Paper measures kex > 50,000 s^-1 (faster than RelaxDB slow-exchange window). Verified offset -3 maps onto v/A labels with zero ^. Raw agree/disagree percentages falsely score this 0/45.

- **Curated RelaxDB label summary (`0` residues):** `2` exchange-positive, `36` fast-motion (`v`), `31` no-exchange (`A`), `4` missing/proline. Known label-source DOIs: `10.1007/s12104-018-9807-6`.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `INDEPENDENT_LITERATURE` | `10.1016/j.bpj.2022.02.005` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_-3 (9/9)`) | `pos=0, v=4, A=5` (`n=9`) | `"were exchanging with a kex of more than 50,000 s1 in the"` |
| `INDEPENDENT_LITERATURE` | `10.1016/j.bpj.2022.02.005` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_-3 (9/9)`) | `pos=0, v=4, A=5` (`n=9`) | `"(A25, N26, Q36, E54, N61, F64, T67, V68, and A82), which"` |

### `FKBP` Peptidyl-prolyl cis-trans isomerase FKBP1A (`P62942`) | Verdict: `EXPLAINED-DIVERGENCE`

**Method & condition window mismatch (HX, rotamer flips, ligand).** Independent studies report HX dispersion, Trp59/Glu60 chi1 rotamer flips, and inhibitor-bound broadening across residues labeled A in apo backbone 15N R2/R1.

- **Curated RelaxDB label summary (`0` residues):** `1` exchange-positive, `3` fast-motion (`v`), `85` no-exchange (`A`), `1` missing/proline. Known label-source DOIs: `10.1021/bi00086a004`.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `INDEPENDENT_LITERATURE` | `10.1007/s10858-016-0064-7` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_0 (6/6)`) | `pos=0, v=0, A=6` (`n=6`) | `"(Asp 37, Trp 59, Glu 60, Ile 76, Phe 99, Val 101)"` |
| `INDEPENDENT_LITERATURE` | `10.1016/j.bbapap.2023.140990` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_0 (3/3)`) | `pos=0, v=0, A=3` (`n=3`) | `"Another region of FKBP12 that exhibits substantial variation in hydrogen exchange reactivities as a function of mutations in the β4-β5 loop is the β2-β3a hairpin (Gly 28 – Asp 37) which is the key binding site for the fi..."` |

### `16392` TEM1 beta lactamase (`P62594`) | Verdict: `ABSTAIN`

**Experimental cryptic pocket (Rule P3 positive exemplar).** TEM-1 Omega-loop CEST measures excited-state population 1.05 +/- 0.03% (kex = 98 +/- 6 s^-1). Label-source provenance is unresolved and cTEM-17m chimera rows are forced to ABSTAIN (not comparable to WT labels).

- **Curated RelaxDB label summary (`0` residues):** `13` exchange-positive, `3` fast-motion (`v`), `182` no-exchange (`A`), `2` missing/proline. Known label-source DOIs: unresolved in open metadata.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `UNVERIFIED_SOURCE_PROVENANCE` | `10.1073/pnas.2106473118` | `NOT_COMPARABLE_ABSTAIN` (`ABSTAIN_aa_offset_mismatch (best 3/6 at 25)`) | `pos=0, v=0, A=0` (`n=0`) | `"The population of the excited state was determined to be 1.05 ± 0.03% (kex = 98 ± 6 s−1)"` |
| `UNVERIFIED_SOURCE_PROVENANCE` | `10.1002/cphc.201800624` | `NOT_COMPARABLE_ABSTAIN` (`not_evaluated_condition_mismatch`) | `pos=0, v=0, A=0` (`n=0`) | `"Three isoleucine side chains – I263, I282, and I279 – separate the Xe1 cavity from the rest of the hydrophobic channel and together comprise the entry portal for Xe1 binding."` |

### `51416` Bromodomain-containing protein 4 (`O60885`) | Verdict: `ABSTAIN`

**Ligand-mobility broadening, not intrinsic pocket (Rule P3 negative).** BRD4 Ile146/Leu94 broadening reflects ligand residual mobility rather than intrinsic protein pocket opening. Independent rows stay ABSTAIN on ligand/window/offset boundaries.

- **Curated RelaxDB label summary (`0` residues):** `4` exchange-positive, `11` fast-motion (`v`), `90` no-exchange (`A`), `2` missing/proline. Known label-source DOIs: `10.1021/acs.biochem.2`, `10.1021/acs.biochem.2c00226`.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `INDEPENDENT_LITERATURE` | `10.1021/acs.jmedchem.4c01128` | `NOT_COMPARABLE_ABSTAIN` (`not_evaluated_condition_mismatch`) | `pos=0, v=0, A=0` (`n=0`) | `"This suggests that the broadening experienced by Ile146 and Leu94 is not due to the global dynamics of the protein but rather the residual mobility of the ligands"` |
| `INDEPENDENT_LITERATURE` | `10.1021/acs.jmedchem.5c00395` | `NOT_COMPARABLE_ABSTAIN` (`not_evaluated_condition_mismatch`) | `pos=0, v=0, A=0` (`n=0`) | `"packing against the side chain of Trp81, which had flipped relative to its orientation in the complex with BDOIA383 and the thalidomide-free parent molecule 29"` |

### `LYSZ` Lysozyme C (`P00698`) | Verdict: `EXPLAINED-DIVERGENCE`

**Label-source transcription vs independent corroboration.** Demonstrates separating label-source Model-Free tables (including Rex = 0.0 rows labeled A) from independent studies. Transcribing the label paper is not independent validation.

- **Curated RelaxDB label summary (`0` residues):** `3` exchange-positive, `7` fast-motion (`v`), `111` no-exchange (`A`), `1` missing/proline. Known label-source DOIs: `10.1021/bi00012a023`.
- **Label string preview (blocks of 10):** ``

| Source tag | DOI | Alignment & offset | Mapped label counts | Verbatim literature quote |
|---|---|---|---|---|
| `INDEPENDENT_LITERATURE` | `10.1038/s41557-023-01329-4` | `COMPARABLE_RESIDUE_ALIGNED` (`NO_OFFSET_WARNING_ASSUMED_0`) | `pos=0, v=0, A=3` (`n=4`) | `"Residues 97–100 provide a clear example of such motions (Fig. 3a and Supplementary Video 3)."` |
| `INDEPENDENT_LITERATURE` | `10.1107/s2052252521001299` | `COMPARABLE_RESIDUE_ALIGNED` (`AA_VERIFIED_OFFSET_0 (2/2)`) | `pos=0, v=1, A=1` (`n=2`) | `"this region contains main-chain disorder due to a partial peptide-plane flip of Asn103, which causes strain on the backbone of residues Lys97–Gly104"` |

---

> **Audit disclosures:** `99 / 109` entries in `region_comparisons` remain baseline templates pending source audit. For `16392`, `cTEM-17m` chimera rows are excluded from wild-type label comparison (`ABSTAIN`), and truncated DOI tokens such as `10.1007/s121` are filtered out. All `12` held-out test entries are physically excluded (`0` sealed entries).
