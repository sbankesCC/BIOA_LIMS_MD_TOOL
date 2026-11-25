# Case notes (synthetic_001)

Synthetic case so the harness runs end to end with the fake LLM. All names and values are made up.

- Documents: `synthetic_001_method.docx` (section 6.2 reagent table, 6.3 equipment) and
  `synthetic_001_worksheet.xlsx` (sheet "Reagents"). Rebuild them with `make_documents.py`.
- Storage of the coating antibody differs: "-20 °C" in the method, "2–8 °C" in the worksheet
  (deliberate conflict).
- The detection reagent is only in the worksheet, so the fake extraction misses it at first and
  extraction verification reports it as a missed candidate (one re-extraction).
- "Synthetic Plate Reader" is equipment: an excluded item.
- Seeded errors: the harness plants four mistakes into the first extraction response, and the first fake
  verification reply reports them:
  - the antibody's manufacturer is "Synthetic Vendor Two" (`contradicted`);
  - the wash buffer's catalog numbers lose "SYN-2002" (`incomplete`);
  - the antibody's `source_heading` is "7.9 Synthetic Safety" (`contradicted`, context);
  - the antibody's catalog number is planted as `unclear` (`present_missed`).
  The re-extraction (`extraction.2.json`) returns corrected records for the antibody and the wash
  buffer, and adds the detection reagent.
- Matching: the antibody's container type "vial" is not on the Container Type list, so it goes to
  Matching (`matching.1.json` suggests "Cryovial (1.0ml)"; item `m_0001`).
- Naming: `naming.1.json` suggests "Synthetic Coating Antibody_Capture" and "Synthetic Wash Buffer_Rinse" (the
  name as written plus a signifier) and no name for the detection reagent (it only has a storage
  condition).
- Container size and unit are not loader fields (rule CO-06), so they are not labeled.
- `fake_llm/`: fake replies for every LLM call. They make one deliberate mistake: the wash buffer's
  container type ("bottle") is returned as not_found, so the field and status scores are 32 of 33.
