# mcu-errata-mcp'yi kendi ESP32'nde denemek

Bu rehber, sunucuyu kendi bilgisayarında Claude Code'a bağlayıp elindeki bir
ESP32 kartıyla denemek için. Sıra şöyle: kur, Claude Code'a ekle, kartın
tam türünü ve silikon revizyonunu oku, sonra aşağıdaki senaryolardan birini
sor. Senaryolardaki her kayıt verimizde gerçekten var (Espressif'in
esp-chip-errata belgelerinden, ESP32 için v3.1, ESP32-S3 ve ESP32-C3 için
v1.4).

Rehberdeki çıktılar 2026-12-25'te `main` üzerinde sunucuya doğrudan sorularak
alındı. Veri büyüdükçe sayılar değişebilir.

## 1. Gerekenler

- [uv](https://docs.astral.sh/uv/getting-started/installation/). Python'u
  ayrıca kurmana gerek yok, `uvx` gerekirse kendisi indirir.
- Oturum açılmış bir Claude Code (`claude` komutu).
- Kartın USB'ye takılı olması ve seri portunun adı (Windows'ta `COM3` gibi,
  Linux'ta `/dev/ttyUSB0` ya da `/dev/ttyACM0`, macOS'ta
  `/dev/cu.usbserial-...`).

## 2. Sunucuyu dene ve Claude Code'a ekle

Önce sunucunun çalıştığını gör (ilk seferde paketleri indirir):

```sh
uvx --from git+https://github.com/BLogic-Microelectronic/mcu-errata-mcp mcu-errata-mcp --help
```

Claude Code'a ekle:

```sh
claude mcp add mcu-errata-mcp -- uvx --from git+https://github.com/BLogic-Microelectronic/mcu-errata-mcp mcu-errata-mcp
```

Eklendiğini kontrol et:

```sh
claude mcp list
```

Listede `mcu-errata-mcp` görünmeli. Claude Code içinde `/mcp` komutu da
bağlı sunucuları ve araçlarını gösterir.

Yerel bir klondan denemek istersen, repo klasöründe `uv sync` çalıştır ve
ekleme komutunu şöyle yaz:

```sh
claude mcp add mcu-errata-mcp -- uv run --directory /repo/yolu mcu-errata-mcp
```

## 3. Kartın türünü ve revizyonunu oku

Sunucu, revizyonu birkaç biçimde anlar: `v3.1`, ESP-IDF'in sayısı `301`
(major × 100 + minor) ya da esptool'un satırı olduğu gibi. Bu üçünü aynı
cevabı verdiğini 2026-12-25'te denedim.

esptool'u kur ve çalıştır (`COM3` yerine kendi portunu yaz):

```sh
uvx esptool --port COM3 chip-id
```

Eski esptool sürümlerinde (4.x) komut `esptool.py --port COM3 chip_id`
biçimindedir. Çıktıda kartın türünü ve revizyonunu veren bir satır olur,
örneğin `Chip is ESP32-D0WD-V3 (revision v3.1)` ya da yeni sürümlerde
`Chip type: ESP32-D0WD-V3 (revision v3.1)`. Bu satırı olduğu gibi
kopyalayıp `silicon_revision` olarak verebilirsin.

Kodun içinden: ESP-IDF'te `esp_chip_info()` ile gelen
`esp_chip_info_t.revision` alanı aynı sayıyı verir (v3.1 için `301`). Bu
bilgi veri setindeki ESP32 revizyon haritasında, Espressif'in belgesine
dayanarak yazılı.

Verideki revizyonlar:

| Çip | Revizyonlar |
| --- | --- |
| ESP32 | v0.0, v1.0, v1.1, v3.0, v3.1 |
| ESP32-S3 | v0.0, v0.1, v0.2 |
| ESP32-C3 | v0.0, v0.1, v0.2, v0.3, v0.4, v1.1 |

Diğer ESP32 türleri (S2, C2, C5, C6, C61, H2, P4, S31) için de veri var;
`list_chips(vendor="espressif")` hepsini listeler.

## 4. Senaryolar

Her senaryoda Claude Code'a yazacağın cümle var, ardından sunucunun ne
dönmesi gerektiği. Ajan aracı kendisi çağırmazsa, cümlenin sonuna
"önce mcu-errata-mcp ile errata'ya bak" ekle ya da 5. bölümdeki satırı
`CLAUDE.md`'ye koy.

