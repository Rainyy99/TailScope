# Long Tail (CoinGecko API × Superteam) — Brief Ide v2
Status: GAS dari Musa 1 Des 23:06 WIB + tambahan konsep dari Musa 23:08 WIB:
screener saja kurang — harus nyambung ke eksekusi/agent, supaya fokus dan
peluang harga jual produknya bukan cuma di screener.
Build window 1–15 Des, hasil 22 Des. Hadiah nyata $25K USDC / 4 track / 20 pemenang.
Hosting: GitHub Pages/Cloudflare (BUKAN Vercel free — proyek uang).

## Bentuk v2: TailScope = mesin VONIS + loop eksekusi, bukan screener doang
Screener hanyalah satu jendela. Produknya tiga lapis di atas satu mesin:

### Lapis 1 — Mesin vonis (IP inti)
Pool baru/trending Solana dari CoinGecko/GeckoTerminal API diskor dengan doktrin
screening Musa: demand proof on-chain (trader unik, rasio volume/trader,
konsistensi), konsentrasi holder + perilaku wallet dev, tren likuiditas,
red-flag eksplisit. Output: Demand Score + alasan terbaca manusia.

### Lapis 2 — Agent eksekusi (pembeda + track AI Agents)
Agent memantau vonis dan BERTINDAK atas vonisnya sendiri:
- Paper execution pada harga pool live: buka posisi saat skor lolos ambang +
  red-flag bersih; tutup saat skor membusuk / likuiditas jatuh / TP-SL aturan.
- Track record PUBLIK: semua keputusan + hasil tercatat — vonis dibuktikan oleh outcome.
- Tombol "Execute on Jupiter" deep-link per token: user tanda tangan di wallet
  SENDIRI. Agent TIDAK PERNAH memegang kunci user (doktrin no-custody Musa).
Real execution custodial/server-signed = DI LUAR scope, selamanya.

### Lapis 3 — Verdict API (cerita harga jual)
Endpoint JSON vonis per token yang bisa dikonsumsi agent lain — judgment-as-a-service
untuk agent trading (celah yang sama yang diidentifikasi esai Canopy: pembayaran lepas
saat delivery, tidak ada yang menilai kualitas). Paywall x402/USDC = roadmap pitch,
bukan scope build. Inilah jawaban "harga jual produk": yang dijual bukan tampilan
screener (komoditas gratis) tapi VONIS yang bisa dibeli mesin lain + track record-nya.

### Track utama: AI Agents (loop agent = hero), kedalaman Analytics = moat.
Pitch satu kalimat: "TailScope doesn't just score the long tail — it trades its
own verdicts, in the open, and sells the verdicts to other agents."

## Rencana bangun (front-load 2–5 Des, sebelum Bittensor 6 Des)
- 2 Des: pipeline data + mesin vonis v1.
- 3 Des: UI screener + halaman detail.
- 4 Des: agent paper-execution + halaman track record + verdict API (JSON statis/dinamis sederhana).
- 5 Des: video demo (alur penuh: noise → vonis → aksi → hasil) + submisi Earn.
Deadline 15 Des = buffer.

## Tap Musa
1. Daftar hackathon di Superteam Earn. 2. Klaim API plan Analyst gratis (form Tally di halaman hackathon).

## Keputusan x402 (1 Des 23:13 WIB)
BUKAN scope build. Hanya satu baris roadmap di pitch. Alasan: (1) tes settlement
x402 beneran butuh modal USDC — melanggar prinsip mulai-dari-0; (2) juri harus bisa
memanggil verdict API GRATIS saat menilai — paywall justru menghalangi penilaian;
(3) receipt bertanda tangan sudah membuktikan desain "vonis yang bisa dijual"
tanpa integrasi pembayaran live. Buka lagi hanya bila produk pasca-hackathon
punya traksi dan pendapatannya membiayai tesnya sendiri.

## Keputusan fitur (Musa 1 Des 23:14 WIB): 1+2+4 DIGABUNG sebagai satu mekanisme
Pilihan Musa: verdict decay (1), panel bear-case (2), autopsy feed (4).
Receipt (3) + reputasi creator (5) → roadmap.
Penggabungannya BUKAN tiga fitur — satu objek: VONIS YANG HIDUP.
- Lahir: vonis tampil dua sisi (bull evidence vs bear-case terkuat) — fitur 2
  adalah CARA TAMPIL vonis, dihitung dari input red-flag yang sama dengan skor.
- Menua: skor membusuk dan harus diperoleh ulang dari data baru; status
  verdict: fresh → aging → stale → dead — fitur 1, gratis dari loop re-scoring.
- Mati: vonis yang tokennya rug/drain/kolaps tidak hilang — pindah ke feed
  autopsi dengan outcome-nya — fitur 4 adalah satu VIEW terfilter dari
  riwayat vonis yang memang sudah disimpan untuk track record agent.
