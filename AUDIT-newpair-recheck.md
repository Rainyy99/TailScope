# AUDIT — Recheck Pair Baru (siklus GeckoTerminal 21:33 UTC)

**Tanggal:** 3 Des 2026 ±05:00 WIB · **Auditor:** re-audit independen (read-only)
**Pemicu:** 21 pair baru masuk wire pada siklus 2-jaman 2026-12-02T21:33:16Z
**Ruang lingkup:** tree lokal `~/workspace/longtail/` setelah siklus itu, sebelum push apa pun.
**Metode:** setiap klaim diturunkan ulang dari bukti primer (cache mentah GeckoTerminal,
snapshot tersimpan, ledger agent, JSON ekspor, fungsi JS situs yang dievaluasi di node).
Laporan audit sebelumnya (AUDIT-full-recheck.md) TIDAK dipercaya begitu saja; jalur
kode dibaca dan dieksekusi ulang secara independen.

Baseline: `pair-baseline-20261203.json` (38 pair kawat + 161 alamat pool yang pernah
dikenal, 3 Des 2026 04:32 WIB). Data terkini: `site/api/index.json`
(`generated_at` 2026-12-02T21:33:42Z, `snapshot_at` 2026-12-02T21:33:16Z),
snapshot tersimpan `data/verdicts/20261202T213316Z.json`, cache mentah
`data/raw/20261202T213315Z-new_pools.json` + `20261202T213316Z-trending_pools.json`.

---

## 0. Pair baru yang masuk — 21 pair

Definisi baru (sesuai perintah): alamat pool di index yang tidak ada di
`known_pool_addresses` baseline, ATAU kombinasi (base, quote) yang belum pernah muncul.
Kedua definisi menghasilkan **set yang sama: 21 pair**.

| # | Pair | Pool | Skor | Label | Reserve | Red flag |
|---|------|------|------|-------|---------|----------|
| 1 | Eurchest / SOL | `2DtY7gsW…9bHE` | 90.21 | STRONG | $85.598,21 | — |
| 2 | HEHE / STONK | `HQVxCaNT…tTot` | 74.73 | STRONG | $2.198,92 | — |
| 3 | Bitcoin D / SOL | `CdU2qkGP…w7fhJ` | 73.20 | STRONG | $1.873,82 | — |
| 4 | GRINCH / SOL | `2emdUcU6…yxKdd` | 70.90 | STRONG | $1.810,60 | — |
| 5 | Lone / SOL | `AJXT1Z72…k8RJ` | 67.79 | WATCH | $554,54 | — |
| 6 | PUMP / SOL | `8xbwjeyp…r6Whh` | 64.82 | WATCH | $3.257,88 | — |
| 7 | boxbox / SOL | `BWotVBn9…yeUqNY` | 61.68 | WATCH | $1.727,90 | — |
| 8 | AI / SOL | `6YvNX9eE…ABiTs` | 61.41 | WATCH | $1.732,61 | — |
| 9 | BUFFETT / SOL | `52cDAiAk…9qDry` | 61.05 | WATCH | $3.798,66 | — |
| 10 | LEADER / PUMP | `351sUC3X…U7DAM` | 59.67 | WATCH | $2.587,46 | — |
| 11 | LEADER / PUMP | `emnunXu4…JA9oJ` | 59.26 | WATCH | $2.482,42 | — |
| 12 | WPUMP / SOL | `6qErzvbb…RC3eR` | 58.61 | WATCH | $1.686,42 | SINGLE_TRADER |
| 13 | Last / SOL | `4UM1RVXN…ztPfyo` | 58.44 | WATCH | $2.055,67 | — |
| 14 | WRAPPED / PUMP | `2RcWa8Gu…orBytW` | 57.95 | WATCH | $2.683,16 | — |
| 15 | CAT / USDC | `5Pf7i2YD…H4BkR` | 57.00 | WATCH | $1.781,18 | — |
| 16 | BUFFETT / SOL | `H17PjSaj…kt62p` | 56.65 | WATCH | $2.198,24 | THIN_LIQUIDITY_CHURN |
| 17 | catboy / SOL | `9dxTUZEB…X5fjK` | 49.41 | WEAK | $1.601,35 | SINGLE_TRADER |
| 18 | TOAD / SOL | `6U7sYxKQ…CP828` | 49.02 | WEAK | $459,98 | — |
| 19 | WRAPPED / SOL | `Cgq6ej9p…MuXHzk` | 46.53 | WEAK | $1.761,38 | SINGLE_TRADER |
| 20 | wrapinu / SOL | `2kPvXRJM…EH7CA` | 45.89 | WEAK | $2.238,70 | INFANT_PUMP |
| 21 | KOK / SOL | `2hUkPT1v…JKDF8` | 41.76 | WEAK | $368,71 | — |

Catatan nama ganda (bukan duplikat): LEADER / PUMP ×2 dan BUFFETT / SOL ×2 adalah
token base yang berbeda mint-nya (`BPLz9TSg…` vs `3i4JfNTT…`; `DjRnfZbx…` vs
`G5JSfQP1…`) — kunci dedupe adalah pasangan mint (base, quote), bukan nama, jadi
keduanya sah masuk wire. Semua 21 pair punya tepat 1 entri riwayat (baru pertama
kali terlihat siklus ini); riwayat 182 file = 161 lama + 21 baru.