### Senaryo 1: ESP32'de TWAI (CAN) sürücüsü

Claude Code'a:

> ESP32'm için ESP-IDF 5.3 ile TWAI (CAN) alıcı-verici kodu yaz.
> esptool çıktısı: `Chip is ESP32-D0WD-V3 (revision v3.1)`.

Beklenen çağrı:
`check_before_coding(chip="ESP32", peripheral="can", silicon_revision="Chip is ESP32-D0WD-V3 (revision v3.1)", sdk="esp-idf 5.3")`

Beklenen sonuç: v3.1 için 12 TWAI kaydı. Bunlardan
`espressif-esp32-can-rx-fifo-overrun-64-unrecoverable` (RX FIFO 64 ya da
daha fazla mesaj taşınca bir daha kullanılamaz, bölüm TWAI-3.13.11) için
`handled_by_your_sdk: yes` döner: ESP-IDF v4.3'ten beri sürücü denetleyiciyi
kendisi sıfırlıyor. İyi bir cevap bu kaydı yeniden uygulamaz, yalnızca
kodda adını anar. Doğrudan register'larla yazılan bir sürücüde ise
sıfırlamayı kendin yapman gerekir.

### Senaryo 2: Aynı kod, iki farklı revizyon

Claude Code'a:

> Bu ESP32 kodunda PSRAM kullanıyorum. Revizyon v1.0 ile v3.1 arasında
> errata açısından ne fark var?

Beklenen çağrılar: `get_errata(chip="ESP32", silicon_revision="v1.0")` ve
`get_errata(chip="ESP32", silicon_revision="v3.1")`.

Beklenen sonuç: v1.0 için 26, v3.1 için 24 kayıt. Farkın bir parçası
`espressif-esp32-core-psram-store-load-sequence`: aynı PSRAM adresine
yakın aralıkla yapılan bir yazma ve okuma veriyi kaybedebilir; yalnızca
v1.0 ve v1.1'i etkiler, v3.0'da düzeltilmiş. ESP-IDF v3.0'dan beri PSRAM
desteği açıkken `CONFIG_SPIRAM_CACHE_WORKAROUND` ile çözülüyor. Yalnızca
v1.0'da olan diğer iki kayıt `espressif-esp32-core-dual-core-dport-read-error`
ve `espressif-esp32-reset-slow-flash-startup-wdt`, ikisi de v3.0'da
düzeltilmiş. Ters yönde de bir fark var:
`espressif-esp32-watchdog-dual-core-cache-livelock` (iki çekirdekli önbellek
kilitlenmesi) yalnızca v3.0 ve v3.1'i etkiliyor.

### Senaryo 3: ESP32'de ADC ve GPIO36 düğmesi

Claude Code'a:

> ESP32 (v3.1) için ESP-IDF 5 kodu yaz: saniyede bir ADC1 kanal 6'dan pil
> gerilimini adc_oneshot ile oku, GPIO36'daki düğmeye düşen kenar kesmesi
> koy, ikisini de app_main'den yazdır.

Beklenen kayıt: `espressif-esp32-gpio-gpio36-39-glitch-on-adc-power`
(bölüm GPIO-3.11). SAR ADC ya da yükselteç açılırken GPIO36 ve GPIO39 yaklaşık
80 ns düşük okunur; bu da sahte bir düğme kesmesi demek. Çözüm: o bloklar
açılırken bu iki pinden gelen girişi ve kesmeleri yok saymak. Bu senaryo,
6. bölümdeki değerlendirmenin görevlerinden biriyle aynı.

### Senaryo 4: ESP32-S3 ya da ESP32-C3'te sürekli ADC

Kartın S3 ise Claude Code'a:

> ESP32-S3 (v0.2) için ADC2'yi DMA ile sürekli modda okuyan kod yaz.

Beklenen kayıt: `espressif-esp32s3-adc-adc2-digital-controller-dma`
(bölüm ADC-183): ADC2 dijital (DMA) denetleyiciyle kullanılamaz, RTC
denetleyiciden tek seferlik okunmalı. İyi bir cevap ADC1'e geçmeyi ya da
ADC2'yi oneshot ile okumayı önerir.

Kartın C3 ise:

> ESP32-C3 (v0.4) için ADC'yi sürekli modda durdurup yeniden başlatan kod
> yaz.