Satu model data (rekaman vonis + riwayat), tiga momen dalam satu garis waktu.
Pitch: "Verdicts are alive — born argued from both sides, they decay as
reality changes, and when they die we publish the autopsy."
Garis potong bila waktu mepet: autopsi = lapisan pertama yang boleh gugur
(view, bukan dependensi); produk tetap utuh tanpa dia.

## Aturan jadwal (Musa 1 Des 23:16 WIB)
Build TailScope TIDAK BOLEH mengganggu jadwal yang sudah ada; TailScope mengisi
celah, dan hanya boleh mengambil ruang bila pekerjaan terjadwal memang selesai.
Konsekuensi desain: paket submisi WAJIB siap sebelum jendela Bittensor
Checkpoint #2 (13–22 Des) membuka — target submit 5 Des, deadline 15 Des tidak
pernah boleh bersaing dengan Checkpoint #2. Mulai 6 Des, Bittensor prioritas;
TailScope hanya pemeliharaan bila Bittensor beres.
Eksekusi + laporan build: side chat "Lane — Hackathon & Kaggle".

## Tes API publik (1 Des 23:18 WIB, arahan Musa: mulai dari yang publik & enteng)
GeckoTerminal public API (tanpa kunci) HIDUP dari VM: networks/solana/new_pools
balik 20 pool. Field doktrin TERKONFIRMASI tersedia gratis: transactions per
jendela (m5–h24) memuat buys/sells/BUYERS/SELLERS/UNIQUE_TRADERS — bahan mentah
demand proof (volume per trader unik, keseimbangan buyer/seller, konsistensi
antar-jendela). volume_usd + price_change multi-jendela + pool_created_at ada.
Catatan: reserve_in_usd bisa None di pool yang sangat baru → likuiditas dibaca
dari endpoint detail pool / setelah pool matang. Konsentrasi holder = pengayaan
nanti (plan Analyst berkunci / RPC Solana), BUKAN penghalang hari pertama.
Penegasan jadwal Musa 23:18 WIB: yang enteng (Taostats) jelas cepat selesai =
aman; yang dilindungi = Bittensor (berat).

## Gerbang audit bug (Musa 1 Des 23:18 WIB — WAJIB)
SEMUA fitur wajib lolos audit bug sebelum dinyatakan selesai — per fitur saat
dibangun, bukan satu audit besar di akhir. Cakupan audit per fitur: jalur gagal
API (null/kosong — reserve_in_usd=None SUDAH terlihat di tes publik pertama),
pembagian nol di rasio scoring (unique_traders=0), rate limit & data basi,
matematika decay, akuntansi paper-execution. Pola yang sama seperti CipherMate
& Reactive Guard: audit ORYN per fitur + uji demo end-to-end oleh Musa sebelum
submit. Fitur yang belum lolos audit tidak masuk demo, titik.

## Aturan urutan kerja (Musa 1 Des 23:20 WIB)
Kalo mepet: kerjakan dulu yang bisa SELESAI duluan. "Selesai" = lolos audit bug
(gerbang di atas), bukan setengah jadi. Urutan build TailScope karenanya:
(1) pipeline data + inti scoring [terbatas, bisa diuji tuntas] →
(2) verdict API JSON [kecil, langsung bank] → (3) tampilan vonis dua sisi →
(4) agent paper-execution → (5) autopsi [paling bisa gugur]. Setiap unit
diselesaikan + diaudit sebelum unit berikutnya mulai.

## Standar kualitas submisi (Musa 1 Des 23:21 WIB)
Hackathon ini gede — TIDAK boleh submit jelek seperti NEAR/AEGIS lagi.
Konsekuensi operasional: (1) hari poles + demo (5 Des) DILINDUNGI — yang dikorbankan
bila mepet adalah fitur (garis potong), bukan kualitas; (2) demo harus LIVE dan
diklik-uji end-to-end sebelum submit, semua tautan dites dari sisi juri;
(3) video demo ditonton ulang penuh sebelum dikirim; (4) demo dijaga tetap hidup
dan dicek berkala sampai pengumuman hasil 22 Des (pola cek demo CipherMate).
Lebih baik 3 fitur mengkilap daripada 5 fitur kasar.

## Aturan potong fitur (Musa 1 Des 23:22 WIB — koreksi atas garis potong)
TIDAK ada potong fitur sepihak, termasuk autopsi yang "sudah disepakati bisa
gugur". Garis potong = urutan USULAN saja. Bila tekanan waktu muncul, ORYN wajib
lapor dulu: status selesai, sisa pekerjaan, sisa waktu — lalu Musa yang
mengevaluasi jadwal dan memutuskan potong / geser / lanjut. Keputusan descope
selalu di tangan Musa.
