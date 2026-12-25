# Arm Cortex-M core errata

Records of the processor cores themselves, from Arm's Software Developer
Errata Notices (SDENs). They are reference-only: the notices' proprietary
notice says that no part of them may be reproduced without Arm's written
permission, so `sden.py` keeps the erratum number, the revisions its status
line names as present and fixed, Arm's category (as a `category_*` tag), the
page, and our own peripheral class (`CLASSES` in the script). Nothing else is
stored; the reader opens the notice.

| Core | Notice | Version (date) | Errata |
| --- | --- | --- | ---: |
| Cortex-M0+ | ARM-EPM-018879 | 4.0 (2012-12-20) | 2 |
| Cortex-M4 | ARM-ECM-0426805 (was ARM-EPM-039104) | 3 (2019-01-11) | 6 |
| Cortex-M7 | SDEN-1068427 | 11.0 (2024-05-28) | 26 |
| Cortex-M33 | SDEN-756493 | 14.0 (2022-03-08) | 34 |

Each version is the one Arm's documentation service gave as the latest on
2026-12-25: `https://documentation-service.arm.com/documentation/<document>`
answers with the latest version and the PDF's address (documents
`EPM018879`, `EPM039104`, `SDEN1068427`, `epm137773`). The Cortex-M3 notice
(`EPM039114`) is not served there, and its old PDF address answers 404, so
Cortex-M3 has no records. Cortex-M0 has no notice.

The PDFs are read on GitHub's runner (this sandbox cannot reach Arm's site):

```sh
# -layout keeps the table columns; pages stay split by form feeds.
pdftotext -layout notice.pdf notice.txt
python importers/arm/sden.py cortexm4 notice.txt '<source as JSON>' CORTEX-M4 header.txt > data/arm/cortexm4/errata-arm-ecm-0426805.yaml
```

Part numbers are written in capitals (`CORTEX-M4`) because a lower-case `x`
is a wildcard in part numbers and "Cortex" has one; `Cortex-M0+` is stored as
`CORTEX-M0PLUS` and the resolver reads `+` as `PLUS`.
