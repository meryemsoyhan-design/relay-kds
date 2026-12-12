# Relay KDS — Kriz Anında Otonom Tedarik ve Alternatif Rota Karar Destek Sistemi

**Relay Karar Destek Sistemi (Relay KDS)** · AUTODEFENSE Senaryo 1 (Arka Hat) · v2

Relay KDS, liman/rota kesintisinde kritik bileşenlerin stok darboğazını önceden tespit eder. Her bileşen için dört alternatif tedarik planı üretir. Bu planları **kesin optimizasyonla** hesaplar ve YBS yetki matrisine göre sonucu **Otonom / Yönetici / Kriz Masası** seviyesine yönlendirir. Sistem karar desteği verir; gerçek satın alma emri oluşturmaz.

---

## 1. Kurulum ve çalıştırma

Python 3.10 veya üzeri gerekir.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Doğrulama testleri:

```bash
python -m pytest -q tests        # 630 test, birkaç saniye sürer
```

## 2. Dosyalar

| Dosya | İçerik |
|---|---|
| `app.py` | Yönetici odaklı tek sayfa Streamlit arayüzü; teknik detaylar alt sekmede |
| `decision_engine.py` | Karar motoru: stok zaman çizelgesi, kesin tahsis (DP + tam tarama), risk modeli, yetki kuralları, portföy optimizasyonu, KPI, veri doğrulama |
| `scenario.json` | Hackathon ham verisi. **Hiç değiştirilmedi** (SHA-256 testle korunuyor). |
| `relay_policy.json` | Relay yönetişim politikası: YBS şablonundaki ek eşikler (kriz risk eşiği 0,55, SLA'lar, eskalasyon) ve modelleme varsayımları |
| `ciktilar/relay_kds_zenginlestirilmis.json` | Ham veriden türetilen analitik alanlar: tükenme tarihi, aksiyonsuz ceza, önerilen plan vb. |
| `tests/test_engine.py` | Kaba-kuvvet (brute-force) karşılaştırmalı doğrulama testleri |
| `DEGISIKLIKLER.md` | v1'deki hatalar ve v2'deki düzeltmeler |
| `relay_team.json` | Başlıkta görünen ürün adı, etkinlik, takım adı ve üye isimleri/rolleri |
| `.streamlit/config.toml` | Vurgu rengi (tema bağımsız) |

## 3. Arayüz (yönetici odaklı, tek sayfa)

Ekran yukarıdan aşağıya şu sırayla okunur:

1. **Başlık bandı:** Ürün adı, açıklama, etkinlik ve ekip üyeleri. Bu bilgiler `relay_team.json` dosyasından gelir; isimleri oradan değiştirin.
2. **Kriz şeridi:** Aktif kesinti ve varsa çalışan stres testi.
3. **Dört özet gösterge:** Acil bileşen sayısı, hiçbir şey yapılmazsa oluşacak kayıp, önerilen sipariş toplamı (bütçe durumu ile) ve onay dağılımı.
4. **Karar listesi:** Bileşenler aciliyete göre sıralanır. Her satırda stoğun bittiği gün, önerilen sipariş, tutar ve onay rozeti görünür. Değişen öneri ve değişen yetki seviyesi işaretlenir.
5. **Karar ayrıntısı:** Seçili bileşen için sade dilde plan ("40 adet — SUP-02, hava, 7 Ara teslim") ve "neden" açıklaması. Stok grafiği "hiçbir şey yapılmazsa" ile "Relay önerisi"ni karşılaştırır. Yanında onay rozeti, sade dille gerekçesi ve Onayla / Reddet / Override işlemleri bulunur.
6. **Alt sekmeler:** Bütçe · Kurallar ve süreç (yetki matrisi, eskiden → Relay ile, KPI) · Karar kaydı · **Teknik ayrıntı**. Plan kıyaslaması, R1–R8 tablosu, tedarikçi editörü, veri doğrulama ve model formülleri Teknik ayrıntı sekmesindedir.

Kenar çubuğunda yalnızca hazır stres testleri, seçili bileşenin üç girdisi, kesinti süresi, otonom limit ve bütçe vardır; diğer eşikler "Gelişmiş ayarlar" altındadır.

**Tema:** Yazı renkleri hiçbir yerde sabitlenmez. Açık, koyu ve sistem temalarında Streamlit'in kendi renkleri kullanılır. Renk yalnızca kendi zemini olan rozetlerde ve başlık bandında vardır (`.streamlit/config.toml`).

## 4. Karar motoru

**Stok modeli (sürekli zaman, kesin):**
`I(t) = S − d·t + Σ q_i [varış_i ≤ t]`. Kesinti süresi D, [0, H] aralığında I(t) < 0 olan toplam süredir. Hesap analitiktir, adım/örnekleme hatası yoktur. Eksik talep birikir (backorder); gelen sevkiyat önce açığı kapatır.

- **Stok ömrü** = S / d · **Güvenlik stoğuna kalan** = max(0, S − SS) / d
- **Hedef ek ihtiyaç** = ⌈H·d − S − (kredilendirilen yoldaki sevkiyat)⌉. Tavan kullanılır, çünkü v1'deki `round()` bankacı yuvarlaması yaptığı için eksik sipariş üretebiliyordu.
- **Satın alma** = Σ (q_i · birim fiyat_i + sabit nakliye_i · [q_i > 0])
- **Kesinti cezası** = D × `daily_stockout_penalty_usd`. Bu alan v1'de hiç kullanılmıyordu.
- **Risk modeli:** `route_disruption_risk`, sevkiyatın hedef ufuk içinde teslim edilememe olasılığı olarak yorumlanır ve tedarikçiler bağımsız varsayılır. Beklenen kesinti, 2^k başarısızlık senaryosunun tamamı tek tek hesaplanarak bulunur.

**Dört plan (hepsi kesin optimum):**

| Plan | Amaç (leksikografik) | Yöntem |
|---|---|---|
| En ekonomik | min satın alma → min kesinti | Kümülatif miktar üzerinde dinamik programlama |
| En hızlı | min kesinti → min tamamlanma günü → min satın alma | DP + varış eşiği taraması |
| En düşük risk | min azami rota riski → min (satın alma + kesinti cezası) | DP + risk eşiği taraması |
| **Dengeli (Önerilen)** | min risk-ayarlı beklenen etki = satın alma + beklenen kesinti cezası | Tüm tamsayı tahsislerin vektörel taranması |

Büyük girdilerde (ör. 30.000 adet ihtiyaç) DP otomatik olarak O(Q) kayan-pencere yöntemine geçer. Bu yöntem de kesindir ve süre ~2 sn'dir.

**Portföy (bonus):** Her bileşen için 0..hedef arası tüm tahsislerin (satın alma, beklenen etki) Pareto cephesi çıkarılır. Cepheler birleştirilerek Σ satın alma ≤ bütçe kısıtı altında Σ beklenen etki **kesin** olarak minimize edilir (çoklu-seçim sırt çantası).

## 5. Yetki matrisi ve kurallar (kod ↔ YBS birebir)

En yüksek tetiklenen seviye geçerlidir.

| Kod | Kural | İhlalde |
|---|---|---|
| R1 | Tutar ≤ otonom limit (50.000 $) | Seviye 1 |
| R2 | Tutar ≤ yönetici limiti (250.000 $) | Seviye 2 |
| R3 | Tutar ≤ toplam acil bütçe (350.000 $) | Seviye 2 |
| R4 | Azami rota riski ≤ 0,25 | Seviye 1 |
| R5 | Azami rota riski ≤ 0,55 (YBS şablonu, `relay_policy.json`) | Seviye 2 |
| R6 | Maliyet primi (aynı miktarın en ekonomik aktif planına göre) ≤ %15 (`max_budget_overrun_percent_for_auto`) | Seviye 1 |
| R7 | Hedef miktar tam karşılanıyor | CRITICAL → S2, diğer → S1 |
| R8 | Ufuk içinde stok kesintisi yok ("kritik görev kesintisi riski") | CRITICAL → S2, diğer → S1 |

SLA: Seviye 0 anlık · Seviye 1 30 dk · Seviye 2 10 dk (çift onay). Override ve red için gerekçe zorunludur (`override_requires_reason`). Otonom karar 30 dk içinde gerekçeyle geri alınabilir.

## 6. Başlangıç verisiyle sonuçlar (simülasyon tarihi 2026-12-05)

| Bileşen | Tükenme | Önerilen tahsis | Tutar | Kesinti | Yetki |
|---|---|---|---|---|---|
| CMP-101 Optik Sensör | 09.12 | SUP-02×20 + SUP-03×70 | $167.900 | 0 gün | Yönetici |
| CMP-102 Güç Kartı | 10.12 | SUP-04×50 + SUP-03×35 | $102.800 | 0 gün | Yönetici |
| CMP-103 Konnektör | 12.12 | SUP-04×140 | $43.700 | 0 gün | **Otonom** |
| CMP-104 Soğutma Bloğu | 17.12 | SUP-04×16 | $9.760 | 0 gün | **Otonom** |
| CMP-105 Kripto Çip | 08.12 | SUP-02×40 + SUP-04×25 + SUP-06×12 | $203.250 | 0 gün | Yönetici |

Önerilerin toplamı $527.410'dur ve 350.000 $ bütçeyi $177.410 aşar. Bütçe içi kesin optimum $349.750 harcar, ancak beklenen kaybı $200.820 artırır. Sistem bu durumu Kriz Masası'na ek bütçe gerekçesi olarak sunar.

## 7. Canlı demo akışı (jüri)

1. **Başlangıç:** Karar listesinde en üstte CMP-105 vardır (stok ömrü 3 gün). Karar ayrıntısını gösterin: en ekonomik plan 1 gün hat duruşu yaratır ($60.000), önerilen plan kesintisizdir.
2. **TEST 1A (tam %40):** CMP-101 tüketimi 9 → 12,6 olur. Stok ömrü 2,86 güne iner. Öneri hava kargoyu (SUP-02×45) içerir. Tutar $267.190'a çıkar ve yetki **Yönetici → Kriz Masası** olur.
3. **TEST 1B:** SUP-02 kapasitesi 20'ye, SUP-03 teslim süresi 7 güne çekilir. CMP-101 için **3'lü bölünmüş sipariş** önerilir (SUP-02×20 + SUP-06×7 + SUP-03×63) ve kesinti sıfır kalır. Tek tedarikçili hiçbir plan kesintisiz değildir.
4. **TEST 1C:** Otonom limit 30.000 $ olur. CMP-103 ($43.700) **Otonom → Yönetici** seviyesine geçer.
5. **Jüri sorusu düğmesi:** Otonom limit %20 düşürülür ve seçili bileşenin önerisindeki birincil tedarikçinin teslim süresi 3 gün uzatılır. Sistem yeni planı ve onay seviyesini anlık gösterir.
6. **Karar kaydı:** "Karar turunu çalıştır" düğmesine basın. Otonom kararlar uygulanır, diğerleri onay kuyruğuna düşer. Ardından override ve geri alma gösterilebilir.

TEST 1A JSON'daki 13/10 değerlerini değil, tam %40'ı (12,6/9,8) uygular. JSON preset'i %44,4 ve %42,9 artışa denk gelir; bu fark Veri & model sekmesinde bilgi notu olarak gösterilir.

## 8. KPI'lar (canlı hesaplanır)

| KPI | Formül | Hedef | Başlangıç değeri |
|---|---|---|---|
| Kritik Stok Tükenme Oranı | Kesintili bileşen / toplam × 100 | %0 | %0 (aksiyonsuz %100) |
| Kritik Görev Koruma Oranı | Kesintisiz CRITICAL / toplam CRITICAL × 100 | ≥ %95 | %100 |
| Ortalama Kriz Karar Süresi | Σ SLA / sipariş gerektiren karar | ≤ 15 dk | 18 dk (As-Is 48 saat) |
| Acil Tedarik Maliyet Sapması | (Acil plan − normal dönem en ucuz) / normal dönem × 100 | ≤ %18 | %42,0 |
| Hızla Önlenen Kesinti Maliyeti | Σ (48 saat gecikmeli kesinti − Relay kesintisi) × ceza | > 0 | $60.000 |
| Otonom Karar Kapsamı | Seviye 0 sipariş / sipariş gerektiren karar | bilgi | %40 |
| Otonom İsabet / Override Oranı | Değiştirilmeyen öneri / toplam karar × 100 | ≥ %85 | denetim izinden |

## 9. Varsayımlar ve sınırlamalar

- Kesintili (DISRUPTED) tedarikçiler planlarda kullanılmaz. Yoldaki gecikmiş sevkiyat varsayılan olarak ihtiyaçtan **düşülmez** (muhafazakâr politika). Kenar çubuğundaki anahtar açılırsa veya tedarikçi yeniden ACTIVE yapılırsa, ETA hedef ufuk içindeyse sevkiyat düşülür; teslim edilememe olasılığı beklenen kesinti hesabına girer.
- Liman kesinti süresi kaydırıcısı, revize ETA'yı orijinal ETA + kesinti olarak yeniden hesaplar (veride 3+12=15 vb. tutarlıdır).
- Kesintili deniz tedarikçilerinin (SUP-01, SUP-05) teslim süresi kesinti kaydırıcısıyla değişmez; bu tedarikçiler durumları ACTIVE yapılmadıkça planlara girmez.
- Sabit nakliye, her bileşen siparişine ayrı uygulanır. Birleşik sevkiyat bu maliyeti gerçekte düşürebilir.
- Tedarikçi kapasiteleri bileşen bazında bağımsızdır (veri yapısı böyle tanımlı).
- Risk yorumu (teslim edilememe olasılığı) bir modelleme varsayımıdır ve `relay_policy.json` içinde belgelenmiştir.
- Siparişler karar anında (t = 0) verilmiş kabul edilir; onay SLA süresi planlamaya katılmaz, KPI olarak raporlanır.
