# NASA FIRMS Hotspot Fetcher

Ambil data titik panas (active fire / thermal anomaly) dari **NASA FIRMS**
untuk window **rolling 24 jam**, lalu simpan sebagai CSV dengan skema seragam.

Tidak butuh API key — FIRMS menyediakan file near real-time secara terbuka.

## Sumber data

| Produk | Satelit | Sensor | Resolusi |
|---|---|---|---|
| `modis` | Terra + Aqua | MODIS Collection 6.1 | ~1 km |
| `snpp` | Suomi-NPP | VIIRS Collection 2 | ~375 m |
| `noaa20` | NOAA-20 (JPSS-1) | VIIRS Collection 2 | ~375 m |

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
```

Folder output bisa juga diatur lewat environment variable:

```bash
export HOTSPOT_OUTDIR=/path/ke/data
export HOTSPOT_REGION=SouthEast_Asia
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

**File tidak memuat batas administrasi.** FIRMS hanya memberi koordinat.
Untuk mendapatkan provinsi/kabupaten, lakukan spatial join ke layer batas
wilayah (misalnya di PostGIS dengan `ST_Intersects`).

## Lisensi & atribusi

Data milik NASA FIRMS, tersedia bebas. Cantumkan atribusi bila
dipublikasikan ulang: *"We acknowledge the use of data and imagery from
NASA FIRMS, part of NASA's Earth Science Data and Information System
(ESDIS)."*