Rotasi keluar: 19 pair kawat baseline tidak lagi di index (MONKEY, AIWRLDOS,
HOLDCO/PUMP, DELIA, HOME, BPCATE, PCAT, BORK, wind, PUMP/SOL ×2, `97Qzrn…`,
$AURA, PERPINU, mywife2, BOO, `***`, GLV, CHIMP). Semuanya **tetap punya file
riwayat** — rotasi, bukan penghapusan, sesuai janji README.

---

## 1. Sanity data — BERSIH

- Wire = **40 verdict** (`index.json` count 40 = 40 baris = 40 file di
  `site/api/verdicts/`, set sama persis dua arah). Snapshot tersimpan juga 40
  pool dan set-nya identik dengan index — siklus ini `_wire_select` tidak
  membuang apa pun (tidak ada grup duplikat dan tidak ada reserve nol di snapshot).
- **Pair (base, quote) ganda di wire: tidak ada.**
- **Reserve nol di wire: tidak ada.** Reserve null juga tidak ada.
- **Nama placeholder/kosong: tidak ada di mana pun** — disapu di index, semua 40
  file verdict, **semua 182 file riwayat**, **semua 10 snapshot tersimpan**, dan
  feed autopsi. Tidak ada nama `^\\[…\\]`, tidak ada sisi base kosong. Pool
  `"[invalid]"` lama (`97Qzrn… / SOL`) sudah terotasi keluar, tapi kedua entri
  riwayatnya tetap tersanitasi (`97Qzrn… / SOL`).
- **Resolusi posisi:** semua **42 posisi terbuka** teresolusi ke verdict wire
  atau arsip riwayat; 0 tidak teresolusi. 1 posisi tertutup.
- 182 pool terlacak = 182 file riwayat = `pools_tracked` 182, set sama dua arah.

## 2. Matematika diturunkan ulang — BERSIH

- **Skor:** semua 40 snapshot dibangun ulang dari cache mentah
  (`20261202T213315Z-new_pools.json` + `20261202T213316Z-trending_pools.json`)
  via `run.load_cached_snapshots` dan di-skor ulang lewat `scoring.score_pools`
  dengan `now` dipatok ke `run_at` snapshot sendiri (2026-12-02T21:33:16.999962Z).
  **40/40 pool reproduksi persis** — skor, label, red flag, ketiga sub-skor, nama,
  reserve, quote mint/symbol, teks bull/bear. **Diff: 0** vs snapshot tersimpan
  dan **0** vs `index.json`. Ke-21 pair baru termasuk di dalamnya.
- **Rekonsiliasi agent (sampai ke sen):** ledger = 44 entri (43 OPEN, 1 CLOSE).
  `derive_portfolio(ledger)` **identik field demi field** dengan `agent.json`:
  posisi terbuka 42/42 (entry/last price, stake, skor, label, nama), posisi
  tertutup 1/1, `entries` ledger == `entries` agent.json.
  - Kas dari ledger = 10.000 − 42 × $100 + realised $71,32 = **$5.871,32** = summary.
  - Setiap P&L unrealised dihitung ulang `stake × (last/entry − 1)`: 42/42 cocok
    sampai ke sen; Σ unrealised = **+$19,18** = summary.
  - Ekuitas = 5.871,32 + 4.200 + 19,18 = **$10.090,50** = summary.
  - Realised **+$71,32** konsisten dengan satu close.
- **Close pertama agent:** JOB / SOL (`HAUVBmNt…`), masuk 0,00442377 → keluar
  0,00757881, **+71,32%**, alasan `take_profit` (aturan +50% — harga melompat
  melewati ambang antar-siklus, close di harga observasi), skor keluar 90.0
  STRONG. `trades` 1, `wins` 1, `losses` 0, win rate 100%.
- **OPEN siklus ini: 4** — tepat keempat STRONG baru ber-flag nol: Eurchest
  (90.21), HEHE/STONK (74.73), Bitcoin D (73.2), GRINCH (70.9). Tiga STRONG
  ber-flag (Warren/BRK.Bx, CatBoy, Jellykit — semuanya EXTREME_PRICE_MOVE)
  **benar tidak dibuka**, sesuai aturan "zero red flags". JOB/SOL tidak lagi
  terbuka karena sudah di-take-profit, bukan karena hilang.
- **Autopsi:** `tailscope.autopsy.run_autopsy(data/)` → payload **identik** dengan
  `site/api/autopsy.json` kecuali `generated_at` (stempel waktu derivasi, wajar
  berbeda); `warnings` kosong; count 0, pools_tracked 182, death_rules dan
  thresholds sama dengan konstanta kode (`SCORE_COLLAPSE_DELTA` 40.0,
  `DEAD_SCORE_CEILING` 30.0, `ALIVE_SCORE` 30.0, peak ≥ $1.000, floor ≤ $100,
  ≤ 5% peak). Pemindaian manual independen atas semua riwayat untuk kandidat
  collapse (score, label, reserve, NO_LIQUIDITY, SELL_PRESSURE, agent_loss)
  menghasilkan **0 kandidat** — 0 kematian adalah keadaan sebenarnya, bukan
  kegagalan derivasi. Ke-21 pair baru masing-masing baru punya 1 snapshot, jadi
  menurut aturan "death needs a before" memang belum bisa diautopsi.

