# NASA FIRMS Hotspot Fetcher

Ambil data titik panas (active fire / thermal anomaly) dari **NASA FIRMS**
untuk window **rolling 24 jam**, lalu simpan sebagai CSV dengan skema seragam,
sudah dilengkapi nama **provinsi** dan **kabupaten/kota**.

Tidak butuh API key — FIRMS menyediakan file near real-time secara terbuka.

## Sumber data

| Produk | Satelit | Sensor | Resolusi |
|---|---|---|---|
| `modis` | Terra + Aqua | MODIS Collection 6.1 | ~1 km |
| `snpp` | Suomi-NPP | VIIRS Collection 2 | ~375 m |
| `noaa20` | NOAA-20 (JPSS-1) | VIIRS Collection 2 | ~375 m |

### Batas wilayah

Nama provinsi dan kabupaten/kota **tidak** berasal dari FIRMS — FIRMS hanya
memberi koordinat. Keduanya dihasilkan lewat *spatial join* ke polygon batas
kabupaten/kota:

Script ini butuh **satu file GeoJSON batas kabupaten/kota** di
`./boundaries/kab_kota_indo.geojson` (EPSG:4326). Default-nya mengikuti
penamaan atribut **Badan Informasi Geospasial (BIG) / Ina-Geoportal**:

| Atribut | Isi | Kolom output |
|---|---|---|
| `WADMPR` | nama provinsi | `province` |
| `WADMKK` | nama kabupaten/kota | `regency` |

File itu **tidak ikut di repo** (masuk `.gitignore`) — sediakan sendiri, lalu
taruh di `boundaries/`. Path dan nama atributnya bisa diganti:

```bash
python fetch_hotspot.py --boundaries /data/batas_2025.geojson \
                        --province-field WADMPR --regency-field WADMKK
```

Kedua nama diambil dari **feature yang sama**, bukan dari dua layer terpisah.
Ini penting: versi sebelumnya mengambil kabupaten dari geoBoundaries ADM2 dan
provinsi dari layer ADM1, dan karena kedua level itu berasal dari proyek yang
berbeda, batasnya tidak sinkron — Kepulauan Seribu sempat terbaca masuk
**Banten**. Dengan satu feature, `province` dan `regency` tidak mungkin
saling bertentangan.

## Instalasi

```bash
pip install -r requirements.txt
```

## Pemakaian

```bash
# default: semua produk, region SouthEast_Asia, bbox Indonesia, output ./data
python fetch_hotspot.py

# tentukan folder output
python fetch_hotspot.py --outdir /path/ke/data

# region & bbox lain
python fetch_hotspot.py --region Australia_NewZealand --bbox 112 154 -44 -10

# sebagian produk saja
python fetch_hotspot.py --products snpp noaa20

# lewati spatial join (kolom provinsi/kabupaten dikosongkan)
python fetch_hotspot.py --no-admin

# file batas wilayah di lokasi lain (bisa dibagi antar server)
python fetch_hotspot.py --boundaries /data/boundaries/kab_kota_indo.geojson

# hanya titik yang benar-benar di dalam polygon, tanpa snap pesisir
python fetch_hotspot.py --snap-km 0
```

### Coba-coba dulu

[`fetch_hotspot_test.py`](fetch_hotspot_test.py) menjalankan logika yang sama
tapi menulis ke `./test_run/` (sudah masuk `.gitignore`), jadi folder output
sungguhan tidak tersentuh:

```bash
python fetch_hotspot_test.py                    # semua produk
python fetch_hotspot_test.py --products modis   # semua flag tetap berlaku
```

File ini **meng-import** `fetch_hotspot`, bukan menyalinnya — copy penuh akan
menyimpang dari aslinya dan tes yang menguji logika kadaluarsa lebih buruk
daripada tidak ada tes. Yang berbeda cuma path default-nya. File batas wilayah
tetap dipakai bersama, tidak diduplikasi.

Folder output bisa juga diatur lewat environment variable:

```bash
export HOTSPOT_OUTDIR=/path/ke/data
export HOTSPOT_REGION=SouthEast_Asia
export HOTSPOT_BOUNDARIES=/path/ke/kab_kota_indo.geojson
```

Region slug lain bisa dilihat di
<https://firms.modaps.eosdis.nasa.gov/active_fire/>.

## Output

```
<outdir>/hotspot_data.csv              # snapshot terakhir (ditimpa tiap run)
<outdir>/history/hotspot_YYYY-MM-DD.csv
<outdir>/logs/hotspot_YYYY-MM-DD.log
```

Skema kolom:

| Kolom | Keterangan |
|---|---|
| `latitude`, `longitude` | WGS84 (EPSG:4326) |
| `province` | nama provinsi, hasil spatial join (kosong bila di luar Indonesia) |
| `regency` | nama kabupaten/kota, hasil spatial join |
| `acq_date`, `acq_time_utc` | tanggal & jam akuisisi, **UTC** |
| `acq_datetime_utc` | gabungan keduanya, ISO 8601 |
| `satellite` | Terra / Aqua / Suomi-NPP / NOAA-20 |
| `instrument` | MODIS atau VIIRS |
| `confidence_raw` | nilai asli dari FIRMS (persen untuk MODIS, teks untuk VIIRS) |
| `confidence_level` | hasil normalisasi: Low / Medium / High |
| `brightness_k` | brightness temperature (Kelvin) |
| `frp_mw` | Fire Radiative Power (megawatt) |
| `daynight` | D = siang, N = malam |
| `scan_km`, `track_km` | ukuran footprint piksel |
| `source`, `product` | penanda asal data |
| `fetched_at_utc` | waktu pengambilan |

## Catatan penting

**`confidence_level` bukan ukuran besarnya kebakaran.** Nilai ini menyatakan
seberapa yakin algoritma bahwa piksel tersebut benar-benar api — bukan
false alarm dari sun glint, tanah panas, flare industri, atau tepi awan.
Untuk menilai intensitas, gunakan `frp_mw` dan `brightness_k`.

**Skala confidence berbeda antar sensor.** MODIS memakai persentase 0–100,
VIIRS memakai kelas teks (`l`/`n`/`h`). Keduanya dinormalisasi terpisah;
menerapkan satu ambang untuk keduanya adalah kesalahan umum yang membuat
hampir semua baris MODIS terlabeli "High". Ambang MODIS mengikuti FIRMS FAQ:
`<30` Low, `30–79` Medium, `>=80` High.

**Semua waktu dalam UTC.** Untuk pelaporan waktu Indonesia Barat, konversi
`+7 jam`. Ini penting kalau memfilter "hari ini" — antara 00:00–07:00 WIB,
tanggal UTC masih menunjuk hari sebelumnya.

**Data MODIS bisa tertinggal 1–2 hari** dari waktu eksekusi karena jeda
pemrosesan NASA (umumnya ~3 jam setelah overpass, kadang lebih). Jangan
menyamakan `acq_date` dengan `fetched_at_utc`.

**`province`/`regency` kosong bukan berarti data rusak.** Bbox default
Indonesia berbentuk kotak, jadi ikut menangkap Malaysia, Timor-Leste, Papua
New Guinea dan Singapura. Titik di sana memang tidak punya kabupaten
Indonesia. Pada satu run uji, 249 dari 19.580 baris kosong dan mayoritasnya
benar-benar di luar Indonesia. Filter `regency.notna()` kalau hanya butuh
wilayah Indonesia.

**Nama wilayah mengikuti konvensi file batasmu, bukan ejaan BPS.** Pada file
BIG, DKI Jakarta terbaca `Kota Adm. Jakarta Pusat`, Kepulauan Seribu jadi
`Adm. Kep. Seribu`, dan Palangka Raya jadi `Kota Palangkaraya` (satu kata).
Kalau kamu join hasil CSV ini ke tabel master lain, samakan ejaannya dulu —
jangan asumsikan cocok apa adanya.

**`--snap-km` bisa salah-label di dekat perbatasan.** Titik yang tidak jatuh
di dalam polygon mana pun akan ditarik ke kabupaten terdekat dalam radius ini
(default 2 km) — dimaksudkan untuk piksel pesisir yang pusatnya jatuh sedikit
ke laut. Mekanismenya tidak bisa membedakan "sedikit ke laut" dari "sedikit
menyeberang batas negara", jadi kebakaran <2 km di sisi Sarawak bisa terlabeli
kabupaten Kalimantan. Radius 2 km masih di dalam ketidakpastian geolokasi
FIRMS, tapi pakai `--snap-km 0` kalau kamu butuh containment murni.

**Feature dengan `WADMKK` kosong dibuang.** Pada file BIG ada 27 feature
seperti itu — pulau-pulau kecil yang kabupatennya tidak terisi, total hanya
~10 km². Kalau ikut dipakai, hasilnya baris yang punya provinsi tapi tanpa
kabupaten. Titik di sana jatuh ke kabupaten terdekat lewat `--snap-km`.
Sisanya **515 kabupaten/kota di 38 provinsi** (angka resmi BPS 514 — file BIG
punya satu unit lebih; tidak berpengaruh ke ketepatan join karena tiap titik
mengambil nama dari polygon yang memuatnya).

**Kalau `--boundaries` tidak ditemukan, script tidak berhenti.** Kolom
provinsi/kabupaten dikosongkan, data titik panas tetap ditulis, dan exit code
jadi `2` supaya scheduler bisa mendeteksinya. Skema CSV tidak pernah berubah
antar run.

## Lisensi & atribusi

Data titik panas milik NASA FIRMS, tersedia bebas. Cantumkan atribusi bila
dipublikasikan ulang: *"We acknowledge the use of data and imagery from
NASA FIRMS, part of NASA's Earth Science Data and Information System
(ESDIS)."*

Batas wilayah **kamu sediakan sendiri** di `boundaries/` dan tidak
didistribusikan lewat repo ini — cek sendiri lisensi serta ketentuan
redistribusi sumber yang kamu pakai (untuk data BIG/Ina-Geoportal, ikuti
ketentuan Badan Informasi Geospasial).