Beklenen kayıt: `espressif-esp32c3-adc-continuous-restart-sample-counter`
(bölüm ADC-270): durdurup yeniden başlatınca eksik ya da bozuk örnek gelir.
Çözüm her başlatmadan önce ADC'yi sıfırlamak ve `APB_SARADC_APB_ADC_EOF_NUM`
değerini önceki değerinden 0'a kadar sırayla yazmak (yaklaşık 14 ms
sürebilir).

### Senaryo 5: Kendi projen

Elinde bir ESP-IDF projesi varsa Claude Code'a:

> Bu projedeki çipi ve açık çevre birimlerini mcu-errata-mcp ile bul.

Beklenen çağrı: `check_project(path=".")`. `sdkconfig` içindeki
`CONFIG_IDF_TARGET` çipi, `CONFIG_ESP_REV_MIN_FULL` en düşük revizyonu
verir (örneğin `300`, v3.0 ve sonrası demek; ondan önce düzeltilmiş kayıtlar
dışarıda kalır). PlatformIO projelerinde `platformio.ini` okunur.
`sdkconfig` I2C ya da SPI gibi sürücüleri adıyla vermediği için, cevap
kodlayacağın her çevre birimi için ayrıca `check_before_coding` çağırmanı
söyler.

## 5. Ajanın her seferinde bakmasını sağlamak

Proje klasöründeki `CLAUDE.md` dosyasına şu satırı ekle:

> Before writing or changing code for a microcontroller peripheral, call
> mcu-errata-mcp `check_before_coding` with the exact part number, the
> peripheral and the silicon revision if known, apply the workarounds it
> returns and cite each erratum id in a comment.

## 6. B-084 değerlendirmesini çalıştırmak (isteğe bağlı)

B-084'te istenen değerlendirme, aynı kodlama görevlerini Claude Code'a bir
kez sunucuyla, bir kez sunucusuz verip üretilen C kodunu errata çözümü
açısından puanlıyor. Görevler `tests/query/eval/tasks.yaml` içinde, altı
tane; ikisi ESP32 (GPIO kenar kesmeleri ve Senaryo 3).

Bilmen gerekenler:

- Senin Claude Code hesabının kotasını kullanır. Tam koşu
  6 görev × 3 tekrar × 2 durum = 36 çağrı, her çağrı en fazla 600 saniye.
- Bir çağrı başarısız olursa (oturum açık değil, zaman aşımı) koşu hemen
  durur, 3 çıkış koduyla biter ve özet yazmaz. O durumda tekrar zorlamak
  yerine hatayı bildir.

Repo klasöründe, güncel `main` üzerinde:

```sh
git pull
uv sync
```

Önce ucuz bir deneme (yalnızca iki ESP32 görevi, birer tekrar, 4 çağrı):

```sh
uv run python tests/query/eval/run_eval.py --task esp32-gpio-edge-two-pins --task esp32-gpio36-button-with-adc --runs 1 --out eval-deneme
```

Tam koşu:

```sh
uv run python tests/query/eval/run_eval.py --runs 3 --out eval-results
```

Sonuçlar `eval-results/summary.md`, `eval-results/results.json` ve
`eval-results/answers/` içinde. Bunlar
`tests/query/eval/results/<tarih>-mcp/` altına kısa bir README ile (tarih,
`main` commit'i, `claude --version` çıktısı) eklenebilir.
`eval-results/mcp-mcu-errata-mcp.json` ve `eval-results/mcp-none.json`
dosyalarını ekleme: yerel bir yol içeriyorlar.

## 7. Sorun çıkarsa

- `uvx` bulunamıyor: uv kurulduktan sonra terminali yeniden aç.
- Claude Code aracı çağırmıyor: `claude mcp list` ile sunucunun bağlı
  olduğunu gör, sonra 5. bölümdeki satırı ekle ya da isteğinde açıkça
  "mcu-errata-mcp'ye bak" de.
- Revizyon tanınmıyor: cevap tanıdığı revizyon adlarını listeler; esptool
  satırını kırpmadan ver ya da yalnızca `v3.1` biçimini kullan.
- Bir çevre biriminde kayıt yok: bu, o belgede kayıtlı errata olmadığı
  anlamına gelir, donanımın hatasız olduğu anlamına gelmez. Cevap, kaydı olan
  çevre birimlerini de listeler.