## 3. Fitur di atas data asli — BERSIH

- Matriks penuh, verbatim:
  ```
  MATRIX pools=40 positions=42 archived=142 findings=0
  render-matrix-ok
  ```
  `/tmp/matrix-findings.json` = `[]`. (archived 142 = 182 terlacak − 40 wire, konsisten.)
- **Link Jupiter, semua 40 pool kawat, programatik** (fungsi `jupiterUrl` /
  `isValidPoolAddress` milik situs sendiri, dievaluasi di node): setiap URL persis
  `https://jup.ag/swap?sell=<quote mint pool itu>&buy=<base mint>` — **0 masalah**.
  Quote eksotis baru terverifikasi satu per satu: HEHE/STONK menjual mint STONK
  (`6GmAFSYs…`), LEADER/PUMP ×2 dan WRAPPED/PUMP menjual mint PUMP
  (`pumpCmXq…`), CAT/USDC menjual USDC (`EPjFWdd5…`).
- **Arsip:** 25 pool arsip non-SOL dicek lewat entri riwayat terakhirnya — link
  Jupiter semuanya menjual quote yang benar, **0 masalah**; 0 entri terakhir arsip
  yang kehilangan quote mint.
- **Formatter pada nilai asli:** `fmtPrice` tidak pernah mengecilkan harga riil;
  semua 86 harga posisi (entry+last+exit) render bukan `$0.00` dan bukan
  `unknown`. `fmtMoney(-0.001)` = `$0.00` (tanpa artefak `-$0.00`);
  `fmtUsd(0.9511)` = `$0.95`, `fmtUsd(0)` = `$0.00`, `fmtUsd(479084)` = `$479.1K`;
  tidak ada reserve wire > 0 yang ter-render `$0.00`.
- **Angka depan vs JSON:** wire 40, posisi terbuka 42, tertutup 1, kematian 0,
  pool terlacak 182 — semua cocok dengan file sumber; pool teratas SI / NVDAx
  94.84 STRONG. Komposisi wire: STRONG 23, WATCH 12, WEAK 5, AVOID 0,
  INSUFFICIENT_DATA 0.

## 4. Kontrak API README vs file nyata — BERSIH

Setiap janji di `site/api/README.md` diverifikasi terhadap file di disk:
- Endpoint `api.json` / `index.json` / `verdicts/<pool>.json` /
  `history/<pool>.json` / `agent.json` / `autopsy.json` semuanya ada; peta
  endpoint `api.json` cocok dengan layout (`verdict_count` 40).
- Semua 16 field verdict terdokumentasi hadir di semua 40 verdict wire;
  `sub_scores` persis `{demand_proof, liquidity, momentum_sanity}` di mana-mana;
  `bull_reasons` dan `bear_points` tidak kosong di semua 40 (invarian dua sisi
  terjaga).
- `index.json` urut skor menurun; file riwayat oldest-first dengan `count` ==
  jumlah entri (182/182 file bersih); envelope verdict tunggal **tanpa** `count`
  sesuai dokumen; envelope list/riwayat membawa
  `ok/kind/api_version/generated_at/snapshot_at/count`.
- `agent.json` memuat `rules`, `summary` (semua kunci terdokumentasi),
  `open_positions`, `closed_positions`, dan ledger `entries` lengkap.
  `autopsy.json` memuat `death_rules` (6 aturan) + `thresholds` identik dengan
  konstanta kode.
- Hitungan cocok di mana-mana: index 40 = file verdict 40; autopsy
  `pools_tracked` 182 = file riwayat 182; summary agent `open_positions` 42 =
  baris 42.
- Situs disajikan lokal (`python3 -m http.server` di `site/`): `/`,
  `/index.html`, kedua asset, `api/index.json`, `api/agent.json`,
  `api/autopsy.json`, `api/README.md` semuanya **200**.

## 5. Suite — BERSIH

- Suite penuh, dijalankan independen: **186 tes, OK**
  (`MATRIX_STRICT=1 python3 -m unittest discover -s tests`, 3,3 dtk).

---

## Temuan

**Tidak ada.** Setiap seksi diturunkan ulang bersih dari bukti primer.

**TOTAL temuan: 0 — CRITICAL 0 · HIGH 0 · MEDIUM 0 · LOW 0 · COSMETIC 0.**

Observasi (bukan temuan): dua pasang nama ganda dengan mint berbeda (LEADER/PUMP ×2,
BUFFETT/SOL ×2) ditangani benar oleh kunci dedupe pasangan mint; 19 pair lama
terotasi keluar secara wajar seiring pergantian feed new/trending; agent kini
punya close pertama (+$71,32, take-profit JOB/SOL) dan 4 posisi baru dari pair
baru STRONG.
